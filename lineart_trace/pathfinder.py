"""Pathfinder: edits to a trace's numbered pieces, kept as a correction (spec 3.17).

A reader looks at the diff view (`diff.draw_diff`) and the path view, and
says by number what to change. The edits are written down in order as a
*correction* bound by hash to the trace they were written against, like a
naming (spec 2), so a re-trace says plainly that the correction must be
redone instead of replaying it onto numbers that have moved:

    {"schema": "lineart.correction/1",
     "trace": {"sha256": "...", "count": 31},
     "edits": [
       {"op": "merge_inks", "colors": ["#1d2224", "#0b0d0f"]},
       {"op": "retrace", "zone": [200, 170, 230, 205], "settings": {"under": 0}},
       {"op": "subtract", "from": 6, "cut": [9]},
       {"op": "absorb", "pieces": [14]}]}

Each edit acts on the pieces as the edit before it left them; piece numbers
are those of the pieces view drawn after the previous edit (`correct --view`
draws it), and every edit that changes the pieces renumbers them.

The operations:

- ``merge_inks``: every piece of the second colour (and any after) takes the
  first, and regions of that colour that touch become one region;
- ``recolor``: the pieces take the given colour (``"source"``: the source's
  median colour inside the piece); a hole recoloured is filled, painted over
  its region;
- ``unite``: the pieces become one region (in the first piece's colour and
  place in the paint order);
- ``subtract``: the ``cut`` pieces are cut out of ``from`` (a highlight through
  hair); the cut pieces stay unless ``"keep_cut": false``;
- ``trap``: ``width`` alone sets the trap the whole trace is written with;
  with ``pieces``, each region grows ``width`` px, but only under regions
  painted above it, so no seam can open between them;
- ``absorb``: each piece joins the region it shares the longest edge with;
- ``convert``: a stroke becomes the region it covers; a region becomes its
  centreline strokes;
- ``delete``: the pieces go;
- ``retrace``: the ``zone`` (x0, y0, x1, y1) is traced again with other
  ``settings``; inside the zone the new trace replaces the old.

The geometry is done on a supersampled raster and fitted back to curves,
which is exact enough at the drawing's scale for every operation and never
fails on a degenerate path. The diff view measures what each edit did.
"""
from typing import Callable, Dict, List, Optional, Tuple

import cv2
import numpy as np

from .fitting import fit_curve
from .pieces import document, to_result
from .raster import flatten_path
from .regions import region_contours
from .trace import FillPath, StrokePath, TraceResult, trace_mask

__all__ = ["SCHEMA", "OPS", "apply", "apply_edit", "template", "validate"]

SCHEMA = "lineart.correction/1"
OPS = ("merge_inks", "recolor", "unite", "subtract", "trap", "absorb", "convert",
       "delete", "retrace")
S = 4                       # supersampling for the raster geometry


# ------------------------------------------------------------------ the model
class _Work:
    """A trace as editable lists, with the map from piece numbers into them."""

    def __init__(self, doc: Dict):
        self.size = tuple(doc["size"])
        self.trap = doc.get("trap")
        self.stroke_width = doc.get("stroke_width", 2.0)
        res = to_result(doc)
        self.fills: List[FillPath] = list(res.fills)
        self.strokes: List[StrokePath] = list(res.strokes)
        # piece n -> ("fill", index) | ("hole", fill index, loop index) | ("stroke", index)
        self.where: Dict[int, Tuple] = {}
        fi, loop_of = -1, {}
        for p in doc["pieces"]:
            if p["kind"] == "region":
                fi += 1
                self.where[p["n"]] = ("fill", fi)
                loop_of[p["n"]] = (fi, 0)
        holes_seen: Dict[int, int] = {}
        for p in doc["pieces"]:
            if p["kind"] == "hole":
                fidx = self.where[p["parent"]][1]
                holes_seen[fidx] = holes_seen.get(fidx, 0) + 1
                self.where[p["n"]] = ("hole", fidx, holes_seen[fidx])
        si = -1
        for p in doc["pieces"]:
            if p["kind"] == "stroke":
                si += 1
                self.where[p["n"]] = ("stroke", si)

    def result(self) -> TraceResult:
        r = TraceResult(fills=[f for f in self.fills if f is not None and f.loops],
                        strokes=[s for s in self.strokes if s is not None and s.curves],
                        size=self.size, stroke_width=self.stroke_width, trap=self.trap)
        return r

    def piece(self, n: int) -> Tuple:
        if n not in self.where:
            raise ValueError(f"there is no piece {n}")
        return self.where[n]


