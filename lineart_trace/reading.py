"""Readings: what a reader saw in a picture, and fitting it to the ink (spec sections 2 and 3.16).

A reading is the file a model (or a person) writes after looking at the grid
view. Every position is in the SOURCE picture's pixels, read off the grid:

    {"image": "photo.png",
     "on": "ink",
     "shapes": [
       {"name": "well.1", "type": "point", "at": [412, 288], "confidence": "high"},
       {"name": "wells", "type": "row", "points": [[412, 288], [470, 289], [529, 290]]},
       {"name": "lane.2", "type": "polyline", "points": [[470, 300], [471, 900]]},
       {"name": "label", "type": "box", "box": [380, 860, 810, 960]},
       {"name": "dish", "type": "circle", "center": [567, 552], "r": 452},
       {"name": "cell", "type": "ellipse", "center": [200, 120], "rx": 40, "ry": 22, "angle": 30},
       {"name": "gel", "type": "quad", "corners": [[90, 80], [940, 95], [930, 700], [85, 690]]},
       {"name": "gel", "type": "quad", "edges": [2, 0, 5, 1]},
       {"name": "bend", "type": "arc", "points": [[10, 50], [60, 20], [110, 50]]}],
     "exclude": [{"at": [405, 292], "r": 24, "why": "lid reflection of the colony above"}],
     "ignore": [{"box": [380, 860, 860, 985], "why": "ink on the lid"}],
     "conditions": [{"kind": "glare", "zone": [700, 800, 1050, 1200], "note": "3 to 6 o'clock"},
                    {"kind": "blur", "zone": "whole"}],
     "edges": "edges.json"}

``confidence`` is high, medium or low (default medium). ``on`` says what a
line, side or circle is fitted to: ``ink`` (the centreline of drawn ink, for
line art; the default) or ``edge`` (a colour boundary, for photographs).
``quad`` may name four edges from an edges file instead of giving corners,
in order round the shape; its first corner is where the last edge meets the
first.

`validate` lists every problem in a reading. `fit` moves each shape onto the
ink it describes and reports, per shape, how far it moved:

- point: the centre of the small mark it sits in, else the nearest centreline;
- row: each point as a point, then the evenly spaced straight row through them
  (the reading's order is the row's order);
- polyline: each vertex to the nearest centreline, and, when all snap, the
  traced line followed from vertex to vertex (``fit.path``; a stretch with no
  connected centreline is counted in ``fit.path_gaps`` and left straight);
- arc: each point to the nearest centreline, the circle recomputed through
  the three snapped points;
- box and quad: each side onto the straight line fitted to the ink along it,
  corners where consecutive sides cross (a box comes back as a quad);
- circle and ellipse: refitted to the ink in a band round the read outline.

A shape with no ink within ``max_move`` pixels is reported ``unfit`` and left
where it was read, never moved to the nearest thing. Ink inside an ``ignore``
box or an ``exclude`` circle is invisible to the fit.
"""
import copy
import json
from typing import Dict, List, Optional, Sequence, Tuple

import cv2
import numpy as np

from .binarize import binarize
from .edges import edge_pixels, line_intersection
from .thinning import skeletonize

__all__ = ["validate", "fit", "load_reading", "shape_points", "row_fit",
           "second_look", "TYPES"]

TYPES = {"point", "row", "polyline", "box", "circle", "ellipse", "quad", "arc"}
CONFIDENCE = {"high", "medium", "low"}


def load_reading(path: str) -> Dict:
    with open(path) as f:
        return json.load(f)


def _xy(v) -> bool:
    return (isinstance(v, (list, tuple)) and len(v) == 2
            and all(isinstance(c, (int, float)) for c in v))


