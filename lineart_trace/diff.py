"""Judging a trace against its source: the diff view and the path view (spec 3.17).

A trace is judged the way a reading is (3.16): draw what was made against
what was given, look, and name by number what to change. Both views are in
the source's own pixels, under the grid.

`diff` compares the source with the trace *as an SVG viewer paints it*
(`pieces.render_carved`, trap included) and sorts every disagreeing pixel:

- **missing**: paper (or nearly) in the trace where the source has ink, at
  least a pixel inside the source's ink (seams between abutting fills,
  dropped pieces, white lines in hair);
- **extra**: ink in the trace where the source has paper, at least a pixel
  out from the source's ink (bulges, halos of ink);
- **wrong colour**: ink in both, of clearly different colours;

Faults are not counted on the source's own antialiased edges, which are
blends there too (ink with paper, or one ink with another); an edge there
that is slightly off shows in the near band.
- **near**: a traced edge lying close to the source's edge but not on it
  (by default 1 to 3 px off), the band where a curve is roughly right.

`zone_scores` and `piece_scores` say where the disagreement is, so a change of
settings or an edit is judged by numbers as well as by eye. `draw_diff` and
`draw_paths` are the two pictures.
"""
from typing import Dict, List, Optional, Sequence, Tuple

import cv2
import numpy as np

from . import grid
from .draw import fade, keep_margins
from .pieces import label_point, render_carved
from .raster import flatten_path

__all__ = ["diff", "zone_scores", "piece_scores", "draw_diff", "draw_paths", "COLORS"]

# BGR, chosen to read on a faded picture and apart from each other
COLORS = {"missing": (0, 0, 230), "extra": (230, 0, 200), "wrong": (0, 140, 255),
          "near": (0, 200, 230)}
INK, PAPER, WRONG = 60, 25, 90


def _dist(img, paper):
    return np.abs(img[:, :, :3].astype(int) - np.array(paper, int)[:3]).max(axis=2)


def painted(doc: Dict, paper, trap: Optional[float] = None) -> np.ndarray:
    """The trace as a viewer paints it on `paper` (BGR), with its default trap."""
    if trap is None:
        trap = doc.get("trap")
    if trap is None:
        trap = 1.0 if any(p["kind"] == "region" and p.get("color") for p in doc["pieces"]) else 0.0
    # supersampled 4 times so a half pixel trap is drawn at its true width
    return render_carved(doc, supersample=4, background=tuple(int(v) for v in paper[:3]),
                         trap=trap)


def diff(source: np.ndarray, trace_img: np.ndarray, paper,
         near: Tuple[float, float] = (1.0, 3.0)) -> Dict:
    """Masks and counts of where `trace_img` disagrees with `source` (same size, BGR)."""
    src = source[:, :, :3]
    tr = trace_img[:, :, :3]
    ds, dt = _dist(src, paper), _dist(tr, paper)
    s_ink, t_ink = ds > INK, dt > INK
    # Judged away from the drawing's own antialiased edge: a pixel there is
    # part ink and part paper in the source itself, and a traced edge half a
    # pixel off moves it either way. Faults are counted at least a pixel in.
    k3 = np.ones((3, 3), np.uint8)
    s_core = cv2.erode(s_ink.astype(np.uint8), k3) > 0
    p_core = cv2.erode((ds < PAPER).astype(np.uint8), k3) > 0
    missing = s_core & (dt < 0.5 * ds)
    extra = p_core & t_ink
    se = cv2.Canny(cv2.cvtColor(src, cv2.COLOR_BGR2GRAY), 40, 120) > 0
    # an edge between two inks (orange meeting its black outline) is a blend
    # in the source as well, so colour is judged a pixel away from any edge
    colour_edge = np.zeros_like(se)
    for ch in range(3):
        colour_edge |= cv2.Canny(src[:, :, ch], 40, 120) > 0
    off_edge = cv2.dilate(colour_edge.astype(np.uint8), k3) == 0
    wrong = (s_core & t_ink & ~missing & off_edge
             & (np.abs(src.astype(int) - tr.astype(int)).max(axis=2) > WRONG))
    te = cv2.Canny(cv2.cvtColor(tr, cv2.COLOR_BGR2GRAY), 40, 120) > 0
    to_src = cv2.distanceTransform((~se).astype(np.uint8), cv2.DIST_L2, 3)
    band = te & (to_src > near[0]) & (to_src <= near[1])
    out = {"missing": missing, "extra": extra, "wrong": wrong, "near": band}
    counts = {k: int(v.sum()) for k, v in out.items()}
    counts["ink"] = int(s_ink.sum())
    return {"masks": out, "counts": counts}


def zone_scores(d: Dict, step: int = 50) -> List[Dict]:
    """Disagreeing pixels per square zone of side `step`, worst first."""
    m = d["masks"]
    H, W = m["missing"].shape
    out = []
    for y in range(0, H, step):
        for x in range(0, W, step):
            sl = (slice(y, min(H, y + step)), slice(x, min(W, x + step)))
            c = {k: int(m[k][sl].sum()) for k in ("missing", "extra", "wrong", "near")}
            bad = c["missing"] + c["extra"] + c["wrong"]
            if bad or c["near"]:
                out.append(dict(zone=[x, y, min(W, x + step), min(H, y + step)], bad=bad, **c))
    return sorted(out, key=lambda z: -z["bad"])


