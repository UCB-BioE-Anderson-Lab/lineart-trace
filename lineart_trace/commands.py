"""The reading and naming commands: lineart-trace grid | pieces | name | edges | fit.

    lineart-trace grid   IMAGE -o VIEW.png [--region X0,Y0,X1,Y1] [--step N] [--stretch]
                         [--ruler] [--read READING] [--tiles] [--pieces PIECES] [--edges EDGES]
    lineart-trace pieces IMAGE -o PIECES.json [--view VIEW.png] [--region ...] [trace options]
    lineart-trace name   PIECES NAMING -o SCENE.svg [--layout layered|grouped|flat] [--fragment]
    lineart-trace name   PIECES --template
    lineart-trace edges  IMAGE -o EDGES.json [--view VIEW.png] [--min-len FRAC] [--max N]
    lineart-trace fit    IMAGE READING -o FITTED.json [--view VIEW.png] [--max-move PX]
    lineart-trace atlas  SHEET -o DIR [--view VIEW.png]
    lineart-trace animate STORYBOARD -o COMIC.svg [--stills DIR] [--checks DIR]
    lineart-trace animate STORYBOARD --export SLIDE.OBJECT -o DIR
    lineart-trace diff   IMAGE PIECES -o VIEW.png [--region ...] [--zones N]
    lineart-trace paths  IMAGE PIECES -o VIEW.png [--region ...] [--only N,N]
    lineart-trace correct IMAGE PIECES CORRECTION -o PIECES.json [--view DIFF.png]
                         [--pieces-view PIECES.png]   |   correct IMAGE PIECES --template

Each prints one report on stdout (what it wrote, and the numbers a reader
needs next) and exits 1 with every problem listed on stderr when an input is
wrong. See docs/spec.md sections 3.10, 3.12, 3.16 and 3.17, and the skills in
.claude/skills/ for the procedure a reader follows with them.
"""
import argparse
import json
import os
import sys

import cv2

from . import draw, edges as edges_mod, grid, naming, pieces, reading
from .trace import trace_image

__all__ = ["run"]


def _img(path):
    im = cv2.imread(path, cv2.IMREAD_UNCHANGED)
    if im is None:
        raise SystemExit(_fail(f"cannot read {path}", 2))
    return im


def _fail(msg, code=1):
    print(f"lineart-trace: {msg}", file=sys.stderr)
    return code


def _write_png(path, pic):
    if not cv2.imwrite(path, pic):
        raise SystemExit(_fail(f"cannot write {path}", 2))


def _load_json(path):
    with open(path) as f:
        return json.load(f)