def validate(reading: Dict) -> List[str]:
    """Every problem with a reading; empty if none."""
    errs = []
    if reading.get("on", "ink") not in ("ink", "edge"):
        errs.append(f"'on' is ink or edge, not {reading.get('on')!r}")
    shapes = reading.get("shapes")
    if not isinstance(shapes, list):
        return errs + ["a reading needs a 'shapes' list"]
    for i, s in enumerate(shapes):
        who = f"shape {i} ({s.get('name', 'unnamed')})"
        t = s.get("type")
        if t not in TYPES:
            errs.append(f"{who}: type {t!r} is not one of {', '.join(sorted(TYPES))}")
            continue
        if s.get("confidence", "medium") not in CONFIDENCE:
            errs.append(f"{who}: confidence is high, medium or low")
        if t == "point" and not _xy(s.get("at")):
            errs.append(f"{who}: a point needs 'at': [x, y]")
        if t in ("row", "polyline"):
            pts = s.get("points", [])
            if len(pts) < 2 or not all(_xy(p) for p in pts):
                errs.append(f"{who}: needs 'points', at least two [x, y]")
        if t == "arc" and (len(s.get("points", [])) != 3 or not all(_xy(p) for p in s["points"])):
            errs.append(f"{who}: an arc needs 'points': start, a point on it, end")
        if t == "box":
            b = s.get("box", [])
            if len(b) != 4 or b[2] <= b[0] or b[3] <= b[1]:
                errs.append(f"{who}: a box is [x0, y0, x1, y1] with x1 > x0 and y1 > y0")
        if t == "circle" and not (_xy(s.get("center")) and s.get("r", 0) > 0):
            errs.append(f"{who}: a circle needs 'center' and a positive 'r'")
        if t == "ellipse" and not (_xy(s.get("center")) and s.get("rx", 0) > 0
                                   and s.get("ry", 0) > 0):
            errs.append(f"{who}: an ellipse needs 'center', 'rx' and 'ry'")
        if t == "quad":
            if "edges" in s:
                if len(s["edges"]) != 4:
                    errs.append(f"{who}: a quad from edges names four edges, in order round it")
                elif not reading.get("edges"):
                    errs.append(f"{who}: names edges but the reading names no edges file")
            elif len(s.get("corners", [])) != 4 or not all(_xy(p) for p in s["corners"]):
                errs.append(f"{who}: a quad needs four 'corners' in order round it, or four 'edges'")
    return errs


def shape_points(s: Dict) -> List[Tuple[float, float]]:
    """The positions that define a shape, for drawing and tiles."""
    t = s["type"]
    if t == "point":
        return [tuple(s["at"])]
    if t in ("row", "polyline", "arc"):
        return [tuple(p) for p in s["points"]]
    if t == "box":
        x0, y0, x1, y1 = s["box"]
        return [(x0, y0), (x1, y0), (x1, y1), (x0, y1)]
    if t == "quad" and "corners" in s:
        return [tuple(p) for p in s["corners"]]
    if t in ("circle", "ellipse"):
        return [tuple(s["center"])]
    return []


# ------------------------------------------------------------------ the fit
class _Ink:
    """The masks a fit reads, with ignored and excluded areas blanked."""

    def __init__(self, img, reading, method="auto", invert=None):
        ink = binarize(img, method=method, invert=invert).astype(np.uint8)
        H, W = ink.shape
        blank = np.zeros((H, W), np.uint8)
        for ig in reading.get("ignore", []):
            x0, y0, x1, y1 = [int(round(v)) for v in ig["box"]]
            blank[max(0, y0):max(0, y1), max(0, x0):max(0, x1)] = 1
        for ex in reading.get("exclude", []):
            cv2.circle(blank, tuple(int(round(v)) for v in ex["at"]),
                       int(round(ex.get("r", 5))), 1, -1)
        self.ink = ink & (1 - blank)
        if reading.get("on", "ink") == "edge":
            self.line = edge_pixels(img) & (1 - blank)
        else:
            self.line = skeletonize(self.ink).astype(np.uint8) & (1 - blank)
        n, self.labels, self.stats, self.cents = cv2.connectedComponentsWithStats(self.ink, 8)
        self.H, self.W = H, W


