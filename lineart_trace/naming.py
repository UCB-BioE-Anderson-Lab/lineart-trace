"""A naming: a trace's numbered pieces grouped into named parts (spec sections 2 and 3.10).

The reader looks at the pieces view (every piece in its own colour with its
number, over the grid) and writes a naming file:

    {"of": "pieces.json",
     "sha256": "<the pieces file's sha256>",
     "count": 100,
     "parts": [{"name": "room", "pieces": [0, 1, 2]},
               {"name": "person.face", "pieces": [9], "arrive": 3},
               {"name": "person.hand.left", "pieces": [40, 41]}],
     "unnamed": [57],
     "note": "what the picture is, in a sentence"}

Rules, each checked by `validate`, which returns every problem found rather
than the first:

- ``sha256`` and ``count`` must match the pieces file: a naming written
  against a different trace is refused, never applied to numbers that moved;
- every piece appears exactly once, in one part or in ``unnamed``;
- a name is lower case dotted words (letters, digits, ``_`` and ``-``), and
  no two parts share a name;
- anything else on a part (``arrive``, ``role``, ...) is carried through to
  the SVG as a ``data-`` attribute for later families such as animation.

Naming a hundred pieces one number at a time is slow, so a part may also say
``"inside": [x0, y0, x1, y1]`` or ``"inside": [[x, y], ...]`` (a polygon), read
off the grid: `resolve` turns it into the numbers of every piece lying wholly
inside, leaving out pieces some part or ``unnamed`` lists by number. Where two
parts' areas both hold a piece, the smaller area wins, so a box round a face
inside a box round the person gives the face its own part. ``"unnamed":
"rest"`` says, deliberately, that every piece left over is unnamed. `resolve`
writes the result as numbers, which is what a naming stores and is checked as.

Parts nest by name: ``person.hand.left`` sits inside ``person.hand`` inside
``person``, whether or not those parents have pieces of their own.

`to_svg` writes the named scene. Every path carries ``data-part`` (its part's
full name), ``data-piece`` and ``data-role``, so a part is selectable as
``[data-part="person.hand"]`` and a subtree as ``[data-part^="person."]``.
SVG paints in document order, so a group is also a place in the paint order,
and the layouts trade one against the other:

- ``layered`` (the default): four layers, solids, holes, marks and strokes
  (see `pieces`), each holding one ``<g data-part=...>`` per part, parents
  around children. A part with pieces in several layers is a group in each.
  The layers keep the paint order that matters; inside one, pieces seldom
  overlap.
- ``grouped``: one group per part, wherever its first piece is painted. A
  part's strokes then paint before fills of later parts, which can cover them.
- ``flat``: every piece in exact paint order, no groups.

`check_layout` renders the chosen layout and counts the pixels that differ
from the carved trace, so which layout is safe for a picture is measured.
"""
import re
from typing import Dict, List, Optional, Tuple

from .pieces import check_exploded, paint_order
from .trace import _path_d

__all__ = ["validate", "resolve", "to_svg", "grouped_order", "check_layout", "NAME_RE"]

NAME_RE = re.compile(r"^[a-z0-9_-]+(\.[a-z0-9_-]+)*$")
_RESERVED = {"name", "pieces", "inside"}


def _area_poly(inside):
    import numpy as np
    if len(inside) == 4 and all(isinstance(v, (int, float)) for v in inside):
        x0, y0, x1, y1 = inside
        return np.array([[x0, y0], [x1, y0], [x1, y1], [x0, y1]], np.float32)
    return np.array(inside, np.float32)


def resolve(naming: Dict, doc: Dict) -> Tuple[Dict, List[str]]:
    """The naming with every ``inside`` area and ``"unnamed": "rest"`` turned into numbers.

    Returns (resolved naming, problems). Pieces listed by number anywhere are
    never taken by an area.
    """
    import copy

    import cv2
    import numpy as np

    from .raster import flatten_path
    nm = copy.deepcopy(naming)
    errs: List[str] = []
    listed = {n for part in nm.get("parts", []) for n in part.get("pieces", [])}
    if isinstance(nm.get("unnamed"), list):
        listed |= set(nm["unnamed"])
    areas = []
    for part in nm.get("parts", []):
        if "inside" not in part:
            continue
        try:
            poly = _area_poly(part["inside"])
            assert poly.ndim == 2 and poly.shape[1] == 2 and len(poly) >= 3
        except Exception:
            errs.append(f"part {part.get('name')!r}: inside is [x0, y0, x1, y1] or a polygon "
                        "of [x, y] points")
            continue
        areas.append((abs(float(cv2.contourArea(poly))), part, poly))
    if areas:
        areas.sort(key=lambda t: t[0])           # smallest first: it wins
        taken = set()
        for p in doc["pieces"]:
            if p["n"] in listed:
                continue
            pts = flatten_path(p["curves"], 1.0)
            for _, part, poly in areas:
                if all(cv2.pointPolygonTest(poly, (float(x), float(y)), False) >= 0
                       for x, y in pts):
                    part.setdefault("pieces", []).append(p["n"])
                    taken.add(p["n"])
                    break
        for _, part, _ in areas:
            part["pieces"] = sorted(part.get("pieces", []))
            part.pop("inside")
            if not part["pieces"]:
                errs.append(f"part {part.get('name')!r}: no piece lies wholly inside its area "
                            "(an area takes only whole pieces: widen it, or zoom in and reread)")
                part["_area_empty"] = True
        listed |= taken
    if nm.get("unnamed") == "rest":
        nm["unnamed"] = [n for n in range(doc["count"]) if n not in listed]
    return nm, errs


