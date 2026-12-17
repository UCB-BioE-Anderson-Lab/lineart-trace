"""The grid view, pieces, naming, readings and their fit (spec sections 2, 3.10 and 3.16)."""
import json
import os
import subprocess
import sys

import cv2
import numpy as np
import pytest

from lineart_trace import draw, edges, grid, naming, pieces, reading
from lineart_trace.trace import trace_image

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


# ------------------------------------------------------------------ fixtures
def scene():
    """A filled ring with a dot in its hole, a line, and a row of five dots."""
    im = np.full((300, 400), 255, np.uint8)
    cv2.circle(im, (100, 100), 85, 0, -1)
    cv2.circle(im, (100, 100), 30, 255, -1)          # the hole
    cv2.circle(im, (100, 100), 8, 0, -1)             # a mark in the hole
    cv2.line(im, (200, 40), (370, 40), 0, 4)
    for k in range(5):
        cv2.circle(im, (200 + 40 * k, 200), 6, 0, -1)
    return im


@pytest.fixture(scope="module")
def doc():
    return pieces.document(trace_image(scene()), "scene.png")


def by_kind(d, kind):
    return [p for p in d["pieces"] if p["kind"] == kind]


# ---------------------------------------------------------------- grid view
def test_grid_view_maps_region_corners_inside_the_margins():
    im = scene()
    pic, v = grid.grid_view(im, (100, 50, 300, 150))
    assert (v.x0, v.y0, v.x1, v.y1) == (100, 50, 300, 150)
    assert v.to_canvas(100, 50) == (grid.MARGIN, grid.MARGIN)
    x1, y1 = v.to_canvas(300, 150)
    assert x1 == grid.MARGIN + 1100            # the long side is drawn 1100 across
    assert pic.shape[1] == x1 + grid.MARGIN and pic.shape[0] == y1 + grid.MARGIN


def test_grid_numbers_sit_in_the_margins_not_on_the_art():
    """The top margin carries the x numbers; a blank picture's art stays near white."""
    im = np.full((200, 200), 255, np.uint8)
    pic, v = grid.grid_view(im, step=50)
    assert pic[:grid.MARGIN].max() > 0                     # numbers drawn up there
    art = pic[grid.MARGIN:-grid.MARGIN, grid.MARGIN:-grid.MARGIN]
    assert art.min() > 100                                 # only faint lines over the art


def test_grid_region_outside_the_picture_is_refused():
    with pytest.raises(ValueError):
        grid.grid_view(scene(), (500, 500, 600, 600))


def test_tiles_three_to_a_row():
    sheet = grid.tiles_view(scene(), [(200, 200), (240, 200), (280, 200), (320, 200)])
    one = grid.tiles_view(scene(), [(200, 200)])
    assert sheet.shape[0] == 2 * one.shape[0] and sheet.shape[1] == 3 * one.shape[1]


# ------------------------------------------------------------------- pieces
def test_pieces_number_regions_holes_and_strokes(doc):
    assert [p["n"] for p in doc["pieces"]] == list(range(doc["count"]))
    ring = [p for p in by_kind(doc, "region") if p["role"] == "solid"]
    holes = by_kind(doc, "hole")
    assert len(holes) >= 1 and all(h["parent"] in [r["n"] for r in ring] for h in holes)
    assert len(by_kind(doc, "stroke")) >= 1


def test_a_region_in_a_hole_is_a_mark_painted_after_the_holes(doc):
    marks = [p for p in by_kind(doc, "region") if p["role"] == "mark"]
    assert len(marks) == 1, "the dot inside the ring's hole is a mark"
    order = pieces.paint_order(doc["pieces"])
    hole = by_kind(doc, "hole")[0]["n"]
    assert order.index(marks[0]["n"]) > order.index(hole)


def test_exploded_painting_is_the_carved_picture(doc):
    assert pieces.check_exploded(doc)["differ"] == 0


def test_exploded_check_bites_when_the_mark_is_painted_under_the_hole(doc):
    """The check is real: painting the mark before the hole hides it, and it says so."""
    order = pieces.paint_order(doc["pieces"])
    mark = [p for p in by_kind(doc, "region") if p["role"] == "mark"][0]["n"]
    bad = [mark] + [n for n in order if n != mark]
    assert pieces.check_exploded(doc, bad)["differ"] > 50