def _nearest(mask, x, y, R) -> Optional[Tuple[float, float, float]]:
    H, W = mask.shape
    x0, y0 = max(0, int(np.floor(x - R))), max(0, int(np.floor(y - R)))
    x1, y1 = min(W, int(np.ceil(x + R)) + 1), min(H, int(np.ceil(y + R)) + 1)
    if x1 <= x0 or y1 <= y0:
        return None
    ys, xs = np.nonzero(mask[y0:y1, x0:x1])
    if not len(xs):
        return None
    xs, ys = xs + x0, ys + y0
    d = np.hypot(xs - x, ys - y)
    i = int(np.argmin(d))
    if d[i] > R:
        return None
    return (float(xs[i]), float(ys[i]), float(d[i]))


def _fit_point(ink: _Ink, x, y, R, blob_max) -> Dict:
    q = _nearest(ink.ink, x, y, R)
    if q is None:
        return {"status": "unfit", "why": f"no ink within {R:g} px"}
    lab = ink.labels[int(q[1]), int(q[0])]
    w, h = ink.stats[lab, cv2.CC_STAT_WIDTH], ink.stats[lab, cv2.CC_STAT_HEIGHT]
    if max(w, h) <= blob_max:
        cx, cy = ink.cents[lab]
        return {"status": "fit", "at": [round(float(cx), 2), round(float(cy), 2)],
                "how": "centre of the mark"}
    c = _nearest(ink.line, x, y, R)
    if c is None:
        return {"status": "unfit", "why": f"ink here, but no centreline within {R:g} px"}
    return {"status": "fit", "at": [c[0], c[1]], "how": "nearest centreline"}


def row_fit(points: Sequence[Sequence[float]]) -> Dict:
    """The evenly spaced straight row p_i = a + i d nearest the points, by least squares."""
    P = np.asarray(points, float)
    n = len(P)
    i = np.arange(n, dtype=float)
    A = np.stack([np.ones(n), i], axis=1)
    sol, *_ = np.linalg.lstsq(A, P, rcond=None)
    a, d = sol[0], sol[1]
    fitted = a + i[:, None] * d
    resid = np.linalg.norm(P - fitted, axis=1)
    gaps = np.linalg.norm(np.diff(P, axis=0), axis=1)
    step = float(np.linalg.norm(d))
    return {"a": a.tolist(), "d": d.tolist(), "step": round(step, 2),
            "points": [[round(float(x), 2), round(float(y), 2)] for x, y in fitted],
            "off_row": [round(float(r), 2) for r in resid],
            "gap_spread": round(float(np.std(gaps) / step), 3) if step > 0 and n > 2 else 0.0}


def second_look(row: Dict) -> Dict:
    """The second look for a regular row: one step past each end, and the row moved half a step.

    If a real item sits at either past-the-end mark, the reading missed one; if
    the half-step row lands on the items better than the row does, the reading
    sits on the gaps between them.
    """
    a, d = np.asarray(row["a"]), np.asarray(row["d"])
    n = len(row["points"])
    return {"before": (a - d).round(2).tolist(), "after": (a + n * d).round(2).tolist(),
            "half_step": [(a + (k + 0.5) * d).round(2).tolist() for k in range(-1, n)]}


def _centreline_path(mask, a, b, pad=40) -> Optional[List[List[float]]]:
    """The centreline pixels from a to b (both on it), by breadth first search near them."""
    from collections import deque
    H, W = mask.shape
    (ax, ay), (bx, by) = (int(round(a[0])), int(round(a[1]))), (int(round(b[0])), int(round(b[1])))
    pad = int(pad + 0.5 * np.hypot(bx - ax, by - ay))
    x0, y0 = max(0, min(ax, bx) - pad), max(0, min(ay, by) - pad)
    x1, y1 = min(W, max(ax, bx) + pad + 1), min(H, max(ay, by) + pad + 1)
    sub = mask[y0:y1, x0:x1]
    start, goal = (ay - y0, ax - x0), (by - y0, bx - x0)
    if not (sub[start] and sub[goal]):
        return None
    prev = {start: None}
    q = deque([start])
    while q:
        cur = q.popleft()
        if cur == goal:
            break
        cy, cx = cur
        for dy in (-1, 0, 1):
            for dx in (-1, 0, 1):
                ny, nx = cy + dy, cx + dx
                if (dy or dx) and 0 <= ny < sub.shape[0] and 0 <= nx < sub.shape[1] \
                        and sub[ny, nx] and (ny, nx) not in prev:
                    prev[(ny, nx)] = cur
                    q.append((ny, nx))
    if goal not in prev:
        return None
    path, cur = [], goal
    while cur is not None:
        path.append([cur[1] + x0, cur[0] + y0])
        cur = prev[cur]
    path.reverse()
    pts = cv2.approxPolyDP(np.array(path, np.float32).reshape(-1, 1, 2), 1.0, False)
    return [[float(x), float(y)] for x, y in pts.reshape(-1, 2)]