def validate(naming: Dict, doc: Dict) -> List[str]:
    """Every problem with `naming` against the pieces document `doc`; empty if none."""
    errs: List[str] = []
    if naming.get("sha256") != doc["sha256"]:
        errs.append(f"written against pieces {str(naming.get('sha256'))[:12]}, but these "
                    f"pieces are {doc['sha256'][:12]}: the trace changed, so redo the naming")
    if naming.get("count") != doc["count"]:
        errs.append(f"written for {naming.get('count')} pieces, the trace has {doc['count']}")
    seen: Dict[int, str] = {}
    names = set()
    for i, part in enumerate(naming.get("parts", [])):
        name = part.get("name")
        if not isinstance(name, str) or not NAME_RE.match(name):
            errs.append(f"part {i}: {name!r} is not a name (lower case dotted words)")
        elif name in names:
            errs.append(f"part {name!r} is named twice")
        names.add(name)
        if not part.get("pieces") and not part.get("_area_empty"):
            errs.append(f"part {name!r} has no pieces")
        for n in part.get("pieces", []):
            _claim(n, f"part {name!r}", seen, doc["count"], errs)
    for n in naming.get("unnamed", []):
        _claim(n, "unnamed", seen, doc["count"], errs)
    missing = [n for n in range(doc["count"]) if n not in seen]
    if missing:
        errs.append(f"{len(missing)} piece(s) in no part and not listed unnamed: "
                    + _ranges(missing))
    return errs


def _claim(n, where, seen, count, errs):
    if not isinstance(n, int) or not 0 <= n < count:
        errs.append(f"{where}: piece {n!r} does not exist (0 to {count - 1})")
    elif n in seen:
        errs.append(f"piece {n} is in {seen[n]} and in {where}")
    else:
        seen[n] = where


def _ranges(ns: List[int]) -> str:
    out, i = [], 0
    while i < len(ns):
        j = i
        while j + 1 < len(ns) and ns[j + 1] == ns[j] + 1:
            j += 1
        out.append(str(ns[i]) if i == j else f"{ns[i]} to {ns[j]}")
        i = j + 1
    return ", ".join(out)


def _part_of(naming: Dict) -> Dict[int, Dict]:
    return {n: part for part in naming.get("parts", []) for n in part["pieces"]}


def _tree(naming: Dict, order: List[int]) -> List[Tuple[str, List]]:
    """Nested (name, children) groups; children are piece numbers or subtrees.

    Each group sits where its first piece is painted; pieces inside a group
    keep paint order.
    """
    rank = {n: i for i, n in enumerate(order)}
    part_of = _part_of(naming)
    # every name and all its prefixes
    names = set()
    for part in naming.get("parts", []):
        bits = part["name"].split(".")
        for k in range(1, len(bits) + 1):
            names.add(".".join(bits[:k]))
    first: Dict[str, int] = {}
    for n in order:
        part = part_of.get(n)
        if not part:
            continue
        bits = part["name"].split(".")
        for k in range(1, len(bits) + 1):
            first.setdefault(".".join(bits[:k]), rank[n])

    def parent(nm):
        return nm.rsplit(".", 1)[0] if "." in nm else None

    def build(prefix):
        kids = ([(first.get(nm, 10 ** 9), "group", nm) for nm in sorted(names)
                 if parent(nm) == prefix]
                + [(rank[n], "piece", n) for n in order
                   if (part_of[n]["name"] if n in part_of else None) == prefix])
        kids.sort(key=lambda t: (t[0], t[1], str(t[2])))
        out = []
        for _, kind, val in kids:
            if kind == "group":
                sub = build(val)
                if sub:                      # a group with no piece in this order is left out
                    out.append((kind, val, sub))
            else:
                out.append((kind, val, None))
        return out

    return build(None)