def _mask_of_fill(f: FillPath, size, s=S) -> np.ndarray:
    W, H = size
    m = np.zeros((H * s, W * s), np.uint8)
    for loop in f.loops:
        pts = np.round(flatten_path(loop, 0.2) * s).astype(np.int32)
        if len(pts) >= 3:
            t = np.zeros_like(m)
            cv2.fillPoly(t, [pts], 1)
            m ^= t
    return m


def _mask_of_stroke(st: StrokePath, size, s=S) -> np.ndarray:
    W, H = size
    m = np.zeros((H * s, W * s), np.uint8)
    pts = np.round(flatten_path(st.curves, 0.2) * s).astype(np.int32)
    if len(pts) >= 2:
        cv2.polylines(m, [pts], bool(st.closed), 1, max(1, int(round(st.width * s))))
    return m


def _mask_of(w: _Work, n: int) -> np.ndarray:
    kind = w.piece(n)
    if kind[0] == "fill":
        return _mask_of_fill(w.fills[kind[1]], w.size)
    if kind[0] == "stroke":
        return _mask_of_stroke(w.strokes[kind[1]], w.size)
    f = w.fills[kind[1]]
    return _mask_of_fill(FillPath([f.loops[kind[2]]]), w.size)


def _fills_from_mask(m: np.ndarray, color, error=0.5, s=S) -> List[FillPath]:
    """Fit a supersampled mask back to regions, split at corners as the tracer does."""
    out = []
    for loops in region_contours(m, 16 * s):
        fitted = [fit_curve(l.astype(float), error * s, closed=True,
                            corner_angle=75.0, smooth=0) for l in loops]
        fitted = [[[(x / s, y / s) for x, y in c] for c in f] for f in fitted if f]
        if fitted:
            out.append(FillPath(fitted, color))
    return out


def _color_of(w: _Work, n: int):
    kind = w.piece(n)
    return (w.strokes[kind[1]].color if kind[0] == "stroke" else w.fills[kind[1]].color)


def _remove(w: _Work, ns: List[int]) -> None:
    holes = {}
    for n in ns:
        kind = w.piece(n)
        if kind[0] == "fill":
            w.fills[kind[1]] = None
        elif kind[0] == "stroke":
            w.strokes[kind[1]] = None
        else:
            holes.setdefault(kind[1], set()).add(kind[2])
    for fi, loops in holes.items():
        f = w.fills[fi]
        if f is not None:
            w.fills[fi] = FillPath([l for i, l in enumerate(f.loops) if i not in loops], f.color)


def _replace_at(w: _Work, fi: int, new: List[FillPath]) -> None:
    """Put `new` where fill `fi` was in the paint order."""
    w.fills[fi:fi + 1] = new if new else [None]


def _first_fill_index(w: _Work, ns: List[int]) -> int:
    idx = [w.piece(n)[1] for n in ns if w.piece(n)[0] in ("fill", "hole")]
    return min(idx) if idx else len(w.fills)


# ------------------------------------------------------------------ operations
def _op_delete(w, e, ctx):
    _remove(w, e["pieces"])