def test_pieces_file_round_trips_and_refuses_edits(doc, tmp_path):
    path = str(tmp_path / "p.json")
    pieces.save(doc, path)
    assert pieces.load(path)["sha256"] == doc["sha256"]
    d = json.load(open(path))
    d["pieces"][0]["curves"][0][0][0] += 5
    json.dump(d, open(path, "w"))
    with pytest.raises(ValueError, match="edited"):
        pieces.load(path)


# ------------------------------------------------------------------- naming
def full_naming(doc, **over):
    stroke_ns = [p["n"] for p in doc["pieces"] if p["kind"] == "stroke"]
    region_ns = [p["n"] for p in doc["pieces"] if p["kind"] != "stroke"]
    nm = {"sha256": doc["sha256"], "count": doc["count"],
          "parts": [{"name": "ring", "pieces": region_ns, "arrive": 1},
                    {"name": "marks.lines", "pieces": stroke_ns}],
          "unnamed": []}
    nm.update(over)
    return nm


def test_a_complete_naming_is_valid(doc):
    assert naming.validate(full_naming(doc), doc) == []


def test_naming_against_another_trace_is_refused(doc):
    errs = naming.validate(full_naming(doc, sha256="0" * 64), doc)
    assert any("redo the naming" in e for e in errs)


def test_every_piece_named_exactly_once(doc):
    nm = full_naming(doc)
    dropped = nm["parts"][0]["pieces"].pop()
    nm["parts"][1]["pieces"].append(nm["parts"][1]["pieces"][0])
    errs = naming.validate(nm, doc)
    assert any("in no part" in e and str(dropped) in e for e in errs)
    assert any("is in part 'marks.lines' and in part 'marks.lines'" in e for e in errs)


def test_names_are_lower_case_dotted_words(doc):
    nm = full_naming(doc)
    nm["parts"][0]["name"] = "Ring Left"
    assert any("not a name" in e for e in naming.validate(nm, doc))


def test_inside_areas_resolve_to_numbers_and_the_smaller_area_wins(doc):
    nm = {"sha256": doc["sha256"], "count": doc["count"], "unnamed": "rest",
          "parts": [{"name": "ring", "inside": [30, 30, 170, 170]},
                    {"name": "ring.dot", "inside": [85, 85, 115, 115]}]}
    res, errs = naming.resolve(nm, doc)
    assert errs == [] and naming.validate(res, doc) == []
    mark = [p for p in by_kind(doc, "region") if p["role"] == "mark"][0]["n"]
    dot = next(p for p in res["parts"] if p["name"] == "ring.dot")
    assert dot["pieces"] == [mark]
    ring = next(p for p in res["parts"] if p["name"] == "ring")
    assert mark not in ring["pieces"] and ring["pieces"]
    assert sorted(ring["pieces"] + dot["pieces"] + res["unnamed"]) == list(range(doc["count"]))


def test_an_area_holding_no_whole_piece_says_so(doc):
    nm = {"sha256": doc["sha256"], "count": doc["count"], "unnamed": "rest",
          "parts": [{"name": "nothing", "inside": [380, 280, 399, 299]}]}
    _, errs = naming.resolve(nm, doc)
    assert any("no piece lies wholly inside" in e for e in errs)


def test_svg_carries_part_names_nested_and_extra_data(doc):
    nm = full_naming(doc)
    svg = naming.to_svg(nm, doc, "layered")
    assert '<g data-part="marks"><g data-part="marks.lines">' in svg
    assert 'data-part="ring" data-arrive="1"' in svg
    assert svg.count("data-piece=") == doc["count"]


@pytest.mark.parametrize("layout", ["layered", "grouped", "flat"])
def test_every_layout_paints_the_trace_on_this_scene(doc, layout):
    assert naming.check_layout(full_naming(doc), doc, layout)["differ"] == 0


# ------------------------------------------------------------- reading, fit
def test_reading_validation_lists_every_problem():
    errs = reading.validate({"shapes": [{"type": "blob"}, {"type": "point"},
                                        {"type": "box", "box": [5, 5, 1, 1]}]})
    assert len(errs) == 3


