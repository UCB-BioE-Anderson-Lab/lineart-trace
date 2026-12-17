"""A staged comic: atlas sheets plus a storyboard, made into one looping animated SVG.

The storyboard (JSON) names the slides in order, each with its atlas sheet and
its objects in the order they appear, and the timings in the vocabulary of
`timeline` (high, medium, low, or milliseconds):

    {"schema": "lineart.storyboard/1",
     "frame": [960, 600],
     "tempo": {"high": 250, "medium": 750, "low": 5000},
     "slides": [
       {"name": "request", "sheet": "sheets/request.png",
        "objects": [{"name": "scientist"}, {"name": "chair"}, ...,
                    {"name": "speech", "after": "medium"}],
        "hold": "low"}]}

A slide's objects are its sheet's cells 01, 02, ... in order; an object may
name its ``cell`` instead. ``cells`` on a slide gives the cell boxes read by
eye (``[[x0, y0, x1, y1], ...]``, cell 00 first) where the crop marks cannot
be found by measurement, and ``expect`` the number of cells the sheet must
have, so a sheet cut wrongly fails instead of animating the wrong pieces.

Placement is measured, then checked by eye on the slide's check picture. A
wrong one is corrected on the object with ``"box": [x0, y0, x1, y1]``, its ink's
box in the scene read off the grid (the match then refines it), or outright
with ``"place": [x, y, scale]``. Where the sheet drew an object's parts in a
different arrangement from the scene (a tick and a cross further apart),
``"from_scene": [[x0, y0, x1, y1], ...]`` takes the object from the finished
scene itself, inside those boxes. An object drawn with more than the scene shows
(a cabinet the scene has no room for) takes ``"clip": true``: its ink is kept
only where the scene has ink.

Each object is traced in outline mode (spec 3.17); ``"trace": {...}`` on an
object overrides any tracing setting for it, and ``"correction": "file.json"``
applies a correction written against the pieces ``animate --export
slide.object DIR`` gives (see `pathfinder`). Depth is measured too; ``"front": true`` or
``"back": true`` overrides it (a pipette held in a gloved hand, which the
measurement puts behind the person holding it). ``"svg": "file.svg"`` replaces
an object's trace with an SVG of its cell made elsewhere (by the trace-by-agent
skill, or by hand): drawn in the cell's coordinates, it is shifted by where the
object's ink sits in the cell, its paper background is dropped, and it is not
scored here. ``"backing": false`` drops
the paper backing, for open line work drawn over something (a grid over a
dish), whose filled outline would hide what it is drawn over.

For every slide: cut the sheet, place each object in the scene
(`compose.register`), read the depth order from the scene
(`compose.depth_order`), trace each object in colour with a backing in the
paper colour, and check the assembly against cell 00. The output is one SVG:
every slide in its own group, scaled to the frame; every object a group
marked ``data-part="<slide>.<object>"`` with a CSS animation that fades it in
at its time and out when its slide clears, on one clock for the whole cycle.
Under ``prefers-reduced-motion`` nothing moves and the first slide is shown
finished. Each slide's finished scene is also written as a still.
"""
import json
import os
import re
from dataclasses import dataclass, field
from typing import Dict, List, Optional

import cv2
import numpy as np

from . import atlas, compose, diff, pathfinder, pieces, timeline
from .color import to_hex
from .fitting import fit_curve
from .regions import region_contours
from .trace import _path_d

__all__ = ["Slide", "build_slide", "build", "to_svg", "load_board", "trace_one",
           "export_object", "still_svg"]


@dataclass
class Slide:
    name: str
    size: tuple                       # scene cell (w, h)
    paper: tuple                      # BGR
    objects: List[compose.Placed]
    order: List[int]                  # back to front, indices into objects
    evidence: List[Dict]
    check: Dict
    traces: List = field(default_factory=list)
    trace_scores: List[Dict] = field(default_factory=list)


def load_board(path: str) -> Dict:
    with open(path) as f:
        board = json.load(f)
    board["_dir"] = os.path.dirname(os.path.abspath(path))
    return board


def _cells(img, spec: Dict) -> List[atlas.Cell]:
    if spec.get("cells"):
        cells = [atlas.Cell(i, *map(int, b)) for i, b in enumerate(spec["cells"])]
    else:
        cells = atlas.find_cells(img)
    want = spec.get("expect")
    if want is not None and len(cells) != want:
        raise ValueError(f"slide {spec['name']}: the sheet cut into {len(cells)} cells, the "
                         f"storyboard expects {want}; read the cell boxes by eye and give them "
                         f"as 'cells'")
    need = 1 + max(o.get("cell", i + 1) for i, o in enumerate(spec["objects"]))
    if len(cells) < need:
        raise ValueError(f"slide {spec['name']}: {len(cells)} cells, but its objects need {need}")
    return cells