def _layers(doc: Dict) -> List[Tuple[str, List[int]]]:
    """Paint order split into layers that grouping cannot reorder across.

    solids (regions' outer boundaries), holes (painted back over them), marks
    (regions lying in another's hole, with their own holes), strokes. Inside a
    layer pieces rarely overlap, so grouping them by part keeps the picture.
    """
    by_n = {p["n"]: p for p in doc["pieces"]}

    def layer(p):
        if p["kind"] == "stroke":
            return "strokes"
        if p["kind"] == "hole":
            return "marks" if by_n[p["parent"]]["role"] == "mark" else "holes"
        return "marks" if p["role"] == "mark" else "solids"

    order = paint_order(doc["pieces"])
    names = ("solids", "holes", "marks", "strokes")
    return [(nm, [n for n in order if layer(by_n[n]) == nm]) for nm in names
            if any(layer(by_n[n]) == nm for n in order)]


def _walk_order(nodes, out):
    for kind, val, kids in nodes:
        if kind == "piece":
            out.append(val)
        else:
            _walk_order(kids, out)
    return out


def layout_order(naming: Dict, doc: Dict, layout: str) -> List[int]:
    """The order a layout paints pieces in."""
    if layout == "flat":
        return paint_order(doc["pieces"])
    if layout == "grouped":
        return _walk_order(_tree(naming, paint_order(doc["pieces"])), [])
    if layout == "layered":
        out: List[int] = []
        for _, ns in _layers(doc):
            _walk_order(_tree(naming, ns), out)
        return out
    raise ValueError(f"layout is layered, grouped or flat, not {layout!r}")


def grouped_order(naming: Dict, doc: Dict) -> List[int]:
    """The order the grouped layout paints pieces in."""
    return layout_order(naming, doc, "grouped")


def check_layout(naming: Dict, doc: Dict, layout: str = "layered") -> Dict:
    """Pixels where the layout's painting differs from the carved trace."""
    return check_exploded(doc, layout_order(naming, doc, layout))


def _attr(v) -> str:
    return (str(v).replace("&", "&amp;").replace('"', "&quot;")
            .replace("<", "&lt;").replace(">", "&gt;"))


def _path(p: Dict, part: Optional[Dict], color: str, background: str, places: int) -> str:
    closed = p["kind"] != "stroke" or p.get("closed", False)
    d = _path_d(p["curves"], 1.0, 0.0, 0.0, places, closed)
    tag = f' data-piece="{p["n"]}" data-role="{p["role"]}"'
    if part:
        tag += f' data-part="{_attr(part["name"])}"'
    if p["kind"] == "stroke":
        return (f'<path{tag} fill="none" stroke="{p["color"] or color}" '
                f'stroke-width="{max(0.4, p["width"]):.2f}" stroke-linecap="round" '
                f'stroke-linejoin="round" d="{d}"/>')
    fill = background if p["kind"] == "hole" else (p["color"] or color)
    return f'<path{tag} fill="{fill}" stroke="none" d="{d}"/>'


def to_svg(naming: Dict, doc: Dict, layout: str = "layered", color: str = "#111111",
           background: str = "#ffffff", places: int = 1, standalone: bool = True) -> str:
    """The named scene as SVG. Call `validate` first; this assumes a valid naming."""
    by_n = {p["n"]: p for p in doc["pieces"]}
    part_of = _part_of(naming)
    meta = {part["name"]: part for part in naming.get("parts", [])}
    body: List[str] = []
    if layout == "flat":
        for n in paint_order(doc["pieces"]):
            body.append(_path(by_n[n], part_of.get(n), color, background, places))
    elif layout in ("grouped", "layered"):
        def walk(nodes):
            for kind, val, kids in nodes:
                if kind == "piece":
                    body.append(_path(by_n[val], part_of.get(val), color, background, places))
                else:
                    extra = "".join(f' data-{k}="{_attr(v)}"'
                                    for k, v in meta.get(val, {}).items()
                                    if k not in _RESERVED and not k.startswith("_"))
                    body.append(f'<g data-part="{_attr(val)}"{extra}>')
                    walk(kids)
                    body.append("</g>")
        if layout == "grouped":
            walk(_tree(naming, paint_order(doc["pieces"])))
        else:
            for name, ns in _layers(doc):
                body.append(f'<g data-layer="{name}">')
                walk(_tree(naming, ns))
                body.append("</g>")
    else:
        raise ValueError(f"layout is layered, grouped or flat, not {layout!r}")
    g = "".join(body)
    if not standalone:
        return f"<g>{g}</g>"
    W, H = doc["size"]
    bg = f'<rect width="100%" height="100%" fill="{background}"/>' if background else ""
    title = _attr(naming.get("note", ""))
    desc = f"<desc>{title}</desc>" if title else ""
    return (f'<svg xmlns="http://www.w3.org/2000/svg" width="{W}" height="{H}" '
            f'viewBox="0 0 {W} {H}">{desc}{bg}{g}</svg>')