def _source_color(w, n, ctx):
    src = ctx.get("source")
    if src is None:
        raise ValueError('"color": "source" needs the source picture')
    m = cv2.resize(_mask_of(w, n), w.size, interpolation=cv2.INTER_AREA) > 0
    m = cv2.erode(m.astype(np.uint8), np.ones((3, 3), np.uint8)) > 0 if m.sum() > 30 else m
    if not m.any():
        raise ValueError(f"piece {n} covers no whole pixel to take a colour from")
    from .color import to_hex
    return to_hex(np.median(src[:, :, :3][m].astype(np.float32), axis=0))


def _op_recolor(w, e, ctx):
    # a hole recoloured is filled: a region of that colour painted over its
    # parent (a grey patch the tracer took for paper)
    filled = []
    for n in e["pieces"]:
        kind = w.piece(n)
        color = _source_color(w, n, ctx) if e["color"] == "source" else e["color"]
        if kind[0] == "stroke":
            w.strokes[kind[1]].color = color
        elif kind[0] == "fill":
            w.fills[kind[1]].color = color
        else:
            filled.append((kind[1], FillPath([w.fills[kind[1]].loops[kind[2]]], color)))
    for fi, f in sorted(filled, key=lambda t: -t[0]):
        w.fills[fi + 1:fi + 1] = [f]


def _op_unite(w, e, ctx, color=None):
    ns = list(e["pieces"])
    m = np.zeros((w.size[1] * S, w.size[0] * S), np.uint8)
    for n in ns:
        m |= _mask_of(w, n)
    color = color or _color_of(w, ns[0])
    at = _first_fill_index(w, ns)
    _remove(w, ns)
    new = _fills_from_mask(m, color)
    if at < len(w.fills):
        w.fills[at:at] = new
    else:
        w.fills.extend(new)


def _op_subtract(w, e, ctx):
    base = e["from"]
    kind = w.piece(base)
    if kind[0] != "fill":
        raise ValueError(f"subtract: piece {base} is not a region")
    m = _mask_of(w, base)
    for n in e["cut"]:
        m &= (1 - _mask_of(w, n)).astype(np.uint8)
    color = w.fills[kind[1]].color
    if e.get("keep_cut") is False:
        _remove(w, list(e["cut"]))
    _replace_at(w, kind[1], _fills_from_mask(m, color))


def _op_merge_inks(w, e, ctx):
    cols = [c.lower() for c in e["colors"]]
    keep = cols[0]
    for f in w.fills:
        if f is not None and f.color and f.color.lower() in cols:
            f.color = keep
    for st in w.strokes:
        if st is not None and st.color and st.color.lower() in cols:
            st.color = keep
    idx = [i for i, f in enumerate(w.fills) if f is not None and f.color == keep]
    if len(idx) < 2:
        return
    m = np.zeros((w.size[1] * S, w.size[0] * S), np.uint8)
    for i in idx:
        m |= _mask_of_fill(w.fills[i], w.size)
    at = idx[0]
    for i in idx:
        w.fills[i] = None
    w.fills[at:at + 1] = _fills_from_mask(m, keep)


def _op_trap(w, e, ctx):
    width = float(e["width"])
    if not e.get("pieces"):
        w.trap = width
        return
    if len(e["pieces"]) > 1:
        raise ValueError("trap: one region per edit, since each renumbers the pieces")
    k = cv2.getStructuringElement(cv2.MORPH_ELLIPSE,
                                  (2 * int(round(width * S)) + 1,) * 2)
    for n in e["pieces"]:
        kind = w.piece(n)
        if kind[0] != "fill":
            raise ValueError(f"trap: piece {n} is not a region")
        fi = kind[1]
        above = np.zeros((w.size[1] * S, w.size[0] * S), np.uint8)
        for f in w.fills[fi + 1:]:
            if f is not None:
                above |= _mask_of_fill(f, w.size)
        for st in w.strokes:
            if st is not None:
                above |= _mask_of_stroke(st, w.size)
        m = _mask_of_fill(w.fills[fi], w.size)
        grown = (cv2.dilate(m, k) & (m | above)).astype(np.uint8)
        _replace_at(w, fi, _fills_from_mask(grown, w.fills[fi].color))