def _side_line(mask, p, q, R) -> Optional[List[float]]:
    """The line fitted to the mask's pixels within R of the middle of segment p q."""
    p, q = np.asarray(p, float), np.asarray(q, float)
    L = float(np.linalg.norm(q - p))
    if L < 2:
        return None
    u = (q - p) / L
    nrm = np.array([-u[1], u[0]])
    x0, y0 = np.floor(np.minimum(p, q) - R).astype(int)
    x1, y1 = np.ceil(np.maximum(p, q) + R).astype(int)
    H, W = mask.shape
    x0, y0, x1, y1 = max(0, x0), max(0, y0), min(W, x1 + 1), min(H, y1 + 1)
    ys, xs = np.nonzero(mask[y0:y1, x0:x1])
    if not len(xs):
        return None
    pts = np.stack([xs + x0, ys + y0], axis=1).astype(float)
    rel = pts - p
    t, s = rel @ u, rel @ nrm
    keep = (np.abs(s) <= R) & (t >= 0.1 * L) & (t <= 0.9 * L)
    pts = pts[keep]
    if len(pts) < max(8, 0.2 * L):
        return None
    vx, vy, cx, cy = cv2.fitLine(pts.astype(np.float32), cv2.DIST_HUBER, 0, 0.01, 0.01).ravel()
    return [float(cx), float(cy), float(cx + vx), float(cy + vy)]


def _fit_quad(ink: _Ink, corners, R) -> Dict:
    C = [tuple(map(float, c)) for c in corners]
    lines, fitted = [], 0
    for k in range(4):
        p, q = C[k], C[(k + 1) % 4]
        ln = _side_line(ink.line, p, q, R)
        if ln is None:
            lines.append([p[0], p[1], q[0], q[1]])
        else:
            lines.append(ln)
            fitted += 1
    if fitted == 0:
        return {"status": "unfit", "why": f"no straight ink within {R:g} px of any side"}
    out = []
    for k in range(4):
        x = line_intersection(lines[k - 1], lines[k])
        out.append([round(x[0], 2), round(x[1], 2)] if x else list(C[k]))
    return {"status": "fit" if fitted == 4 else "part", "corners": out,
            "sides_fitted": fitted}


def _angle_bins(pts, cx, cy, bins=12) -> int:
    ang = np.arctan2(pts[:, 1] - cy, pts[:, 0] - cx)
    return int(len(np.unique(((ang + np.pi) / (2 * np.pi) * bins).astype(int) % bins)))


def _fit_circle(ink: _Ink, cx, cy, r, R) -> Dict:
    ys, xs = np.nonzero(ink.line)
    d = np.hypot(xs - cx, ys - cy)
    keep = np.abs(d - r) <= R
    pts = np.stack([xs[keep], ys[keep]], axis=1).astype(float)
    if len(pts) < 12 or _angle_bins(pts, cx, cy) < 6:
        return {"status": "unfit", "why": f"too little ink round the circle within {R:g} px"}
    x, y = pts[:, 0], pts[:, 1]
    A = np.stack([x, y, np.ones_like(x)], axis=1)
    b = x ** 2 + y ** 2
    (D, E, F), *_ = np.linalg.lstsq(A, b, rcond=None)
    ncx, ncy = D / 2, E / 2
    nr = float(np.sqrt(max(0.0, F + ncx ** 2 + ncy ** 2)))
    return {"status": "fit", "center": [round(float(ncx), 2), round(float(ncy), 2)],
            "r": round(nr, 2)}