# ------------------------------------------------------------------- grid
def cmd_grid(argv):
    p = argparse.ArgumentParser(prog="lineart-trace grid",
                                description="Draw a picture under a grid in its own pixels.")
    p.add_argument("image")
    p.add_argument("-o", "--out", required=True, help="the PNG to write")
    p.add_argument("--region", help="X0,Y0,X1,Y1 in source pixels: enlarge this part")
    p.add_argument("--step", type=int, help="grid step in source pixels")
    p.add_argument("--stretch", action="store_true", help="spread the brightness, for faint art")
    p.add_argument("--ruler", action="store_true",
                   help="rulers in the margins with a tick per pixel; grid over the art every 10")
    p.add_argument("--read", help="a reading (or fitted reading) to draw back")
    p.add_argument("--no-check", action="store_true",
                   help="with --read, leave out the second look on rows")
    p.add_argument("--tiles", action="store_true",
                   help="with --read, one ruled tile per position instead of one region")
    p.add_argument("--half", type=int, default=20,
                   help="a tile's half width in source pixels (default 20)")
    p.add_argument("--pieces", help="a pieces file to draw, numbered, over the faded picture")
    p.add_argument("--only", help="with --pieces, just these piece numbers (1,2,7)")
    p.add_argument("--edges", help="an edges file to draw, numbered")
    a = p.parse_args(argv)
    img = _img(a.image)
    rd = None
    if a.read:
        rd = _load_json(a.read)
        errs = reading.validate(rd)
        if errs:
            return _fail("the reading has problems:\n  " + "\n  ".join(errs))
    if a.tiles:
        if not rd:
            return _fail("--tiles needs --read: a tile is drawn round each read position")
        cents, labs = [], []
        for i, s in enumerate(rd["shapes"]):
            for k, pt in enumerate(reading.shape_points(s)):
                cents.append(pt)
                labs.append(f"{i}.{k} {s.get('name', '')}".strip())
        sheet = grid.tiles_view(img, cents, labs, a.half, stretch_brightness=a.stretch)
        _write_png(a.out, sheet)
        print(f"tiles {os.path.basename(a.image)}: {len(cents)} positions, half width "
              f"{a.half} px -> {a.out}")
        return 0
    base = draw.fade(img) if a.pieces else img
    try:
        pic, v = grid.grid_view(base, grid.parse_region(a.region), a.step, a.stretch, a.ruler)
    except ValueError as e:
        return _fail(str(e))
    extra = []
    before = pic.copy()
    if a.pieces:
        try:
            doc = pieces.load(a.pieces)
        except ValueError as e:
            return _fail(str(e))
        only = [int(x) for x in a.only.split(",")] if a.only else None
        draw.draw_pieces(pic, v, doc, only)
        extra.append(f"{len(only) if only else doc['count']} pieces")
    if a.edges:
        e = _load_json(a.edges)["edges"]
        draw.draw_edges(pic, v, e)
        extra.append(f"{len(e)} edges")
    if rd:
        draw.draw_reading(pic, v, rd, check=not a.no_check)
        extra.append(f"{len(rd['shapes'])} shapes read")
    pic = draw.keep_margins(pic, before, v)
    _write_png(a.out, pic)
    H, W = img.shape[:2]
    step = a.step or grid.nice_step(max(v.x1 - v.x0, v.y1 - v.y0))
    if a.ruler:
        step = max(step, 10)
    tail = (", " + ", ".join(extra)) if extra else ""
    print(f"grid {os.path.basename(a.image)} {W}x{H}: region {v.x0},{v.y0},{v.x1},{v.y1}, "
          f"step {step} px, {v.scale:.2f} drawn px per source px{tail} -> {a.out}")
    return 0


# ----------------------------------------------------------------- pieces
def cmd_pieces(argv):
    from .cli import _add_trace_args, trace_kwargs
    p = argparse.ArgumentParser(prog="lineart-trace pieces",
                                description="Trace a picture and number its pieces for naming.")
    p.add_argument("image")
    p.add_argument("-o", "--out", required=True, help="the pieces file (JSON) to write")
    p.add_argument("--view", help="also draw the numbered pieces over the grid, as this PNG")
    p.add_argument("--region", help="with --view, X0,Y0,X1,Y1 to enlarge")
    p.add_argument("--step", type=int)
    _add_trace_args(p)
    a = p.parse_args(argv)
    img = _img(a.image)
    kw = trace_kwargs(a)
    res = trace_image(img, **kw)
    doc = pieces.document(res, os.path.basename(a.image),
                          {k: v for k, v in kw.items() if v is not None})
    pieces.save(doc, a.out)
    kinds = {k: sum(1 for q in doc["pieces"] if q["kind"] == k)
             for k in ("region", "hole", "stroke")}
    marks = sum(1 for q in doc["pieces"] if q["kind"] == "region" and q["role"] == "mark")
    chk = pieces.check_exploded(doc)
    print(f"pieces {doc['source']}: {doc['count']} ({kinds['region']} regions, "
          f"{kinds['hole']} holes, {kinds['stroke']} strokes; {marks} regions in holes), "
          f"sha256 {doc['sha256'][:12]} -> {a.out}")
    print(f"exploded painting differs from the carved trace in {chk['differ']} of "
          f"{chk['pixels']} pixels")
    if a.view:
        pic, v = grid.grid_view(draw.fade(img), grid.parse_region(a.region), a.step)
        before = pic.copy()
        draw.draw_pieces(pic, v, doc)
        pic = draw.keep_margins(pic, before, v)
        _write_png(a.view, pic)
        print(f"view -> {a.view}")
    return 0