def _op_absorb(w, e, ctx):
    if len(e["pieces"]) != 1:
        raise ValueError("absorb: one piece per edit, since each renumbers the pieces")
    n = e["pieces"][0]
    m = _mask_of(w, n)
    ring = (cv2.dilate(m, np.ones((5, 5), np.uint8)) & (1 - m)).astype(np.uint8)
    best, best_n = 0, None
    for other, kind in w.where.items():
        if other == n or kind[0] != "fill" or w.fills[kind[1]] is None:
            continue
        touch = int((ring & _mask_of_fill(w.fills[kind[1]], w.size)).sum())
        if touch > best:
            best, best_n = touch, other
    if best_n is None:
        raise ValueError(f"absorb: piece {n} touches no region")
    _op_unite(w, {"pieces": [best_n, n]}, ctx, color=_color_of(w, best_n))


def _op_convert(w, e, ctx):
    if len(e["pieces"]) != 1:
        raise ValueError("convert: one piece per edit, since each renumbers the pieces")
    n = e["pieces"][0]
    kind = w.piece(n)
    if kind[0] == "stroke":
        st = w.strokes[kind[1]]
        new = _fills_from_mask(_mask_of_stroke(st, w.size), st.color)
        w.strokes[kind[1]] = None
        w.fills.extend(new)
    elif kind[0] == "fill":
        f = w.fills[kind[1]]
        m = cv2.resize(_mask_of_fill(f, w.size), w.size, interpolation=cv2.INTER_AREA)
        sub = trace_mask((m > 0).astype(np.uint8), fill_ratio=0)
        for st in sub.strokes:
            st.color = f.color
        w.fills[kind[1]] = None
        w.strokes.extend(sub.strokes)
    else:
        raise ValueError(f"convert: piece {n} is a hole")


def _op_retrace(w, e, ctx):
    tracer = ctx.get("retrace")
    if tracer is None:
        raise ValueError("retrace needs the source picture: run it through 'correct' with the image")
    x0, y0, x1, y1 = (int(round(v)) for v in e["zone"])
    new = tracer(e.get("settings", {}))
    zone = np.zeros((w.size[1] * S, w.size[0] * S), np.uint8)
    zone[y0 * S:y1 * S, x0 * S:x1 * S] = 1
    out = (1 - zone).astype(np.uint8)
    box = (x0, y0, x1, y1)
    # Pieces wholly inside the zone are swapped whole, as each trace drew
    # them; only a piece across the zone's edge is cut there and refitted.
    for i, f in enumerate(list(w.fills)):
        if f is None:
            continue
        if _inside([c for loop in f.loops for c in loop], box):
            w.fills[i] = None
            continue
        m = _mask_of_fill(f, w.size)
        if (m & zone).any():
            w.fills[i:i + 1] = _fills_from_mask(m & out, f.color) or [None]
    w.strokes = [st for st in w.strokes if st is None or not _inside(st.curves, box)]
    by_color: Dict = {}
    for f in new.fills:
        if _inside([c for loop in f.loops for c in loop], box):
            by_color.setdefault(f.color, []).append(f)
            continue
        m = _mask_of_fill(f, w.size) & zone
        if m.any():
            by_color.setdefault(f.color, []).extend(_fills_from_mask(m, f.color))
    # each colour goes in where that colour was painted before, so the order
    # of the inks (coloured under the dark outline) holds
    order = [f.color for f in new.fills]
    for color in sorted(by_color, key=lambda c: order.index(c) if c in order else 0):
        fills = by_color[color]
        last = max([i for i, f in enumerate(w.fills) if f is not None and f.color == color],
                   default=None)
        if last is None:
            later = [i for i, f in enumerate(w.fills) if f is not None and f.color in order
                     and order.index(f.color) > order.index(color)]
            at = min(later) if later else len(w.fills)
            w.fills[at:at] = fills
        else:
            w.fills[last + 1:last + 1] = fills
    w.strokes.extend(st for st in new.strokes if _inside(st.curves, box))


