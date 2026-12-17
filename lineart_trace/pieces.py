"""A trace's pieces, numbered, so a reader can name them (spec sections 2 and 3.10).

A trace knows strokes and filled regions, not objects. Before anything can be
named, every piece gets a number that will not move:

- each filled region's outer boundary is a piece of kind ``region``;
- each hole in a region is its own piece of kind ``hole`` (its ``parent`` is
  the region's number), so a face punched out of a silhouette can be named
  ``person.face`` even though the trace drew it as part of the hair;
- each stroke centreline is a piece of kind ``stroke``.

Numbering is fills in trace order (each outer, then its holes), then strokes.

Each piece also has a paint ROLE, which decides when it is painted once the
regions are exploded into separate solids and holes:

- ``solid`` a region's outer boundary, painted in its colour;
- ``hole``  painted back in the background colour straight after its own
  region, which is the same picture as carving it with the fill rule wherever
  nothing painted earlier lies under it;
- ``mark``  ink painted after all solids and holes so it shows over them:
  every stroke, and any region lying inside another region's hole.

`paint_order` gives that order and `check_exploded` measures, by rendering
both, how many pixels the exploded painting differs from the carved one: the
claim "same picture" is a number, not a sentence.

A pieces file (`save` / `load`) records the source, its size, every piece's
geometry rounded to 0.01 px, and the sha256 of that content. A naming is bound
to that hash; `load` refuses a file whose content no longer matches its own
hash (somebody edited the geometry by hand).
"""
import hashlib
import json
from typing import Dict, List, Optional, Tuple

import cv2
import numpy as np

from .raster import flatten_path
from .trace import FillPath, StrokePath, TraceResult

__all__ = ["pieces_of", "paint_order", "to_result", "save", "load",
           "content_hash", "label_point", "check_exploded", "render_pieces",
           "distinct_colors", "render_carved", "SCHEMA"]

SCHEMA = "lineart.pieces/1"


def _r(curves):
    return [[[round(float(x), 2), round(float(y), 2)] for x, y in c] for c in curves]


def pieces_of(result: TraceResult) -> List[Dict]:
    """Every piece of a trace, numbered, with kind, role, colour and geometry."""
    out: List[Dict] = []
    for f in result.fills:
        if not f.loops:
            continue
        rid = len(out)
        out.append({"n": rid, "kind": "region", "role": "solid", "color": f.color,
                    "curves": _r(f.loops[0])})
        for hole in f.loops[1:]:
            out.append({"n": len(out), "kind": "hole", "role": "hole",
                        "parent": rid, "color": None, "curves": _r(hole)})
    for s in result.strokes:
        out.append({"n": len(out), "kind": "stroke", "role": "mark",
                    "color": s.color, "width": round(float(s.width), 2),
                    "closed": bool(s.closed), "curves": _r(s.curves)})
    _mark_regions_in_holes(out)
    return out


def _poly(piece, tol=0.5):
    return flatten_path(piece["curves"], tol).astype(np.float32)


def _mark_regions_in_holes(pieces):
    holes = [(p["n"], p["parent"], _poly(p)) for p in pieces if p["kind"] == "hole"]
    if not holes:
        return
    for p in pieces:
        if p["kind"] != "region":
            continue
        pt = _poly(p)
        probe = tuple(float(v) for v in pt.mean(axis=0)) if len(pt) else None
        if probe is None:
            continue
        for hn, parent, hp in holes:
            if parent == p["n"] or len(hp) < 3:
                continue
            # the region lies in the hole when its first boundary point and its
            # centre are both inside the hole's polygon
            if (cv2.pointPolygonTest(hp, tuple(float(v) for v in pt[0]), False) >= 0
                    and cv2.pointPolygonTest(hp, probe, False) >= 0):
                p["role"] = "mark"
                p["in_hole"] = hn
                break


def paint_order(pieces: List[Dict]) -> List[int]:
    """Piece numbers in the order an exploded picture paints them.

    Solids in trace order, each followed by its own holes; then marks that are
    regions; then strokes.
    """
    holes_of: Dict[int, List[int]] = {}
    for p in pieces:
        if p["kind"] == "hole":
            holes_of.setdefault(p["parent"], []).append(p["n"])
    order = []
    for p in pieces:
        if p["kind"] == "region" and p["role"] == "solid":
            order.append(p["n"])
            order.extend(holes_of.get(p["n"], []))
    for p in pieces:
        if p["kind"] == "region" and p["role"] == "mark":
            order.append(p["n"])
            order.extend(holes_of.get(p["n"], []))
    order.extend(p["n"] for p in pieces if p["kind"] == "stroke")
    return order