def build_slide(spec: Dict, base_dir: str = ".", trace: bool = True) -> Slide:
    path = spec["sheet"] if os.path.isabs(spec["sheet"]) else os.path.join(base_dir, spec["sheet"])
    img = cv2.imread(path)
    if img is None:
        raise ValueError(f"slide {spec['name']}: cannot read {path}")
    cells = _cells(img, spec)
    pics = atlas.cut(img, cells)
    paper = atlas.paper_of(img)
    scene = pics[0]
    SH, SW = scene.shape[:2]
    crops = []
    for i, o in enumerate(spec["objects"]):
        n = o.get("cell", i + 1)
        if o.get("from_scene"):
            # the atlas drawing does not fit the scene (its parts sit differently):
            # take the object from the finished scene itself, inside the given boxes
            src = np.full_like(scene, paper)
            for bx0, by0, bx1, by1 in o["from_scene"]:
                src[by0:by1, bx0:bx1] = scene[by0:by1, bx0:bx1]
            got = compose.crop_object(src, paper)
            if got is None:
                raise ValueError(f"slide {spec['name']}: {o['name']}: no ink in from_scene")
            crops.append((0, o["name"], got))
            continue
        got = compose.crop_object(pics[n], paper)
        if got is None:
            raise ValueError(f"slide {spec['name']}: cell {n} ({o['name']}) is empty")
        crops.append((n, o["name"], got))
    places, mapping = compose.register_all(scene, [(g[0], g[2], g[3]) for _, _, g in crops])
    for i, o in enumerate(spec["objects"]):
        if o.get("from_scene"):                  # already where it belongs, at scale 1
            _, _, (_, _, x0, y0) = crops[i]
            places[i] = (float(x0), float(y0), 1.0, 1.0)
        elif o.get("place"):                     # read by eye, overriding the measurement
            x, y, s_ = (float(v) for v in o["place"])
            places[i] = (x, y, s_, float("nan"))
        elif o.get("box"):
            # the object's ink box in the scene, read off the grid: it gives the
            # scale and corner, then the match refines both a little
            bx0, by0, bx1, by1 = (float(v) for v in o["box"])
            patch, ink = crops[i][2][0], crops[i][2][1]
            ys, xs = np.nonzero(ink)
            iw, ih = xs.max() - xs.min() + 1, ys.max() - ys.min() + 1
            s0 = ((bx1 - bx0) / iw + (by1 - by0) / ih) / 2
            gx, gy = bx0 - xs.min() * s0, by0 - ys.min() * s0
            places[i] = compose.register(scene, patch, (gx, gy), 8,
                                         np.arange(s0 - 0.03, s0 + 0.0301, 0.01))
    objs = []
    for spec_o, (n, name, (patch, ink, cx0, cy0)), (x, y, s, sc) in zip(spec["objects"], crops, places):
        o = compose.Placed(n, name, patch, ink, compose.silhouette(ink), x, y, s, sc)
        o.extra["in_cell"] = (cx0, cy0)
        if spec_o.get("clip"):
            compose.clip_to_scene(o, scene, paper)
        if spec_o.get("backing") is False:
            # open line work (a grid over a dish): no paper backing, its lines only
            o.sil = cv2.dilate(o.ink, np.ones((3, 3), np.uint8))
            o.extra["backing"] = False
        objs.append(o)
    order, evidence = compose.depth_order(objs, scene, paper)
    # depth read by eye: "front" goes on top, "back" to the bottom
    order = ([i for i in order if spec["objects"][i].get("back")]
             + [i for i in order if not spec["objects"][i].get("back")
                and not spec["objects"][i].get("front")]
             + [i for i in order if spec["objects"][i].get("front")])
    chk = compose.check(objs, order, scene, paper)
    sl = Slide(spec["name"], (SW, SH), paper, objs, order, evidence, chk)
    sl.mapping = mapping
    sl.scene = scene
    if trace:
        for spec_o, o in zip(spec["objects"], objs):
            if spec_o.get("svg"):
                if spec_o.get("from_scene"):
                    raise ValueError(f"object {o.name}: svg is drawn in its cell, so it cannot take from_scene")
                path = spec_o["svg"] if os.path.isabs(spec_o["svg"]) else os.path.join(base_dir, spec_o["svg"])
                sl.traces.append(SvgTrace.read(path, *o.extra["in_cell"]))
                sl.trace_scores.append({"name": o.name, "missing": 0, "extra": 0, "wrong": 0, "near": 0,
                                        "bad": 0, "corrected": "own svg"})
                continue
            res, doc, notes = trace_one(spec_o, o, paper, base_dir)
            sl.traces.append(res)
            d = diff.diff(o.patch, diff.painted(doc, paper), paper)
            c = d["counts"]
            sl.trace_scores.append({"name": o.name, "missing": c["missing"], "extra": c["extra"],
                                    "wrong": c["wrong"], "near": c["near"],
                                    "bad": c["missing"] + c["extra"] + c["wrong"],
                                    "corrected": notes})
    return sl