def _fit_ellipse(ink: _Ink, s, R) -> Dict:
    cx, cy = s["center"]
    rx, ry, ang = s["rx"], s["ry"], np.radians(s.get("angle", 0.0))
    ys, xs = np.nonzero(ink.line)
    c, sn = np.cos(-ang), np.sin(-ang)
    X, Y = (xs - cx) * c - (ys - cy) * sn, (xs - cx) * sn + (ys - cy) * c
    rho = np.sqrt((X / rx) ** 2 + (Y / ry) ** 2)
    keep = np.abs(rho - 1) * min(rx, ry) <= R
    pts = np.stack([xs[keep], ys[keep]], axis=1).astype(np.float32)
    if len(pts) < 12 or _angle_bins(pts, cx, cy) < 6:
        return {"status": "unfit", "why": f"too little ink round the ellipse within {R:g} px"}
    (ex, ey), (w, h), a = cv2.fitEllipse(pts)
    return {"status": "fit", "center": [round(float(ex), 2), round(float(ey), 2)],
            "rx": round(float(w / 2), 2), "ry": round(float(h / 2), 2), "angle": round(float(a), 2)}


def _circle3(p, q, r) -> Optional[Tuple[float, float, float]]:
    (x1, y1), (x2, y2), (x3, y3) = p, q, r
    d = 2 * (x1 * (y2 - y3) + x2 * (y3 - y1) + x3 * (y1 - y2))
    if abs(d) < 1e-9:
        return None
    ux = ((x1 ** 2 + y1 ** 2) * (y2 - y3) + (x2 ** 2 + y2 ** 2) * (y3 - y1)
          + (x3 ** 2 + y3 ** 2) * (y1 - y2)) / d
    uy = ((x1 ** 2 + y1 ** 2) * (x3 - x2) + (x2 ** 2 + y2 ** 2) * (x1 - x3)
          + (x3 ** 2 + y3 ** 2) * (x2 - x1)) / d
    return (ux, uy, float(np.hypot(x1 - ux, y1 - uy)))


def _moved(a, b) -> float:
    a, b = np.asarray(a, float).reshape(-1, 2), np.asarray(b, float).reshape(-1, 2)
    return round(float(np.max(np.linalg.norm(a - b, axis=1))), 2)