# ------------------------------------------------------------------- name
def cmd_name(argv):
    p = argparse.ArgumentParser(prog="lineart-trace name",
                                description="Check a naming against its pieces and write "
                                            "the named scene as SVG.")
    p.add_argument("pieces")
    p.add_argument("naming", nargs="?")
    p.add_argument("-o", "--out", help="the SVG to write")
    p.add_argument("--layout", choices=["layered", "grouped", "flat"], default="layered",
                   help="layered (default): part groups in a fills layer then a strokes layer; "
                        "grouped: one group per part; flat: no groups, exact paint order")
    p.add_argument("--fragment", action="store_true", help="a bare <g>, not a document")
    p.add_argument("--color", default="#111111")
    p.add_argument("--background", default="#ffffff")
    p.add_argument("--resolved", help="also write the naming with every area turned into "
                                      "piece numbers, as this file")
    p.add_argument("--template", action="store_true",
                   help="print a naming to fill in: the hash, the count, every piece unnamed")
    a = p.parse_args(argv)
    try:
        doc = pieces.load(a.pieces)
    except ValueError as e:
        return _fail(str(e))
    if a.template:
        print(json.dumps({"of": os.path.basename(a.pieces), "sha256": doc["sha256"],
                          "count": doc["count"], "note": "", "parts": [],
                          "unnamed": list(range(doc["count"]))}, indent=1))
        return 0
    if not a.naming or not a.out:
        return _fail("name needs PIECES NAMING -o SCENE.svg (or PIECES --template)")
    nm, errs = naming.resolve(_load_json(a.naming), doc)
    errs += naming.validate(nm, doc)
    if errs:
        return _fail(f"{a.naming} does not fit {a.pieces}:\n  " + "\n  ".join(errs))
    if a.resolved:
        with open(a.resolved, "w") as f:
            json.dump(nm, f, indent=1)
            f.write("\n")
    svg = naming.to_svg(nm, doc, a.layout, a.color, a.background, standalone=not a.fragment)
    with open(a.out, "w") as f:
        f.write(svg + "\n")
    chk = naming.check_layout(nm, doc, a.layout)
    n_unnamed = len(nm.get("unnamed", []))
    print(f"named {len(nm['parts'])} parts over {doc['count']} pieces ({n_unnamed} unnamed), "
          f"layout {a.layout} -> {a.out}")
    print(f"differs from the carved trace in {chk['differ']} of {chk['pixels']} pixels"
          + ("" if chk["differ"] == 0 or a.layout == "flat" else
             ": the grouping moved pieces in the paint order; --layout flat keeps it exact"))
    return 0


# ------------------------------------------------------------------ edges
def cmd_edges(argv):
    p = argparse.ArgumentParser(prog="lineart-trace edges",
                                description="Number the long straight edges in a picture.")
    p.add_argument("image")
    p.add_argument("-o", "--out", required=True, help="the edges file (JSON) to write")
    p.add_argument("--view", help="also draw them numbered over the grid, as this PNG")
    p.add_argument("--min-len", type=float, default=0.15,
                   help="shortest edge kept, as a fraction of the long side (default 0.15)")
    p.add_argument("--max", type=int, default=20, help="most edges kept (default 20)")
    a = p.parse_args(argv)
    img = _img(a.image)
    found = edges_mod.find_edges(img[:, :, :3] if img.ndim == 3 else img, a.min_len, a.max)
    H, W = img.shape[:2]
    edges_mod.save_edges(found, os.path.basename(a.image), (W, H), a.out)
    longest = f", longest {found[0]['length']:.0f} px" if found else ""
    print(f"edges {os.path.basename(a.image)}: {len(found)}{longest} -> {a.out}")
    if a.view:
        pic, v = grid.grid_view(draw.fade(img, 0.6))
        draw.draw_edges(pic, v, found)
        _write_png(a.view, pic)
        print(f"view -> {a.view}")
    return 0


