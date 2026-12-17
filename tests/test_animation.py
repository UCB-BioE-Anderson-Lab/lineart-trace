"""Staged comics from atlas sheets (spec 3.12.1): cutting, placing, depth, timing, the SVG.

The fixture tests/fixtures/atlas-demo.png is drawn by make_atlas_demo.py, so
every position here is known: cell 00's scene draws each object at 0.9 of its
cell size, offset (18, 14) inside the cell, and the cell is cut 2 px outside
the drawn corner (the marks' outer edge).
"""
import json
import os
import re

import cv2
import numpy as np
import pytest

from lineart_trace import animate, atlas, compose, timeline

FIX = os.path.join(os.path.dirname(os.path.abspath(__file__)), "fixtures")
SHEET = os.path.join(FIX, "atlas-demo.png")
BOARD = os.path.join(FIX, "atlas-demo.storyboard.json")


def _scene_xy(x, y):
    """A drawing coordinate of the fixture's objects, in cell 00's own pixels."""
    return 40 + 18 + x * 0.9 - 38, 40 + 14 + y * 0.9 - 38


@pytest.fixture(scope="module")
def slide():
    board = animate.load_board(BOARD)
    return animate.build_slide(board["slides"][0], board["_dir"])


# ------------------------------------------------------------------ atlas

def test_the_sheet_cuts_into_its_four_cells_in_reading_order():
    cells = atlas.find_cells(cv2.imread(SHEET))
    assert [c.box for c in cells] == [(38, 38, 442, 302), (478, 38, 882, 302),
                                      (38, 338, 442, 602), (478, 338, 882, 602)]


def test_a_sheet_without_marks_is_refused_not_guessed():
    blank = np.full((300, 400, 3), 245, np.uint8)
    cv2.circle(blank, (200, 150), 60, (30, 30, 30), 4)
    with pytest.raises(ValueError, match="no crop-marked cells"):
        atlas.find_cells(blank)


def test_cut_blanks_the_marks_to_paper():
    img = cv2.imread(SHEET)
    cells = atlas.find_cells(img)
    pic = atlas.cut(img, cells)[1]
    corner = pic[:12, :12].astype(int)
    assert np.abs(corner - np.array(atlas.paper_of(img))).max() < 40


def test_a_storyboard_expecting_other_than_found_fails():
    board = animate.load_board(BOARD)
    spec = dict(board["slides"][0], expect=5)
    with pytest.raises(ValueError, match="expects 5"):
        animate.build_slide(spec, board["_dir"], trace=False)


# ------------------------------------------------------------------ placing

@pytest.mark.parametrize("name,box", [
    ("crate", (60, 80, 200, 200)),       # the crate's square, in drawing units
    ("flag", (300, 40, 370, 210)),
    ("ball", (188, 128, 272, 212)),
])
def test_each_object_lands_where_the_scene_drew_it(slide, name, box):
    o = next(o for o in slide.objects if o.name == name)
    assert abs(o.scale - 0.9) <= 0.02, f"{name} at scale {o.scale}"
    ys, xs = np.nonzero(o.ink)
    got = (o.x + xs.min() * o.scale, o.y + ys.min() * o.scale,
           o.x + xs.max() * o.scale, o.y + ys.max() * o.scale)
    want = _scene_xy(box[0], box[1]) + _scene_xy(box[2], box[3])
    assert max(abs(g - w) for g, w in zip(got, want)) <= 4, f"{name}: {got} vs {want}"


def test_depth_is_measured_not_taken_from_arrival(slide):
    """The ball arrives first and must still be painted over the crate."""
    names = [slide.objects[i].name for i in slide.order]
    assert names.index("ball") > names.index("crate"), names
    ev = next(e for e in slide.evidence if {e["a"], e["b"]} == {"ball", "crate"})
    assert ev["front"] == "ball"


def test_the_placed_objects_reproduce_the_scene(slide):
    assert slide.check["coverage"] >= 0.97
    assert slide.check["spill"] <= 0.05
    assert slide.check["unaccounted"] <= 0.03


def test_every_object_traces_to_its_ink(slide):
    for t in slide.trace_scores:
        assert t["bad"] <= 10, t


def test_a_solid_shape_traces_solid():
    """Lighting flattening hollows a large solid shape; object tracing turns it off."""
    patch = np.full((120, 200, 3), 245, np.uint8)
    cv2.rectangle(patch, (20, 20), (180, 100), (35, 30, 25), -1)
    ink = compose.ink_of(patch, (245, 245, 245))
    o = compose.Placed(1, "slab", patch, ink, compose.silhouette(ink))
    res = compose.trace_object(o, (245, 245, 245))
    from lineart_trace import pieces
    from lineart_trace.metrics import compare
    back = pieces.render_carved(pieces.document(res))
    assert compare(ink, compose.ink_of(back, (255, 255, 255)))["coverage"] >= 0.98