def piece_scores(doc: Dict, d: Dict, reach: int = 2) -> List[Dict]:
    """Disagreeing pixels on or beside each region and stroke, worst first."""
    m = d["masks"]
    H, W = m["missing"].shape
    bad = m["missing"] | m["extra"] | m["wrong"]
    k = np.ones((2 * reach + 1, 2 * reach + 1), np.uint8)
    out = []
    for p in doc["pieces"]:
        if p["kind"] == "hole":
            continue
        pts = np.round(flatten_path(p["curves"], 0.5)).astype(np.int32)
        if len(pts) < 2:
            continue
        mask = np.zeros((H, W), np.uint8)
        if p["kind"] == "region" and len(pts) >= 3:
            cv2.fillPoly(mask, [pts], 1)
        cv2.polylines(mask, [pts], p["kind"] == "region" or bool(p.get("closed")), 1,
                      max(1, int(round(p.get("width", 1)))))
        mask = cv2.dilate(mask, k) > 0
        n = int((bad & mask).sum())
        if n:
            out.append({"n": p["n"], "kind": p["kind"], "color": p.get("color"), "bad": n,
                        "missing": int((m["missing"] & mask).sum()),
                        "extra": int((m["extra"] & mask).sum()),
                        "wrong": int((m["wrong"] & mask).sum())})
    return sorted(out, key=lambda r: -r["bad"])


def draw_diff(source: np.ndarray, d: Dict, doc: Optional[Dict] = None,
              region: Optional[Sequence[int]] = None, label: int = 12,
              show_near: bool = True) -> Tuple[np.ndarray, "grid.View"]:
    """The source faded, each disagreeing pixel in its colour, under the grid.

    With `doc`, the `label` worst pieces carry their numbers.
    """
    base = fade(source, 0.45)
    m = d["masks"]
    if show_near:
        base[m["near"]] = COLORS["near"]
    for k in ("wrong", "extra", "missing"):
        base[m[k]] = COLORS[k]
    pic, v = grid.grid_view(base, region)
    if doc is not None and label:
        worst = piece_scores(doc, d)[:label]
        byn = {p["n"]: p for p in doc["pieces"]}
        for r in worst:
            x, y = label_point(byn[r["n"]])
            if not v.contains(x, y):
                continue
            cx, cy = v.to_canvas(x, y)
            cv2.putText(pic, str(r["n"]), (cx - 6, cy + 5), cv2.FONT_HERSHEY_SIMPLEX, 0.5,
                        (255, 255, 255), 3, cv2.LINE_AA)
            cv2.putText(pic, str(r["n"]), (cx - 6, cy + 5), cv2.FONT_HERSHEY_SIMPLEX, 0.5,
                        (20, 20, 20), 1, cv2.LINE_AA)
    return pic, v


def draw_paths(source: np.ndarray, doc: Dict, region: Optional[Sequence[int]] = None,
               only: Optional[List[int]] = None, anchors: bool = True
               ) -> Tuple[np.ndarray, "grid.View"]:
    """Only the traced paths, over the source's edges, every anchor numbered.

    The source is reduced to its measured edges (cyan) so a path that cuts a
    corner or overshoots is seen against where the drawing's edge really is.
    Each path is drawn in its own ink colour with its anchors as dots; with a
    region small enough to read them, each anchor carries `piece.index`.
    """
    src = source[:, :, :3]
    edges = cv2.Canny(cv2.cvtColor(src, cv2.COLOR_BGR2GRAY), 40, 120) > 0
    base = np.full_like(src, 255)
    base[edges] = (230, 200, 80)
    pic, v = grid.grid_view(base, region)
    before = pic.copy()
    pieces = [p for p in doc["pieces"] if only is None or p["n"] in only]
    n_anchor = 0
    for p in pieces:
        curves = p["curves"]
        if not curves:
            continue
        col = (60, 60, 60)
        if p.get("color"):
            h = p["color"].lstrip("#")
            col = (int(h[4:6], 16), int(h[2:4], 16), int(h[0:2], 16))
            if sum(col) > 600:
                col = (120, 120, 120)
        pts = flatten_path(curves, 0.3)
        poly = np.array([v.to_canvas(x, y) for x, y in pts], np.int32)
        closed = p["kind"] != "stroke" or bool(p.get("closed"))
        cv2.polylines(pic, [poly], closed, col, 1, cv2.LINE_AA)
        if anchors:
            for i, c in enumerate(curves):
                x, y = c[0]
                if not v.contains(x, y):
                    continue
                n_anchor += 1
                cx, cy = v.to_canvas(x, y)
                cv2.circle(pic, (cx, cy), 3, (0, 0, 200), -1, cv2.LINE_AA)
    # numbers only when they can be read: few anchors in view
    if anchors and n_anchor <= 160:
        for p in pieces:
            for i, c in enumerate(p["curves"]):
                x, y = c[0]
                if v.contains(x, y):
                    cx, cy = v.to_canvas(x, y)
                    cv2.putText(pic, f"{p['n']}.{i}", (cx + 4, cy - 3),
                                cv2.FONT_HERSHEY_SIMPLEX, 0.33, (0, 0, 160), 1, cv2.LINE_AA)
    return keep_margins(pic, before, v), v