def to_result(doc: Dict) -> TraceResult:
    """Rebuild the TraceResult a pieces document came from (carved, not exploded)."""
    pieces = doc["pieces"]
    res = TraceResult(size=tuple(doc["size"]), stroke_width=doc.get("stroke_width", 2.0),
                      trap=doc.get("trap"))
    holes_of: Dict[int, List] = {}
    for p in pieces:
        if p["kind"] == "hole":
            holes_of.setdefault(p["parent"], []).append(p["curves"])
    for p in pieces:
        if p["kind"] == "region":
            res.fills.append(FillPath([p["curves"]] + holes_of.get(p["n"], []), p["color"]))
        elif p["kind"] == "stroke":
            res.strokes.append(StrokePath(p["curves"], p["width"], p["closed"], p["color"]))
    return res


def content_hash(doc: Dict) -> str:
    """sha256 of what a naming depends on: the size and every piece."""
    body = json.dumps({"size": list(doc["size"]), "pieces": doc["pieces"]},
                      sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(body.encode()).hexdigest()


def document(result: TraceResult, source: str = "", options: Optional[Dict] = None) -> Dict:
    doc = {"schema": SCHEMA, "source": source, "options": options or {},
           "size": [int(result.size[0]), int(result.size[1])],
           "stroke_width": round(float(result.stroke_width), 2),
           "pieces": pieces_of(result)}
    if result.trap:
        doc["trap"] = float(result.trap)
    doc["count"] = len(doc["pieces"])
    doc["sha256"] = content_hash(doc)
    return doc


def save(doc: Dict, path: str) -> None:
    with open(path, "w") as f:
        json.dump(doc, f, separators=(",", ":"))
        f.write("\n")


def load(path: str) -> Dict:
    """Read a pieces file, refusing one whose content no longer matches its hash."""
    with open(path) as f:
        doc = json.load(f)
    if doc.get("schema") != SCHEMA:
        raise ValueError(f"{path}: not a pieces file (schema {doc.get('schema')!r})")
    got = content_hash(doc)
    if got != doc.get("sha256"):
        raise ValueError(f"{path}: its pieces were edited after it was written "
                         f"(sha256 {got[:12]} against the recorded {str(doc.get('sha256'))[:12]})")
    return doc


# ------------------------------------------------------------------ drawing
def distinct_colors(n: int) -> List[Tuple[int, int, int]]:
    """n BGR colours, neighbours far apart in hue, bright enough to see on dark and light."""
    out = []
    for i in range(n):
        h = int((i * 137.508) % 180)          # golden angle, OpenCV hue is 0..179
        v = 255 if i % 2 == 0 else 200
        s = 255 if (i // 2) % 2 == 0 else 170
        bgr = cv2.cvtColor(np.uint8([[[h, s, v]]]), cv2.COLOR_HSV2BGR)[0, 0]
        out.append(tuple(int(c) for c in bgr))
    return out


def label_point(piece: Dict) -> Tuple[float, float]:
    """Where a piece's number goes: inside a region or hole, on a stroke's middle."""
    pts = flatten_path(piece["curves"], 0.5)
    if piece["kind"] == "stroke":
        seg = np.linalg.norm(np.diff(pts, axis=0), axis=1)
        if not len(seg):
            return tuple(pts[0])
        acc = np.concatenate([[0], np.cumsum(seg)])
        i = int(np.searchsorted(acc, acc[-1] / 2))
        return tuple(float(v) for v in pts[min(i, len(pts) - 1)])
    x0, y0 = np.floor(pts.min(axis=0)).astype(int)
    x1, y1 = np.ceil(pts.max(axis=0)).astype(int)
    m = np.zeros((y1 - y0 + 3, x1 - x0 + 3), np.uint8)
    cv2.fillPoly(m, [np.round(pts - [x0 - 1, y0 - 1]).astype(np.int32)], 1)
    d = cv2.distanceTransform(m, cv2.DIST_L2, 3)
    y, x = np.unravel_index(int(np.argmax(d)), d.shape)
    return (float(x + x0 - 1), float(y + y0 - 1))


def render_pieces(doc: Dict, order: Optional[List[int]] = None, supersample: int = 3,
                  background=(255, 255, 255), color="#111111") -> np.ndarray:
    """Paint pieces one at a time in `order` (default `paint_order`), holes in the background."""
    from .raster import _bgr
    W, H = doc["size"]
    s = supersample
    canvas = np.zeros((H * s, W * s, 3), np.uint8)
    canvas[:] = background
    by_n = {p["n"]: p for p in doc["pieces"]}
    color_of = {p["n"]: p["color"] for p in doc["pieces"] if p["kind"] == "region"}
    for n in (order if order is not None else paint_order(doc["pieces"])):
        p = by_n[n]
        pts = np.round(flatten_path(p["curves"], 0.2) * s).astype(np.int32)
        if p["kind"] == "stroke":
            if len(pts) >= 2:
                cv2.polylines(canvas, [pts], bool(p["closed"]), _bgr(p["color"] or color),
                              max(1, int(round(p["width"] * s))), cv2.LINE_AA)
        elif len(pts) >= 3:
            fill = background if p["kind"] == "hole" else _bgr(color_of.get(n) or color)
            cv2.fillPoly(canvas, [pts], fill)
    return cv2.resize(canvas, (W, H), interpolation=cv2.INTER_AREA) if s > 1 else canvas


def render_carved(doc: Dict, supersample: int = 3, background=(255, 255, 255),
                  color="#111111", trap: float = 0.0) -> np.ndarray:
    """The trace as an SVG viewer paints it: each region carved by the even-odd rule.

    A carved hole shows whatever was painted before it, not the background.
    (`raster.render` paints holes in the background colour, which is a
    different picture wherever an earlier region lies under a later hole.)
    `trap` outlines each region in its own colour, as `to_svg_group` writes it.
    """
    from .raster import _bgr
    W, H = doc["size"]
    s = supersample
    canvas = np.zeros((H * s, W * s, 3), np.uint8)
    canvas[:] = background
    holes_of: Dict[int, List[Dict]] = {}
    for p in doc["pieces"]:
        if p["kind"] == "hole":
            holes_of.setdefault(p["parent"], []).append(p)
    for p in doc["pieces"]:
        if p["kind"] != "region":
            continue
        m = np.zeros((H * s, W * s), np.uint8)
        for loop in [p] + holes_of.get(p["n"], []):
            pts = np.round(flatten_path(loop["curves"], 0.2) * s).astype(np.int32)
            if len(pts) >= 3:
                t = np.zeros_like(m)
                cv2.fillPoly(t, [pts], 1)
                m ^= t
        canvas[m > 0] = _bgr(p["color"] or color)
        if trap > 0:
            for loop in [p] + holes_of.get(p["n"], []):
                pts = np.round(flatten_path(loop["curves"], 0.2) * s).astype(np.int32)
                if len(pts) >= 2:
                    cv2.polylines(canvas, [pts], True, _bgr(p["color"] or color),
                                  max(1, int(round(trap * s))), cv2.LINE_AA)
    for p in doc["pieces"]:
        if p["kind"] == "stroke":
            pts = np.round(flatten_path(p["curves"], 0.2) * s).astype(np.int32)
            if len(pts) >= 2:
                cv2.polylines(canvas, [pts], bool(p["closed"]), _bgr(p["color"] or color),
                              max(1, int(round(p["width"] * s))), cv2.LINE_AA)
    return cv2.resize(canvas, (W, H), interpolation=cv2.INTER_AREA) if s > 1 else canvas


def check_exploded(doc: Dict, order: Optional[List[int]] = None, tol: int = 60) -> Dict:
    """Pixels where painting pieces in `order` differs from the carved trace.

    A pixel differs when any channel is more than `tol` apart: antialiasing on
    an edge moves a value a little, a wrong paint order moves it all the way.
    """
    carved = render_carved(doc)
    exploded = render_pieces(doc, order)
    diff = np.abs(carved.astype(int) - exploded.astype(int)).max(axis=2)
    return {"pixels": int(diff.size), "differ": int((diff > tol).sum()),
            "worst": int(diff.max())}
