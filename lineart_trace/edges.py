"""Long straight edges in a picture, numbered, for a reader to choose among (spec section 3.16).

Finding is the toolkit's; choosing is the reader's. This finds every long
straight edge it can (colour change, thinned, voted into lines, collinear
pieces joined), numbers them longest first, and a reader names the ones that
matter, for example the four sides of a gel or a frame, by number in a
reading: ``{"type": "quad", "edges": [2, 0, 5, 1]}``.

Edges in a picture of line art are both sides of every stroke; the useful case
is photographs and scans, where the thing sought has a boundary rather than an
outline.
"""
from typing import Dict, List, Optional, Sequence, Tuple

import cv2
import numpy as np

__all__ = ["find_edges", "line_intersection", "save_edges"]


def _canny(gray: np.ndarray) -> np.ndarray:
    g = cv2.GaussianBlur(gray, (5, 5), 0)
    med = float(np.median(g))
    lo, hi = int(max(0, 0.66 * med)), int(min(255, 1.33 * med))
    if hi - lo < 20:
        lo, hi = 30, 90
    return cv2.Canny(g, lo, hi)


def edge_pixels(img: np.ndarray) -> np.ndarray:
    """0/1 mask of colour change pixels, thinned to the ridge."""
    gray = img if img.ndim == 2 else cv2.cvtColor(img[:, :, :3], cv2.COLOR_BGR2GRAY)
    return (_canny(gray) > 0).astype(np.uint8)


def _angle(x0, y0, x1, y1) -> float:
    return float(np.degrees(np.arctan2(y1 - y0, x1 - x0)) % 180.0)


def _merge(lines: List[List[float]], angle_tol=3.0, dist_tol=4.0) -> List[List[float]]:
    kept: List[List[float]] = []
    for x0, y0, x1, y1 in sorted(lines, key=lambda l: -np.hypot(l[2] - l[0], l[3] - l[1])):
        a = _angle(x0, y0, x1, y1)
        joined = False
        for k in kept:
            ka = _angle(*k)
            if min(abs(a - ka), 180 - abs(a - ka)) > angle_tol:
                continue
            p, q = np.array(k[:2]), np.array(k[2:])
            u = (q - p) / max(1e-9, np.linalg.norm(q - p))
            nrm = np.array([-u[1], u[0]])
            ends = [np.array([x0, y0]), np.array([x1, y1])]
            if all(abs(float(np.dot(e - p, nrm))) <= dist_tol for e in ends):
                ts = [0.0, float(np.dot(q - p, u))] + [float(np.dot(e - p, u)) for e in ends]
                lo, hi = min(ts), max(ts)
                np_, nq = p + lo * u, p + hi * u
                k[:] = [float(np_[0]), float(np_[1]), float(nq[0]), float(nq[1])]
                joined = True
                break
        if not joined:
            kept.append([float(x0), float(y0), float(x1), float(y1)])
    return kept


def _refit(seg, ys, xs, band=2.0):
    """The segment refitted to the edge pixels within `band` of it, ends kept on its span."""
    p, q = np.array(seg[:2]), np.array(seg[2:])
    L = float(np.linalg.norm(q - p))
    u = (q - p) / max(1e-9, L)
    nrm = np.array([-u[1], u[0]])
    rel = np.stack([xs, ys], axis=1) - p
    t, d = rel @ u, rel @ nrm
    keep = (np.abs(d) <= band) & (t >= -band) & (t <= L + band)
    if keep.sum() < 10:
        return seg
    pts = np.stack([xs[keep], ys[keep]], axis=1).astype(np.float32)
    vx, vy, cx, cy = cv2.fitLine(pts, cv2.DIST_L2, 0, 0.01, 0.01).ravel()
    v, c = np.array([vx, vy]), np.array([cx, cy])
    ts = (pts - c) @ v
    a, b = c + ts.min() * v, c + ts.max() * v
    return [float(a[0]), float(a[1]), float(b[0]), float(b[1])]


def find_edges(img: np.ndarray, min_len_frac: float = 0.15, max_lines: int = 20
               ) -> List[Dict]:
    """Numbered straight edges, longest first: n, x0, y0, x1, y1, length, angle (degrees)."""
    H, W = img.shape[:2]
    edges = edge_pixels(img) * 255
    long_side = max(W, H)
    min_len = max(10, int(min_len_frac * long_side))
    # Short segments first, joined afterwards: a long slanted edge is a staircase
    # of pixels that Hough breaks into pieces, each shorter than the edge.
    piece = max(8, min_len // 4)
    raw = cv2.HoughLinesP(edges, 1, np.pi / 360, threshold=max(10, piece // 2),
                          minLineLength=piece, maxLineGap=max(5, long_side // 100))
    if raw is None:
        return []
    merged = _merge([list(map(float, l)) for l in np.asarray(raw).reshape(-1, 4)])
    ys, xs = np.nonzero(edges)
    merged = [_refit(m, ys, xs) for m in merged]
    merged = [l for l in merged if np.hypot(l[2] - l[0], l[3] - l[1]) >= min_len]
    merged.sort(key=lambda l: -np.hypot(l[2] - l[0], l[3] - l[1]))
    out = []
    for n, (x0, y0, x1, y1) in enumerate(merged[:max_lines]):
        out.append({"n": n, "x0": round(x0, 1), "y0": round(y0, 1), "x1": round(x1, 1),
                    "y1": round(y1, 1), "length": round(float(np.hypot(x1 - x0, y1 - y0)), 1),
                    "angle": round(_angle(x0, y0, x1, y1), 1)})
    return out


def line_intersection(a: Sequence[float], b: Sequence[float]) -> Optional[Tuple[float, float]]:
    """Where the infinite lines through segments a and b (x0, y0, x1, y1) cross; None if parallel."""
    x1, y1, x2, y2 = a
    x3, y3, x4, y4 = b
    den = (x1 - x2) * (y3 - y4) - (y1 - y2) * (x3 - x4)
    if abs(den) < 1e-9:
        return None
    px = ((x1 * y2 - y1 * x2) * (x3 - x4) - (x1 - x2) * (x3 * y4 - y3 * x4)) / den
    py = ((x1 * y2 - y1 * x2) * (y3 - y4) - (y1 - y2) * (x3 * y4 - y3 * x4)) / den
    return (float(px), float(py))


def save_edges(edges: List[Dict], source: str, size, path: str) -> None:
    import json
    with open(path, "w") as f:
        json.dump({"schema": "lineart.edges/1", "source": source, "size": list(size),
                   "edges": edges}, f, indent=1)
        f.write("\n")