def _inside(curves, box):
    pts = flatten_path(curves, 0.5)
    return bool(len(pts)) and (pts[:, 0].min() >= box[0] and pts[:, 0].max() <= box[2]
                               and pts[:, 1].min() >= box[1] and pts[:, 1].max() <= box[3])


_OPS = {"merge_inks": _op_merge_inks, "recolor": _op_recolor, "unite": _op_unite,
        "subtract": _op_subtract, "trap": _op_trap, "absorb": _op_absorb,
        "convert": _op_convert, "delete": _op_delete, "retrace": _op_retrace}


# ------------------------------------------------------------------ correction
def validate(corr: Dict) -> List[str]:
    errs = []
    if corr.get("schema") != SCHEMA:
        errs.append(f"schema must be {SCHEMA!r}")
    if not isinstance(corr.get("trace"), dict) or "sha256" not in corr["trace"]:
        errs.append("trace must name the sha256 of the pieces it was written against")
    for i, e in enumerate(corr.get("edits", [])):
        op = e.get("op")
        if op not in OPS:
            errs.append(f"edit {i}: op {op!r} is not one of {', '.join(OPS)}")
            continue
        need = {"merge_inks": ["colors"], "recolor": ["pieces", "color"], "unite": ["pieces"],
                "subtract": ["from", "cut"], "trap": ["width"], "absorb": ["pieces"],
                "convert": ["pieces"], "delete": ["pieces"], "retrace": ["zone"]}[op]
        for k in need:
            if k not in e:
                errs.append(f"edit {i} ({op}): needs {k!r}")
    return errs


def template(doc: Dict) -> Dict:
    return {"schema": SCHEMA, "trace": {"sha256": doc["sha256"], "count": doc["count"]},
            "edits": []}


def apply_edit(doc: Dict, edit: Dict, retrace: Optional[Callable] = None,
               source: Optional[np.ndarray] = None) -> Dict:
    """The pieces document after one edit, renumbered."""
    w = _Work(doc)
    _OPS[edit["op"]](w, edit, {"retrace": retrace, "source": source})
    out = document(w.result(), doc.get("source", ""), doc.get("options", {}))
    return out


def apply(doc: Dict, corr: Dict, retrace: Optional[Callable] = None,
          judge: Optional[Callable] = None,
          source: Optional[np.ndarray] = None) -> Tuple[Dict, List[Dict]]:
    """Every edit of a correction in order: the final pieces, and a report per edit.

    Refused (ValueError) when the correction was written against another trace.
    `judge(doc) -> counts` measures each step (the diff view's counts), so the
    report says what every edit changed.
    """
    errs = validate(corr)
    if errs:
        raise ValueError("the correction has problems:\n  " + "\n  ".join(errs))
    if corr["trace"]["sha256"] != doc["sha256"]:
        raise ValueError(f"the correction was written against trace {corr['trace']['sha256'][:12]}, "
                         f"not this one ({doc['sha256'][:12]}): the trace changed, so its piece "
                         f"numbers did too; redo the correction against the new pieces")
    reports = []
    before = judge(doc) if judge else None
    for i, e in enumerate(corr["edits"]):
        try:
            doc = apply_edit(doc, e, retrace, source)
        except (ValueError, KeyError, IndexError) as ex:
            raise ValueError(f"edit {i} ({e.get('op')}): {ex}") from None
        r = {"edit": i, "op": e["op"], "count": doc["count"]}
        if judge:
            after = judge(doc)
            r["counts"] = after
            r["change"] = {k: after[k] - before[k] for k in after if k in before}
            before = after
        reports.append(r)
    return doc, reports


assert set(_OPS) == set(OPS)