# -------------------------------------------------------------------- fit
def cmd_fit(argv):
    p = argparse.ArgumentParser(prog="lineart-trace fit",
                                description="Move each shape of a reading onto the ink it describes.")
    p.add_argument("image")
    p.add_argument("reading")
    p.add_argument("-o", "--out", required=True, help="the fitted reading (JSON) to write")
    p.add_argument("--view", help="also draw the fit back over the grid, as this PNG")
    p.add_argument("--region", help="with --view, X0,Y0,X1,Y1 to enlarge")
    p.add_argument("--max-move", type=float, default=8.0,
                   help="farthest a shape may move, in source pixels (default 8)")
    p.add_argument("--blob-max", type=float, default=0.0,
                   help="largest mark a point snaps to the centre of (default 4 x max-move)")
    p.add_argument("--method", default="auto", choices=["auto", "fixed", "otsu", "adaptive"])
    p.add_argument("--invert", action="store_true", default=None,
                   help="the marks are light on a dark ground")
    a = p.parse_args(argv)
    img = _img(a.image)
    rd = _load_json(a.reading)
    errs = reading.validate(rd)
    if errs:
        return _fail("the reading has problems:\n  " + "\n  ".join(errs))
    eds = None
    if rd.get("edges"):
        path = rd["edges"]
        if not os.path.isabs(path):
            path = os.path.join(os.path.dirname(os.path.abspath(a.reading)), path)
        eds = _load_json(path)["edges"]
    try:
        out = reading.fit(img, rd, a.max_move, a.blob_max, a.method, a.invert, eds)
    except ValueError as e:
        return _fail(str(e))
    with open(a.out, "w") as f:
        json.dump(out, f, indent=1)
        f.write("\n")
    counts = {}
    for s in out["shapes"]:
        counts[s["fit"]["status"]] = counts.get(s["fit"]["status"], 0) + 1
    print(f"fit {len(out['shapes'])} shapes within {a.max_move:g} px: "
          + ", ".join(f"{counts.get(k, 0)} {k}" for k in ("fit", "part", "unfit"))
          + f" -> {a.out}")
    for i, s in enumerate(out["shapes"]):
        r = s["fit"]
        bits = [f"{i} {s.get('name', s['type'])}: {r['status']}"]
        if "moved" in r:
            bits.append(f"moved {r['moved']:g} px")
        if "how" in r:
            bits.append(r["how"])
        if s["type"] == "row" and "step" in r:
            bits.append(f"step {r['step']:g} px, worst off row {max(r['off_row']):g} px, "
                        f"gap spread {r['gap_spread']:g}")
        if "why" in r:
            bits.append(r["why"])
        print("  " + ", ".join(bits))
    if a.view:
        pic, v = grid.grid_view(img, grid.parse_region(a.region))
        before = pic.copy()
        draw.draw_reading(pic, v, out)
        pic = draw.keep_margins(pic, before, v)
        _write_png(a.view, pic)
        print(f"view -> {a.view}")
    return 0