def test_point_snaps_to_the_centre_of_its_mark():
    out = reading.fit(scene(), {"shapes": [{"name": "d", "type": "point", "at": [204, 197]}]})
    f = out["shapes"][0]
    assert f["fit"]["status"] == "fit" and f["fit"]["how"] == "centre of the mark"
    assert np.hypot(f["at"][0] - 200, f["at"][1] - 200) < 1.0


def test_a_point_with_no_ink_near_it_is_unfit_and_not_moved():
    out = reading.fit(scene(), {"shapes": [{"type": "point", "at": [330, 120]}]})
    s = out["shapes"][0]
    assert s["fit"]["status"] == "unfit" and s["at"] == [330, 120]


def test_ignored_ink_is_invisible_to_the_fit():
    rd = {"shapes": [{"type": "point", "at": [204, 197]}],
          "ignore": [{"box": [180, 180, 220, 220], "why": "test"}]}
    assert reading.fit(scene(), rd)["shapes"][0]["fit"]["status"] == "unfit"


def test_row_becomes_even_and_straight_with_a_second_look():
    rd = {"shapes": [{"name": "dots", "type": "row",
                      "points": [[203, 198], [238, 203], [282, 197], [318, 202], [361, 199]]}]}
    s = reading.fit(scene(), rd, max_move=8)["shapes"][0]
    assert s["fit"]["status"] == "fit"
    assert abs(s["fit"]["step"] - 40) < 0.5
    for k, (x, y) in enumerate(s["points"]):
        assert abs(x - (200 + 40 * k)) < 1 and abs(y - 200) < 1
    look = s["fit"]["second_look"]
    assert abs(look["before"][0] - 160) < 1 and abs(look["after"][0] - 400) < 1
    assert len(look["half_step"]) == 6


def test_polyline_vertices_snap_to_the_centreline():
    rd = {"shapes": [{"type": "polyline", "points": [[210, 45], [360, 35]]}]}
    s = reading.fit(scene(), rd)["shapes"][0]
    assert s["fit"]["status"] == "fit"
    assert all(abs(y - 40) <= 1.5 for _, y in s["points"])


def test_polyline_follows_the_traced_line_between_its_vertices():
    im = np.full((300, 400), 255, np.uint8)
    xs = np.arange(40, 361)
    ys = (150 + 50 * np.sin((xs - 40) / 320 * 2 * np.pi)).astype(np.int32)
    cv2.polylines(im, [np.stack([xs, ys], 1).astype(np.int32)], False, 0, 3)
    rd = {"shapes": [{"type": "polyline", "points": [[42, 151], [358, 149]]}]}
    s = reading.fit(im, rd)["shapes"][0]
    path = np.array(s["fit"]["path"])
    assert "path_gaps" not in s["fit"]
    assert path[:, 1].min() < 105 and path[:, 1].max() > 195   # it went over the wave


def test_box_sides_fit_to_a_drawn_rectangle():
    im = np.full((300, 400), 255, np.uint8)
    cv2.rectangle(im, (80, 60), (320, 240), 0, 3)
    rd = {"shapes": [{"type": "box", "box": [84, 55, 316, 245]}]}
    s = reading.fit(im, rd)["shapes"][0]
    assert s["type"] == "quad" and s["fit"]["status"] == "fit" and s["fit"]["was"] == "box"
    for (x, y), (tx, ty) in zip(s["corners"], [(80, 60), (320, 60), (320, 240), (80, 240)]):
        assert abs(x - tx) <= 1.5 and abs(y - ty) <= 1.5


def test_circle_refits_to_the_drawn_ring():
    im = np.full((300, 400), 255, np.uint8)
    cv2.circle(im, (200, 150), 90, 0, 3)
    s = reading.fit(im, {"shapes": [{"type": "circle", "center": [205, 146], "r": 86}]})["shapes"][0]
    assert s["fit"]["status"] == "fit"
    assert abs(s["center"][0] - 200) < 1 and abs(s["center"][1] - 150) < 1 and abs(s["r"] - 90) < 1