def test_a_silhouette_closes_where_the_cell_cut_the_object():
    """A ring running off the patch's right edge still backs its whole inside."""
    ink = np.zeros((100, 100), np.uint8)
    cv2.circle(ink, (80, 50), 40, 1, 3)
    sil = compose.silhouette(ink)
    assert sil[50, 70] == 1 and sil[50, 98] == 1


# ------------------------------------------------------------------ timing

def test_the_tempo_words_have_their_defaults():
    assert timeline.TEMPO == {"high": 250, "medium": 750, "low": 5000}


@pytest.mark.parametrize("value,want", [("high", 250), ("Medium", 750), ("low", 5000),
                                        (400, 400), ("400ms", 400), ("400", 400), (None, 250)])
def test_a_timing_is_a_word_or_milliseconds(value, want):
    assert timeline.ms(value, timeline.TEMPO, "high") == want


@pytest.mark.parametrize("bad", ["fast", "-5", -5, True, "1s"])
def test_anything_else_is_refused(bad):
    with pytest.raises(ValueError):
        timeline.ms(bad, timeline.TEMPO, "high")


def test_a_slide_builds_at_high_holds_low_and_accents_with_medium():
    board = {"slides": [{"name": "a", "objects": [{"name": "x"}, {"name": "y"},
                                                  {"name": "z", "after": "medium"}]},
                        {"name": "b", "objects": [{"name": "w"}, {"name": "v", "with": True}],
                         "hold": 1000}]}
    tl = timeline.build(board)
    a, b = tl["slides"]
    assert [o["at"] for o in a["objects"]] == [250, 500, 1250]
    assert a["built"] == 1250 + 180 and a["end"] == 1430 + 5000 + 500
    assert [o["at"] for o in b["objects"]] == [a["end"] + 250] * 2
    assert tl["cycle"] == b["end"] == b["built"] + 1000 + 500


def test_a_storyboard_may_redefine_the_words():
    tl = timeline.build({"tempo": {"high": 100}, "slides": [
        {"name": "a", "objects": [{"name": "x"}, {"name": "y"}]}]})
    assert [o["at"] for o in tl["slides"][0]["objects"]] == [100, 200]


# ------------------------------------------------------------------ the SVG

def test_the_svg_names_every_object_and_times_it_on_one_clock(slide):
    board = animate.load_board(BOARD)
    svg = animate.to_svg(board, [slide])
    assert sorted(re.findall(r'data-part="([^"]+)"', svg)) == ["yard.ball", "yard.crate",
                                                                 "yard.flag"]
    cycle = timeline.build(board)["cycle"]
    assert f"animation-duration:{cycle}ms" in svg
    assert len(re.findall(r"@keyframes k0_\d", svg)) == 3
    assert "prefers-reduced-motion" in svg
    # painted back to front: the ball's group comes after the crate's
    assert svg.index('data-part="yard.crate"') < svg.index('data-part="yard.ball"')


def test_keyframes_hide_fade_in_hold_and_clear():
    k = timeline.keyframes("k", 1000, 9000, 10000, 200, 500)
    assert k == ("@keyframes k{0.0000%{opacity:0} 10.0000%{opacity:0} 12.0000%{opacity:1} "
                 "85.0000%{opacity:1} 90.0000%{opacity:0} 100.0000%{opacity:0}}")


def test_an_object_may_take_an_svg_of_its_cell_in_place_of_its_trace(tmp_path):
    board = animate.load_board(BOARD)
    spec = json.loads(json.dumps(board["slides"][0]))
    plain = animate.build_slide(spec, board["_dir"], trace=False)
    o = plain.objects[0]
    cx0, cy0 = o.extra["in_cell"]
    svg = tmp_path / "own.svg"
    svg.write_text('<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 300 300">'
                   '<rect width="300" height="300" fill="#fafafa"/>'
                   '<path d="M10 10 L20 20" stroke="#000" data-mark="own"/></svg>')
    spec["objects"][0]["svg"] = str(svg)
    sl = animate.build_slide(spec, board["_dir"])
    out = animate.still_svg(sl)
    assert 'data-mark="own"' in out
    assert f'translate({-cx0:.1f} {-cy0:.1f})' in out
    assert 'fill="#fafafa"' not in out              # the cell's paper would hide what is behind
    assert sl.trace_scores[0]["corrected"] == "own svg"
    assert "clip-path=\"url(#clip-" in out           # it paints only inside the object's outline