def cmd_atlas(argv):
    from . import atlas
    p = argparse.ArgumentParser(prog="lineart-trace atlas",
                                description="Cut an atlas sheet into its crop-marked cells.")
    p.add_argument("sheet")
    p.add_argument("-o", "--out", required=True, help="folder for the cells, cell-00.png first")
    p.add_argument("--view", help="also draw the cells found over the sheet, as this PNG")
    a = p.parse_args(argv)
    img = _img(a.sheet)[:, :, :3]
    try:
        cells = atlas.find_cells(img)
    except ValueError as e:
        return _fail(f"{e}\n  read the cell boxes off the grid (lineart-trace grid) and give "
                     f"them to the storyboard as 'cells'")
    os.makedirs(a.out, exist_ok=True)
    for c, pic in zip(cells, atlas.cut(img, cells)):
        cv2.imwrite(os.path.join(a.out, f"cell-{c.n:02d}.png"), pic)
    print(f"atlas {os.path.basename(a.sheet)}: {len(cells)} cells -> {a.out}")
    for c in cells:
        print(f"  {c.n:02d} {','.join(str(v) for v in c.box)} ({c.size[0]}x{c.size[1]})")
    if a.view:
        pic, v = grid.grid_view(img, None)
        for c in cells:
            x0, y0 = v.to_canvas(c.x0, c.y0)
            x1, y1 = v.to_canvas(c.x1, c.y1)
            cv2.rectangle(pic, (int(x0), int(y0)), (int(x1), int(y1)), (0, 0, 220), 2)
            cv2.putText(pic, f"{c.n:02d}", (int(x0) + 4, int(y0) + 18), cv2.FONT_HERSHEY_SIMPLEX,
                        0.55, (0, 0, 220), 2)
        _write_png(a.view, pic)
        print(f"view -> {a.view}")
    return 0


def cmd_animate(argv):
    import numpy as np
    from . import animate, timeline
    p = argparse.ArgumentParser(prog="lineart-trace animate",
                                description="Build a staged comic from atlas sheets and a "
                                            "storyboard, as one looping animated SVG.")
    p.add_argument("storyboard")
    p.add_argument("-o", "--out", required=True,
                   help="the animated SVG to write (with --export, a folder)")
    p.add_argument("--stills", help="folder for each slide's finished scene, as SVG")
    p.add_argument("--checks", help="folder for each slide's check picture: the scene beside "
                                    "the placed objects, as PNG")
    p.add_argument("--export", metavar="SLIDE.OBJECT",
                   help="instead of building, write that object's picture and pieces to the "
                        "folder given by -o, for diff, paths and correct")
    a = p.parse_args(argv)
    board = animate.load_board(a.storyboard)
    if a.export:
        try:
            got = animate.export_object(board, a.export, a.out)
        except (ValueError, KeyError) as e:
            return _fail(str(e))
        doc = got["doc"]
        print(f"export {a.export}: {doc['count']} pieces, sha256 {doc['sha256'][:12]} -> "
              f"{got['image']}, {got['pieces']}")
        return 0
    try:
        tl = timeline.build(board)
        slides = animate.build(board)
    except (ValueError, KeyError) as e:
        return _fail(str(e))
    with open(a.out, "w") as f:
        f.write(animate.to_svg(board, slides))
    print(f"animate {len(slides)} slides, cycle {tl['cycle'] / 1000:g} s "
          f"(high {tl['tempo']['high']}, medium {tl['tempo']['medium']}, "
          f"low {tl['tempo']['low']} ms) -> {a.out}")
    for sl, ts in zip(slides, tl["slides"]):
        c = sl.check
        worst = max(sl.trace_scores, key=lambda t: t["bad"])
        fixed = [t["name"] for t in sl.trace_scores if t["corrected"]]
        print(f"  {sl.name}: {len(sl.objects)} objects, built at {ts['built'] / 1000:g} s, "
              f"clears by {ts['end'] / 1000:g} s; scene coverage {c['coverage']:g}, "
              f"spill {c['spill']:g}, unaccounted {c['unaccounted']:g}; "
              f"traces off by {sum(t['bad'] for t in sl.trace_scores)} px, most {worst['name']} "
              f"{worst['bad']}" + (f"; corrected: {', '.join(fixed)}" if fixed else ""))
        print("    back to front: " + ", ".join(sl.objects[i].name for i in sl.order))
        print("    placed: " + ", ".join(
            f"{o.name} {o.scale:.2f}" + ("" if o.score != o.score else f" ({o.score:.2f})")
            for o in sl.objects))
    if a.stills:
        os.makedirs(a.stills, exist_ok=True)
        for sl in slides:
            with open(os.path.join(a.stills, f"{sl.name}.svg"), "w") as f:
                f.write(animate.still_svg(sl))
        print(f"stills -> {a.stills}")
    if a.checks:
        os.makedirs(a.checks, exist_ok=True)
        for sl in slides:
            scene = sl.scene
            gap = np.full((scene.shape[0], 8, 3), 90, np.uint8)
            _write_png(os.path.join(a.checks, f"{sl.name}.png"),
                       np.hstack([scene, gap, sl.check["painted"]]))
        print(f"checks -> {a.checks}")
    return 0