class SvgTrace:
    """An object's trace given as an SVG of its whole cell, made elsewhere."""

    def __init__(self, body: str, dx: float, dy: float):
        self.body, self.dx, self.dy = body, dx, dy

    @classmethod
    def read(cls, path: str, dx: float, dy: float) -> "SvgTrace":
        with open(path) as f:
            text = f.read()
        m = re.search(r"<svg\b[^>]*>(.*)</svg>", text, re.S)
        if not m:
            raise ValueError(f"{path}: not an SVG")
        body = m.group(1)
        # the cell's paper: a rect with no position, the first thing drawn
        body = re.sub(r"^\s*<rect\b(?![^>]*\b[xy]=)[^>]*/>", "", body, count=1)
        return cls(body, dx, dy)

    def to_svg_group(self, *args, **kw) -> str:
        return f'<g transform="translate({-self.dx:.1f} {-self.dy:.1f})">{self.body}</g>'


def trace_one(spec_o: Dict, o: compose.Placed, paper, base_dir: str = "."):
    """(TraceResult, pieces document, note) for one storyboard object.

    The object's ``trace`` settings override the defaults (spec 3.17), and its
    ``correction`` (a file beside the storyboard, written against the pieces
    ``animate --export`` gives) is applied after; a correction written against
    another trace is refused.
    """
    settings = dict(spec_o.get("trace", {}))
    res = compose.trace_object(o, paper, **settings)
    doc = pieces.document(res, f"{o.name}", {"via": "object", "paper": [int(v) for v in paper],
                                             **settings})
    note = ""
    if spec_o.get("correction"):
        path = spec_o["correction"]
        if not os.path.isabs(path):
            path = os.path.join(base_dir, path)
        with open(path) as f:
            corr = json.load(f)
        retrace = lambda st: compose.trace_object(o, paper, **{**settings, **st})
        try:
            doc, reps = pathfinder.apply(doc, corr, retrace, source=o.patch)
        except ValueError as e:
            raise ValueError(f"object {o.name}: {e}") from None
        res = pieces.to_result(doc)
        note = f"{len(reps)} edits"
    return res, doc, note


def export_object(board: Dict, which: str, out_dir: str) -> Dict:
    """Write one object's picture and pieces, for diff, paths and correct to work on."""
    sname, _, oname = which.partition(".")
    spec = next((s for s in board["slides"] if s["name"] == sname), None)
    if spec is None:
        raise ValueError(f"no slide {sname!r}")
    sl = build_slide(spec, board.get("_dir", "."), trace=False)
    i = next((k for k, o in enumerate(sl.objects) if o.name == oname), None)
    if i is None:
        raise ValueError(f"slide {sname} has no object {oname!r}")
    o, spec_o = sl.objects[i], dict(spec["objects"][i])
    spec_o.pop("correction", None)               # the pieces a correction is written against
    res, doc, _ = trace_one(spec_o, o, sl.paper, board.get("_dir", "."))
    os.makedirs(out_dir, exist_ok=True)
    stem = os.path.join(out_dir, f"{sname}.{oname}")
    cv2.imwrite(stem + ".png", o.patch)
    doc["source"] = os.path.basename(stem + ".png")
    pieces.save(doc, stem + ".pieces.json")
    return {"image": stem + ".png", "pieces": stem + ".pieces.json", "doc": doc,
            "paper": sl.paper}


def build(board: Dict, trace: bool = True) -> List[Slide]:
    return [build_slide(s, board.get("_dir", "."), trace) for s in board["slides"]]


