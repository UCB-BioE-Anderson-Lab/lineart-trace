"""Overlays drawn on a grid view: numbered pieces, numbered edges, a reading drawn back.

Every function takes the picture and `View` that `grid.grid_view` returned and
draws in place, mapping source pixels through the view, so an overlay lands
where the reader read it whatever region or zoom is on screen.
"""
from typing import Dict, List, Optional

import cv2
import numpy as np

from .grid import FONT, View
from .pieces import distinct_colors, label_point
from .raster import flatten_path
from .reading import second_look, shape_points

__all__ = ["fade", "draw_pieces", "draw_edges", "draw_reading", "keep_margins"]

STATUS_COL = {"fit": (80, 220, 80), "part": (0, 210, 255), "unfit": (60, 60, 255),
              None: (255, 200, 0)}


def fade(img: np.ndarray, keep: float = 0.4) -> np.ndarray:
    """The picture washed towards white, so coloured overlays stand out on it."""
    if img.ndim == 2:
        img = cv2.cvtColor(img, cv2.COLOR_GRAY2BGR)
    img = img[:, :, :3]
    return cv2.addWeighted(img, keep, np.full_like(img, 255), 1 - keep, 0)


def keep_margins(drawn: np.ndarray, before: np.ndarray, v: View) -> np.ndarray:
    """`drawn` with everything outside the art's rectangle put back as it was in `before`.

    Overlays are drawn for the whole picture; on an enlarged region the parts
    outside it would otherwise spill over the margin numbers.
    """
    x0, y0 = v.to_canvas(v.x0, v.y0)
    x1, y1 = v.to_canvas(v.x1, v.y1)
    out = before.copy()
    out[y0:y1, x0:x1] = drawn[y0:y1, x0:x1]
    return out