def _paper_of(img, doc):
    from .color import paper_color
    if doc.get("options", {}).get("paper"):
        return tuple(doc["options"]["paper"])
    return tuple(int(v) for v in paper_color(img[:, :, :3]))


def _report_diff(d, doc, zones):
    from . import diff as diff_mod
    c = d["counts"]
    print(f"  missing {c['missing']}, extra {c['extra']}, wrong colour {c['wrong']}, "
          f"near {c['near']} (of {c['ink']} ink px)")
    worst = diff_mod.piece_scores(doc, d)[:8]
    if worst:
        print("  worst pieces: " + ", ".join(
            f"{r['n']} {r['kind']} {r['color'] or ''} {r['bad']}".replace("  ", " ")
            for r in worst))
    zs = [z for z in diff_mod.zone_scores(d, zones) if z["bad"]][:6]
    if zs:
        print(f"  worst {zones} px zones: " + ", ".join(
            f"{','.join(str(v) for v in z['zone'])} {z['bad']}" for z in zs))


def cmd_diff(argv):
    from . import diff as diff_mod
    p = argparse.ArgumentParser(prog="lineart-trace diff",
                                description="Draw a trace against its source, coloured by what "
                                            "is wrong, and say where.")
    p.add_argument("image")
    p.add_argument("pieces")
    p.add_argument("-o", "--out", required=True, help="the diff view (PNG) to write")
    p.add_argument("--region", help="X0,Y0,X1,Y1 to enlarge")
    p.add_argument("--zones", type=int, default=50, help="side of the scored zones (default 50)")
    p.add_argument("--no-near", action="store_true", help="leave the near band undrawn")
    a = p.parse_args(argv)
    img = _img(a.image)[:, :, :3]
    try:
        doc = pieces.load(a.pieces)
    except ValueError as e:
        return _fail(str(e))
    paper = _paper_of(img, doc)
    d = diff_mod.diff(img, diff_mod.painted(doc, paper), paper)
    pic, _ = diff_mod.draw_diff(img, d, doc, grid.parse_region(a.region), show_near=not a.no_near)
    _write_png(a.out, pic)
    print(f"diff {os.path.basename(a.image)} against {os.path.basename(a.pieces)} -> {a.out}")
    _report_diff(d, doc, a.zones)
    return 0


def cmd_paths(argv):
    from . import diff as diff_mod
    p = argparse.ArgumentParser(prog="lineart-trace paths",
                                description="Draw only the traced paths, anchors numbered, over "
                                            "the source's edges.")
    p.add_argument("image")
    p.add_argument("pieces")
    p.add_argument("-o", "--out", required=True, help="the path view (PNG) to write")
    p.add_argument("--region", help="X0,Y0,X1,Y1 to enlarge")
    p.add_argument("--only", help="comma-separated piece numbers")
    a = p.parse_args(argv)
    img = _img(a.image)[:, :, :3]
    try:
        doc = pieces.load(a.pieces)
    except ValueError as e:
        return _fail(str(e))
    only = [int(v) for v in a.only.split(",")] if a.only else None
    pic, v = diff_mod.draw_paths(img, doc, grid.parse_region(a.region), only)
    _write_png(a.out, pic)
    shown = [q for q in doc["pieces"] if only is None or q["n"] in only]
    print(f"paths {len(shown)} pieces, {sum(len(q['curves']) for q in shown)} anchors -> {a.out}")
    return 0