def _outline_d(o: compose.Placed, holes: bool = False) -> str:
    loops = region_contours(o.sil, 16)
    ds = []
    for group in loops:
        for ring in (group if holes else group[:1]):
            c = fit_curve(ring, 1.0, closed=True)
            if c:
                ds.append(_path_d(c, 1.0, 0.0, 0.0, 1, True))
    return " ".join(ds)


def _backing(o: compose.Placed, fill: str) -> str:
    d = _outline_d(o)
    return f'<path class="back" fill="{fill}" stroke="none" d="{d}"/>' if d else ""


def _slide_body(sl: Slide, prefix: str, anim: Optional[List[str]] = None) -> str:
    paper = to_hex(sl.paper)
    out = []
    for k, i in enumerate(sl.order):
        o = sl.objects[i]
        res = sl.traces[i]
        cls = f' class="o {anim[i]}"' if anim else ""
        if isinstance(res, SvgTrace):
            # an SVG of the whole cell paints only inside the object's own outline
            cid = f"clip-{prefix}-{o.name}".replace(".", "-")
            # open line work (no backing) is clipped to its ink, holes and all
            d = _outline_d(o, holes=not o.extra.get("backing", True))
            body = (f'<clipPath id="{cid}"><path clip-rule="evenodd" d="{d}"/></clipPath>'
                    f'<g clip-path="url(#{cid})">{res.to_svg_group()}</g>') if d else res.to_svg_group()
            out.append(f'<g{cls} data-part="{prefix}.{o.name}" data-cell="{o.n:02d}" '
                       f'transform="translate({o.x:.1f} {o.y:.1f}) scale({o.scale:.4f})">'
                       f'{_backing(o, paper) if o.extra.get("backing", True) else ""}{body}</g>')
            continue
        out.append(f'<g{cls} data-part="{prefix}.{o.name}" data-cell="{o.n:02d}" '
                   f'transform="translate({o.x:.1f} {o.y:.1f}) scale({o.scale:.4f})">'
                   f'{_backing(o, paper) if o.extra.get("backing", True) else ""}{res.to_svg_group(1.0, 0, 0, "#17212b")}</g>')
    return "".join(out)


def to_svg(board: Dict, slides: List[Slide]) -> str:
    """The whole cycle as one animated SVG."""
    W, H = board.get("frame", [960, 600])
    tl = timeline.build(board)
    paper = to_hex(slides[0].paper) if slides else "#ffffff"
    css = [f".o{{opacity:0;animation-duration:{tl['cycle']}ms;"
           f"animation-iteration-count:infinite;animation-timing-function:linear}}"]
    groups = []
    for si, (sl, tsl) in enumerate(zip(slides, tl["slides"])):
        anim = [""] * len(sl.objects)
        for i, (o, to) in enumerate(zip(sl.objects, tsl["objects"])):
            nm = f"k{si}_{i}"
            anim[i] = nm
            css.append(timeline.keyframes(nm, to["at"], tsl["end"], tl["cycle"],
                                          tl["appear"], tl["clear"]))
            css.append(f".{nm}{{animation-name:{nm}}}")
        sw, sh = sl.size
        sc = min(W / sw, H / sh)
        tx, ty = (W - sw * sc) / 2, (H - sh * sc) / 2
        groups.append(f'<clipPath id="c{si}"><rect width="{sw}" height="{sh}"/></clipPath>'
                      f'<g class="slide s{si}" data-slide="{sl.name}" '
                      f'transform="translate({tx:.1f} {ty:.1f}) scale({sc:.4f})">'
                      f'<g clip-path="url(#c{si})">{_slide_body(sl, sl.name, anim)}</g></g>')
    css.append("@media (prefers-reduced-motion: reduce){.o{animation:none}.s0 .o{opacity:1}}")
    title = board.get("title", "")
    t = f"<title>{title}</title>" if title else ""
    return (f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {W} {H}" '
            f'width="100%">{t}<style>{"".join(css)}</style>'
            f'<rect width="100%" height="100%" fill="{paper}"/>{"".join(groups)}</svg>')


def still_svg(sl: Slide) -> str:
    """One slide's finished scene, no animation."""
    W, H = sl.size
    return (f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {W} {H}" width="{W}" '
            f'height="{H}"><clipPath id="c"><rect width="{W}" height="{H}"/></clipPath>'
            f'<rect width="100%" height="100%" fill="{to_hex(sl.paper)}"/>'
            f'<g clip-path="url(#c)">{_slide_body(sl, sl.name)}</g></svg>')