def fit(img: np.ndarray, reading: Dict, max_move: float = 8.0, blob_max: float = 0.0,
        method: str = "auto", invert: Optional[bool] = None,
        edges: Optional[List[Dict]] = None) -> Dict:
    """The reading with every shape moved onto the ink, and a ``fit`` report on each.

    ``max_move`` is how far, in source pixels, a shape may move; ``blob_max``
    is the largest mark (its longer side, in pixels) whose centre a point
    snaps to, default four times ``max_move``. ``edges`` is the edges list a
    quad's ``edges`` numbers refer to.
    """
    errs = validate(reading)
    if errs:
        raise ValueError("the reading has problems:\n  " + "\n  ".join(errs))
    blob_max = blob_max or 4 * max_move
    ink = _Ink(img, reading, method, invert)
    R = float(max_move)
    out = copy.deepcopy(reading)
    by_n = {e["n"]: e for e in (edges or [])}
    for s in out["shapes"]:
        t = s["type"]
        read = {k: copy.deepcopy(s[k]) for k in ("at", "points", "box", "corners", "center",
                                                 "r", "rx", "ry", "angle", "edges") if k in s}
        rep: Dict = {"read": read}
        if t == "point":
            f = _fit_point(ink, *s["at"], R, blob_max)
            if f["status"] == "fit":
                rep["moved"] = _moved(s["at"], f["at"])
                s["at"] = f["at"]
            rep.update({k: v for k, v in f.items() if k != "at"})
        elif t == "row":
            fits = [_fit_point(ink, x, y, R, blob_max) for x, y in s["points"]]
            got = [f["at"] if f["status"] == "fit" else list(p)
                   for f, p in zip(fits, s["points"])]
            n_fit = sum(f["status"] == "fit" for f in fits)
            row = row_fit(got)
            rep.update({"status": "fit" if n_fit == len(fits) else ("part" if n_fit else "unfit"),
                        "points_fitted": n_fit, "step": row["step"], "off_row": row["off_row"],
                        "gap_spread": row["gap_spread"], "as_snapped": got,
                        "second_look": second_look(row)})
            if n_fit:
                rep["moved"] = _moved(s["points"], row["points"])
                s["points"] = row["points"]
            else:
                rep["why"] = f"no ink within {R:g} px of any point"
        elif t in ("polyline", "arc"):
            snapped, n_fit = [], 0
            for x, y in s["points"]:
                c = _nearest(ink.line, x, y, R)
                if c is None:
                    snapped.append([x, y])
                else:
                    snapped.append([c[0], c[1]])
                    n_fit += 1
            rep["status"] = ("fit" if n_fit == len(snapped) else ("part" if n_fit else "unfit"))
            if n_fit:
                rep["moved"] = _moved(s["points"], snapped)
                if t == "polyline" and n_fit == len(snapped):
                    # follow the traced line between the vertices, not the chords
                    path, gaps = [snapped[0]], 0
                    for p0, p1 in zip(snapped, snapped[1:]):
                        seg = _centreline_path(ink.line, p0, p1)
                        if seg is None:
                            gaps += 1
                            path.append(p1)
                        else:
                            path.extend(seg[1:])
                    rep["path"] = path
                    if gaps:
                        rep["path_gaps"] = gaps
                s["points"] = snapped
                if t == "arc":
                    c3 = _circle3(*snapped)
                    if c3:
                        rep["circle"] = [round(c3[0], 2), round(c3[1], 2), round(c3[2], 2)]
            else:
                rep["why"] = f"no centreline within {R:g} px of any vertex"
        elif t in ("box", "quad"):
            if t == "quad" and "edges" in s:
                lines = []
                for n in s["edges"]:
                    if n not in by_n:
                        raise ValueError(f"shape {s.get('name')}: edge {n} is not in the edges file")
                    e = by_n[n]
                    lines.append([e["x0"], e["y0"], e["x1"], e["y1"]])
                corners = []
                for k in range(4):
                    x = line_intersection(lines[k - 1], lines[k])
                    if x is None:
                        raise ValueError(f"shape {s.get('name')}: edges {s['edges'][k - 1]} and "
                                         f"{s['edges'][k]} are parallel, so they make no corner")
                    corners.append([round(x[0], 2), round(x[1], 2)])
                s["corners"] = corners
                rep.update({"status": "fit", "how": "corners where the named edges cross"})
            else:
                corners = shape_points(s)
                f = _fit_quad(ink, corners, R)
                rep.update({k: v for k, v in f.items() if k != "corners"})
                if "corners" in f:
                    rep["moved"] = _moved(corners, f["corners"])
                    s["corners"] = f["corners"]
                    if t == "box":
                        s["type"] = "quad"
                        s.pop("box", None)
                        rep["was"] = "box"
        elif t == "circle":
            f = _fit_circle(ink, *s["center"], s["r"], R)
            if f["status"] == "fit":
                rep["moved"] = round(_moved(s["center"], f["center"]) + abs(f["r"] - s["r"]), 2)
                s["center"], s["r"] = f["center"], f["r"]
            rep.update({k: v for k, v in f.items() if k not in ("center", "r")})
        elif t == "ellipse":
            f = _fit_ellipse(ink, s, R)
            if f["status"] == "fit":
                rep["moved"] = _moved(s["center"], f["center"])
                for k in ("center", "rx", "ry", "angle"):
                    s[k] = f[k]
            rep.update({k: v for k, v in f.items() if k not in ("center", "rx", "ry", "angle")})
        s["fit"] = rep
    out["fitted"] = {"max_move": R, "blob_max": blob_max, "on": reading.get("on", "ink")}
    return out