def cmd_correct(argv):
    from . import diff as diff_mod, pathfinder
    from .compose import trace_patch
    p = argparse.ArgumentParser(prog="lineart-trace correct",
                                description="Apply a correction (pathfinder edits) to a trace's "
                                            "pieces, reporting what each edit changed.")
    p.add_argument("image")
    p.add_argument("pieces")
    p.add_argument("correction", nargs="?")
    p.add_argument("-o", "--out", help="the corrected pieces (JSON) to write")
    p.add_argument("--template", action="store_true",
                   help="print an empty correction bound to these pieces")
    p.add_argument("--view", help="the diff view of the result (PNG)")
    p.add_argument("--pieces-view", help="the corrected pieces numbered (PNG), to write the next edit")
    p.add_argument("--region", help="X0,Y0,X1,Y1 to enlarge in the views")
    a = p.parse_args(argv)
    img = _img(a.image)[:, :, :3]
    try:
        doc = pieces.load(a.pieces)
    except ValueError as e:
        return _fail(str(e))
    if a.template:
        print(json.dumps(pathfinder.template(doc), indent=1))
        return 0
    if not a.correction or not a.out:
        return _fail("give a correction file and -o, or --template")
    corr = _load_json(a.correction)
    paper = _paper_of(img, doc)
    opts = {k: v for k, v in doc.get("options", {}).items() if k not in ("via", "paper")}

    def retrace(settings):
        kw = {**opts, **settings}
        if doc.get("options", {}).get("via") == "object":
            return trace_patch(img, paper, **kw)
        return trace_image(img, **kw)

    judge = lambda dd: diff_mod.diff(img, diff_mod.painted(dd, paper), paper)["counts"]
    try:
        out, reps = pathfinder.apply(doc, corr, retrace, judge, source=img)
    except ValueError as e:
        return _fail(str(e))
    pieces.save(out, a.out)
    print(f"correct {len(reps)} edits: {doc['count']} pieces -> {out['count']}, "
          f"sha256 {out['sha256'][:12]} -> {a.out}")
    first = judge(doc)
    print(f"  before: missing {first['missing']}, extra {first['extra']}, "
          f"wrong colour {first['wrong']}, near {first['near']}")
    for r in reps:
        ch = r["change"]
        print(f"  {r['edit']} {r['op']}: missing {ch['missing']:+d}, extra {ch['extra']:+d}, "
              f"wrong colour {ch['wrong']:+d}, near {ch['near']:+d} ({r['count']} pieces)")
    if a.view:
        d = diff_mod.diff(img, diff_mod.painted(out, paper), paper)
        pic, _ = diff_mod.draw_diff(img, d, out, grid.parse_region(a.region))
        _write_png(a.view, pic)
        print(f"view -> {a.view}")
    if a.pieces_view:
        pic, v = grid.grid_view(draw.fade(img), grid.parse_region(a.region))
        before = pic.copy()
        draw.draw_pieces(pic, v, out)
        _write_png(a.pieces_view, draw.keep_margins(pic, before, v))
        print(f"pieces view -> {a.pieces_view}")
    return 0


COMMANDS = {"grid": cmd_grid, "pieces": cmd_pieces, "name": cmd_name,
            "edges": cmd_edges, "fit": cmd_fit, "atlas": cmd_atlas, "animate": cmd_animate,
            "diff": cmd_diff, "paths": cmd_paths, "correct": cmd_correct}


def run(name, argv):
    try:
        return COMMANDS[name](argv)
    except SystemExit as e:
        return e.code if isinstance(e.code, int) else 1