def _label(canvas, text, p, color, size=0.45):
    """A number with a dark outline, readable on any colour."""
    x, y = int(p[0]), int(p[1])
    (w, h), _ = cv2.getTextSize(text, FONT, size, 1)
    org = (x - w // 2, y + h // 2)
    cv2.putText(canvas, text, org, FONT, size, (0, 0, 0), 3, cv2.LINE_AA)
    cv2.putText(canvas, text, org, FONT, size, color, 1, cv2.LINE_AA)


def _pts(v: View, poly) -> np.ndarray:
    return np.array([v.to_canvas(x, y) for x, y in poly], np.int32)


def draw_pieces(canvas: np.ndarray, v: View, doc: Dict,
                only: Optional[List[int]] = None) -> None:
    """Every piece in its own colour with its number: regions tinted, holes outlined, strokes drawn."""
    pieces = [p for p in doc["pieces"] if only is None or p["n"] in only]
    cols = distinct_colors(len(doc["pieces"]))
    tint = canvas.copy()
    for p in pieces:
        if p["kind"] == "region":
            poly = _pts(v, flatten_path(p["curves"], 0.5))
            if len(poly) >= 3:
                cv2.fillPoly(tint, [poly], cols[p["n"]])
    cv2.addWeighted(tint, 0.45, canvas, 0.55, 0, canvas)
    for p in pieces:
        poly = _pts(v, flatten_path(p["curves"], 0.5))
        if len(poly) < 2:
            continue
        col = cols[p["n"]]
        if p["kind"] == "stroke":
            w = max(2, int(round(p["width"] * v.scale * 0.6)))
            cv2.polylines(canvas, [poly], bool(p["closed"]), col, w, cv2.LINE_AA)
        elif p["kind"] == "hole":
            cv2.polylines(canvas, [poly], True, col, 2, cv2.LINE_AA)
        else:
            cv2.polylines(canvas, [poly], True, col, 1, cv2.LINE_AA)
    for p in pieces:
        x, y = label_point(p)
        if v.contains(x, y):
            _label(canvas, str(p["n"]), v.to_canvas(x, y), cols[p["n"]])


def draw_edges(canvas: np.ndarray, v: View, edges: List[Dict]) -> None:
    cols = distinct_colors(max(1, len(edges)))
    for e in edges:
        a, b = v.to_canvas(e["x0"], e["y0"]), v.to_canvas(e["x1"], e["y1"])
        cv2.line(canvas, a, b, cols[e["n"]], 2, cv2.LINE_AA)
        _label(canvas, str(e["n"]), ((a[0] + b[0]) / 2, (a[1] + b[1]) / 2), cols[e["n"]], 0.55)


def _draw_shape(canvas, v: View, s: Dict, col, thick: int) -> None:
    t = s["type"]
    if t == "point":
        p = v.to_canvas(*s["at"])
        cv2.circle(canvas, p, 5, col, thick, cv2.LINE_AA)
        cv2.line(canvas, (p[0] - 9, p[1]), (p[0] + 9, p[1]), col, 1, cv2.LINE_AA)
        cv2.line(canvas, (p[0], p[1] - 9), (p[0], p[1] + 9), col, 1, cv2.LINE_AA)
    elif t in ("row", "polyline", "arc"):
        poly = _pts(v, s["points"])
        cv2.polylines(canvas, [poly], False, col, thick, cv2.LINE_AA)
        for k, p in enumerate(poly):
            cv2.circle(canvas, tuple(int(c) for c in p), 4, col, -1, cv2.LINE_AA)
            if t == "row":
                _label(canvas, str(k + 1), (p[0], p[1] - 14), col, 0.4)
    elif t in ("box", "quad"):
        cv2.polylines(canvas, [_pts(v, shape_points(s))], True, col, thick, cv2.LINE_AA)
    elif t == "circle":
        c = v.to_canvas(*s["center"])
        cv2.circle(canvas, c, int(round(s["r"] * v.scale)), col, thick, cv2.LINE_AA)
    elif t == "ellipse":
        c = v.to_canvas(*s["center"])
        cv2.ellipse(canvas, c, (int(round(s["rx"] * v.scale)), int(round(s["ry"] * v.scale))),
                    s.get("angle", 0.0), 0, 360, col, thick, cv2.LINE_AA)


def draw_reading(canvas: np.ndarray, v: View, reading: Dict, check: bool = True) -> None:
    """A reading (or a fitted one) drawn over the picture, every shape numbered.

    A fitted shape is drawn in its status colour (fit green, part amber, unfit
    red) over a thin grey copy of where it was read; an unfitted reading is
    drawn in one colour. With `check`, a row also gets its second look: hollow
    rings one step past each end, and small marks for the row moved half a step.
    """
    for ig in reading.get("ignore", []):
        x0, y0, x1, y1 = ig["box"]
        cv2.rectangle(canvas, v.to_canvas(x0, y0), v.to_canvas(x1, y1), (150, 150, 150), 1)
        _label(canvas, "ignore", v.to_canvas(x0 + 2, y0 + 2), (200, 200, 200), 0.35)
    for ex in reading.get("exclude", []):
        c = v.to_canvas(*ex["at"])
        r = max(4, int(round(ex.get("r", 5) * v.scale)))
        cv2.circle(canvas, c, r, (60, 60, 255), 1, cv2.LINE_AA)
        cv2.line(canvas, (c[0] - r // 2, c[1] - r // 2), (c[0] + r // 2, c[1] + r // 2),
                 (60, 60, 255), 1)
    for i, s in enumerate(reading.get("shapes", [])):
        rep = s.get("fit")
        col = STATUS_COL[rep.get("status") if rep else None]
        if rep and rep.get("read"):
            ghost = dict(s, **rep["read"])
            if rep.get("was") == "box":
                ghost["type"] = "box"
            if not ("edges" in rep["read"] and "corners" not in rep["read"]):
                _draw_shape(canvas, v, ghost, (170, 170, 170), 1)
        _draw_shape(canvas, v, s, col, 2)
        if rep and rep.get("path"):
            cv2.polylines(canvas, [_pts(v, rep["path"])], False, col, 3, cv2.LINE_AA)
        pts = shape_points(s)
        if pts:
            x, y = pts[0]
            _label(canvas, f"{i} {s.get('name', '')}".strip(),
                   (v.to_canvas(x, y)[0] + 14, v.to_canvas(x, y)[1] - 14), col, 0.42)
        if check and s["type"] == "row" and len(s["points"]) >= 2:
            from .reading import row_fit
            look = second_look(row_fit(s["points"]))
            for end in (look["before"], look["after"]):
                cv2.circle(canvas, v.to_canvas(*end), 9, (0, 140, 255), 2, cv2.LINE_AA)
            for hp in look["half_step"]:
                p = v.to_canvas(*hp)
                cv2.drawMarker(canvas, p, (255, 120, 255), cv2.MARKER_TILTED_CROSS, 8, 1)