def test_quad_from_numbered_edges_of_a_photograph():
    im = np.full((300, 400, 3), 40, np.uint8)
    pts = np.array([[70, 50], [330, 65], [320, 250], [80, 240]], np.int32)
    cv2.fillPoly(im, [pts], (200, 200, 200))
    found = edges.find_edges(im, 0.3)
    assert len(found) >= 4
    # name the four by which side of the quad they lie along
    def nearest(a, b):
        mid = (np.array(a) + np.array(b)) / 2
        return min(found, key=lambda e: np.hypot((e["x0"] + e["x1"]) / 2 - mid[0],
                                                 (e["y0"] + e["y1"]) / 2 - mid[1]))["n"]
    ns = [nearest(pts[k], pts[(k + 1) % 4]) for k in range(4)]
    rd = {"edges": "e.json", "shapes": [{"type": "quad", "edges": ns}]}
    s = reading.fit(im, rd, edges=found)["shapes"][0]
    for (x, y), (tx, ty) in zip(s["corners"], pts.tolist()):
        assert abs(x - tx) <= 2 and abs(y - ty) <= 2


def test_draw_reading_back_runs_on_a_fitted_reading():
    rd = {"shapes": [{"type": "row", "points": [[203, 198], [238, 203], [282, 197]]},
                     {"type": "point", "at": [330, 120]}],
          "exclude": [{"at": [100, 100], "r": 10, "why": "test"}]}
    out = reading.fit(scene(), rd)
    pic, v = grid.grid_view(scene())
    before = pic.copy()
    draw.draw_reading(pic, v, out)
    assert (pic != before).any()


# ---------------------------------------------------------------------- CLI
def cli(*args, cwd=ROOT):
    return subprocess.run([sys.executable, "-m", "lineart_trace.cli", *args], cwd=cwd,
                          capture_output=True, text=True,
                          env=dict(os.environ, PYTHONPATH=ROOT))


def test_cli_pieces_name_and_a_stale_naming(tmp_path):
    src = str(tmp_path / "scene.png")
    cv2.imwrite(src, scene())
    pj = str(tmp_path / "p.json")
    r = cli("pieces", src, "-o", pj, "--view", str(tmp_path / "v.png"))
    assert r.returncode == 0 and "exploded painting differs" in r.stdout
    assert os.path.exists(str(tmp_path / "v.png"))
    tmpl = cli("name", pj, "--template")
    nm = json.loads(tmpl.stdout)
    nm["parts"] = [{"name": "all", "pieces": nm.pop("unnamed")}]
    nj = str(tmp_path / "n.json")
    json.dump(nm, open(nj, "w"))
    r = cli("name", pj, nj, "-o", str(tmp_path / "s.svg"))
    assert r.returncode == 0, r.stderr
    assert "differs from the carved trace in 0 of" in r.stdout
    nm["sha256"] = "f" * 64
    json.dump(nm, open(nj, "w"))
    r = cli("name", pj, nj, "-o", str(tmp_path / "s.svg"))
    assert r.returncode == 1 and "redo the naming" in r.stderr


def test_cli_grid_fit_and_tiles(tmp_path):
    src = str(tmp_path / "scene.png")
    cv2.imwrite(src, scene())
    rj = str(tmp_path / "r.json")
    json.dump({"shapes": [{"name": "dots", "type": "row",
                           "points": [[203, 198], [238, 203], [282, 197]]}]}, open(rj, "w"))
    r = cli("fit", src, rj, "-o", str(tmp_path / "f.json"), "--view", str(tmp_path / "f.png"))
    assert r.returncode == 0 and "1 fit" in r.stdout and "step 40" in r.stdout
    r = cli("grid", src, "-o", str(tmp_path / "g.png"), "--read", str(tmp_path / "f.json"),
            "--region", "150,150,350,250", "--ruler")
    assert r.returncode == 0 and "1 shapes read" in r.stdout
    r = cli("grid", src, "-o", str(tmp_path / "t.png"), "--read", rj, "--tiles")
    assert r.returncode == 0 and "3 positions" in r.stdout


def test_the_trace_still_runs_without_a_subcommand(tmp_path):
    src = str(tmp_path / "scene.png")
    cv2.imwrite(src, scene())
    r = cli(src, "-q")
    assert r.returncode == 0 and r.stdout.startswith("<g")
