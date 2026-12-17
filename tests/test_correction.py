"""Spec 3.17, correcting a trace by eye: the diff view, outline tracing,
merged inks, the trap, and corrections bound to their trace.

The fixture is drawn by tests/fixtures/make_correct_demo.py, with grain: a
head of hair in two near-identical blacks that abut, with a paper highlight
through it; a blue cap outlined in black; a grey disc filling a dark ring.
"""
import json
import os
import subprocess
import sys

import cv2
import numpy as np
import pytest

from lineart_trace import diff, pathfinder, pieces
from lineart_trace.color import separate_colors
from lineart_trace.raster import flatten_path
from lineart_trace.trace import trace_image

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "tests", "fixtures"))
from make_correct_demo import BLACK_A, BLUE, GREY, PAPER, draw  # noqa: E402


def _fixture():
    return draw(grain=8)


@pytest.fixture(scope="module")
def img():
    return _fixture()


@pytest.fixture(scope="module")
def doc(img):
    return pieces.document(trace_image(img, colors=0, mode="outline", flatten=False,
                                       min_fill_area=4), "fixture.png")


def _counts(img, d):
    return diff.diff(img, diff.painted(d, PAPER), PAPER)["counts"]


def _regions(d, color=None):
    return [p for p in d["pieces"] if p["kind"] == "region"
            and (color is None or p["color"] == color)]


def _near(color, bgr, tol=40):
    c = color.lstrip("#")
    rgb = np.array([int(c[i:i + 2], 16) for i in (0, 2, 4)])
    return np.abs(rgb - np.array(bgr[::-1])).max() <= tol


def _piece_at(d, x, y, kind="region"):
    """The smallest piece of `kind` whose first loop holds (x, y)."""
    best = None
    for p in d["pieces"]:
        if p["kind"] != kind:
            continue
        pts = flatten_path(p["curves"], 0.5).astype(np.float32)
        if len(pts) >= 3 and cv2.pointPolygonTest(pts, (float(x), float(y)), False) >= 0:
            area = cv2.contourArea(pts)
            if best is None or area < best[0]:
                best = (area, p)
    assert best, f"no {kind} at {x},{y}"
    return best[1]


# ------------------------------------------------------------------ inks
def test_near_identical_blacks_are_one_ink(img):
    layers = separate_colors(img, 0)
    dark = [l for l in layers if _near(l.hex, BLACK_A, 35)]
    assert len(dark) == 1, [l.hex for l in layers]


def test_unmerged_the_two_blacks_stay_apart(img):
    """The check above is not vacuous: with merging off the picker splits them."""
    layers = separate_colors(img, 0, merge=0, blend=0)
    dark = [l for l in layers if _near(l.hex, BLACK_A, 35)]
    assert len(dark) >= 2, [l.hex for l in layers]


# ------------------------------------------------------------------ outline
def test_the_hair_is_one_region_with_its_highlight_a_hole(doc):
    hair = _piece_at(doc, 100, 120)
    holes = [p for p in doc["pieces"] if p["kind"] == "hole" and p["parent"] == hair["n"]]
    assert len(holes) == 1
    pts = flatten_path(holes[0]["curves"], 0.5)
    assert abs(pts[:, 0].mean() - 62) < 4 and abs(pts[:, 1].mean() - 70) < 4


def test_the_outline_trace_has_no_seams_or_halos(img, doc):
    c = _counts(img, doc)
    assert c["missing"] <= 5 and c["extra"] <= 5, c


def test_the_cap_keeps_its_colour(doc):
    cap = _piece_at(doc, 195, 60)
    assert _near(cap["color"], BLUE), cap["color"]


def test_coloured_traces_carry_a_trap(img, doc):
    assert doc.get("trap", 0) > 0
    untrapped = dict(doc, trap=None)
    gap = diff.painted(untrapped, PAPER, trap=0)
    c = diff.diff(img, gap, PAPER)["counts"]
    assert c["missing"] >= _counts(img, doc)["missing"]


# ------------------------------------------------------------------ diff
def test_the_diff_finds_what_was_dropped_and_what_was_added(img, doc):
    hair = _piece_at(doc, 100, 120)
    dropped = pathfinder.apply_edit(doc, {"op": "delete", "pieces": [hair["n"]]})
    c = _counts(img, dropped)
    assert c["missing"] > 3000, c
    moved = json.loads(json.dumps(doc))
    for p in moved["pieces"]:
        p["curves"] = [[[x + 4, y] for x, y in c] for c in p["curves"]]
    c = _counts(img, moved)
    assert c["missing"] > 200 and c["extra"] > 200, c


def test_the_diff_finds_a_wrong_colour(img, doc):
    cap = _piece_at(doc, 195, 60)
    red = pathfinder.apply_edit(doc, {"op": "recolor", "pieces": [cap["n"]],
                                      "color": "#e01010"})
    assert _counts(img, red)["wrong"] > 1000


def test_piece_scores_name_the_piece_at_fault(img, doc):
    cap = _piece_at(doc, 195, 60)
    red = pathfinder.apply_edit(doc, {"op": "recolor", "pieces": [cap["n"]],
                                      "color": "#e01010"})
    d = diff.diff(img, diff.painted(red, PAPER), PAPER)
    worst = diff.piece_scores(red, d)[0]
    assert worst["color"] == "#e01010"


# ------------------------------------------------------------------ corrections
def test_a_correction_against_another_trace_is_refused(img, doc):
    corr = pathfinder.template(doc)
    corr["trace"]["sha256"] = "0" * 64
    with pytest.raises(ValueError, match="redo the correction"):
        pathfinder.apply(doc, corr)


def test_a_correction_must_name_known_operations(doc):
    corr = pathfinder.template(doc)
    corr["edits"] = [{"op": "smudge", "pieces": [1]}]
    with pytest.raises(ValueError, match="smudge"):
        pathfinder.apply(doc, corr)


def _grey_dropped(doc):
    """The trace with the grey disc gone, as the tracer leaves a minor ink that
    lands in the paper: the ring's hole shows paper where the source is grey."""
    grey = _piece_at(doc, 195, 145)
    assert _near(grey["color"], GREY, 15)
    return pathfinder.apply_edit(doc, {"op": "delete", "pieces": [grey["n"]]})


def test_recolor_from_source_fills_a_hole(img, doc):
    gone = _grey_dropped(doc)
    hole = _piece_at(gone, 195, 145, kind="hole")
    before = _counts(img, gone)["missing"]
    corr = pathfinder.template(gone)
    corr["edits"] = [{"op": "recolor", "pieces": [hole["n"]], "color": "source"}]
    out, reps = pathfinder.apply(gone, corr, source=img,
                                 judge=lambda d: _counts(img, d))
    assert before > 1000
    assert reps[0]["change"]["missing"] < -1000, reps
    grey = _piece_at(out, 195, 145)
    assert _near(grey["color"], GREY, 15), grey["color"]


def test_subtract_cuts_a_hole(img, doc):
    hair = _piece_at(doc, 100, 120)
    cap = _piece_at(doc, 195, 60)
    blob = pathfinder.apply_edit(doc, {"op": "convert", "pieces": [cap["n"]]})
    # cut the cap's own outline ring out of the hair region: no overlap, no change
    out = pathfinder.apply_edit(doc, {"op": "subtract", "from": hair["n"], "cut": [cap["n"]]})
    assert abs(len(out["pieces"]) - len(doc["pieces"])) <= 1
    assert blob["count"] >= 1
    # cut a disc through the hair: the hair gains a hole
    disc = json.loads(json.dumps(doc))
    disc["pieces"].append({"n": max(p["n"] for p in doc["pieces"]) + 1, "kind": "region",
                           "role": "fill", "color": "#ffffff",
                           "curves": _circle(100, 120, 8)})
    disc["count"] = len(disc["pieces"])
    disc["sha256"] = pieces.content_hash(disc)
    cut = pathfinder.apply_edit(disc, {"op": "subtract", "from": hair["n"],
                                       "cut": [disc["pieces"][-1]["n"]], "keep_cut": False})
    hair2 = _piece_at(cut, 100, 108)
    holes = [p for p in cut["pieces"] if p["kind"] == "hole" and p["parent"] == hair2["n"]]
    assert len(holes) == 2


def _circle(cx, cy, r):
    k = 0.5523 * r
    return [[(cx + r, cy), (cx + r, cy + k), (cx + k, cy + r), (cx, cy + r)],
            [(cx, cy + r), (cx - k, cy + r), (cx - r, cy + k), (cx - r, cy)],
            [(cx - r, cy), (cx - r, cy - k), (cx - k, cy - r), (cx, cy - r)],
            [(cx, cy - r), (cx + k, cy - r), (cx + r, cy - k), (cx + r, cy)]]


def test_unite_makes_one_region(doc):
    hair = _piece_at(doc, 100, 120)
    cap = _piece_at(doc, 195, 60)
    # recolour the cap black and unite it with its black frame: one region
    black = pathfinder.apply_edit(doc, {"op": "recolor", "pieces": [cap["n"]],
                                        "color": hair["color"]})
    cap = _piece_at(black, 195, 60)
    frame = [p for p in _regions(black) if p["n"] != cap["n"]
             and cv2.pointPolygonTest(flatten_path(p["curves"], 0.5).astype(np.float32),
                                      (195.0, 60.0), False) >= 0]
    assert len(frame) == 1
    out = pathfinder.apply_edit(black, {"op": "unite", "pieces": [frame[0]["n"], cap["n"]]})
    assert len(_regions(out)) == len(_regions(doc)) - 1
    one = _piece_at(out, 195, 60)
    assert not [p for p in out["pieces"] if p["kind"] == "hole" and p["parent"] == one["n"]]


def test_absorb_joins_a_speck_to_its_neighbour(img, doc):
    speck = json.loads(json.dumps(doc))
    speck["pieces"].append({"n": max(p["n"] for p in doc["pieces"]) + 1, "kind": "region",
                            "role": "fill", "color": "#ff00ff",
                            "curves": _circle(119, 90, 3)})
    speck["count"] = len(speck["pieces"])
    speck["sha256"] = pieces.content_hash(speck)
    out = pathfinder.apply_edit(speck, {"op": "absorb", "pieces": [speck["pieces"][-1]["n"]]})
    assert not [p for p in out["pieces"] if p["color"] == "#ff00ff"]
    assert _counts(img, out)["wrong"] <= _counts(img, doc)["wrong"] + 5


def test_merge_inks_recolours_and_joins(doc):
    a = _piece_at(doc, 100, 120)
    other = "#123456"
    two = pathfinder.apply_edit(doc, {"op": "recolor", "pieces": [a["n"]], "color": other})
    back = pathfinder.apply_edit(two, {"op": "merge_inks", "colors": [a["color"], other]})
    assert not [p for p in back["pieces"] if p["color"] == other]
    assert len(_regions(back, a["color"])) == len(_regions(doc, a["color"]))


def test_trap_sets_the_trace_trap(doc):
    out = pathfinder.apply_edit(doc, {"op": "trap", "width": 1.5})
    assert out["trap"] == 1.5


def test_retrace_replaces_only_the_zone(img, doc):
    calls = []

    def retrace(settings):
        calls.append(settings)
        return trace_image(img, colors=0, mode="outline", flatten=False, min_fill_area=4,
                           **settings)
    out = pathfinder.apply_edit(doc, {"op": "retrace", "zone": [150, 30, 240, 90],
                                      "settings": {"under": 1}}, retrace=retrace)
    assert calls == [{"under": 1}]
    c0, c1 = _counts(img, doc), _counts(img, out)
    assert c1["missing"] <= c0["missing"] + 5 and c1["extra"] <= c0["extra"] + 5, (c0, c1)
    # outside the zone nothing moved: the hair is the same piece, curve for curve
    hair0, hair1 = _piece_at(doc, 100, 120), _piece_at(out, 100, 120)
    assert hair0["curves"] == hair1["curves"]
    # inside it, a piece wholly in the zone is the new trace's own, not a refit
    fresh = pieces.document(retrace({"under": 1}))
    assert _piece_at(out, 195, 60)["curves"] == _piece_at(fresh, 195, 60)["curves"]
    assert _near(_piece_at(out, 195, 60)["color"], BLUE)


def test_each_edit_reports_its_effect(img, doc):
    doc = _grey_dropped(doc)
    hole = _piece_at(doc, 195, 145, kind="hole")
    corr = pathfinder.template(doc)
    corr["edits"] = [{"op": "recolor", "pieces": [hole["n"]], "color": "source"},
                     {"op": "trap", "width": 0.5}]
    _, reps = pathfinder.apply(doc, corr, source=img, judge=lambda d: _counts(img, d))
    assert [r["op"] for r in reps] == ["recolor", "trap"]
    assert reps[0]["change"]["missing"] < 0
    assert all(set(r["change"]) >= {"missing", "extra", "wrong", "near"} for r in reps)


# ------------------------------------------------------------------ commands
def test_the_commands_run_end_to_end(img, doc, tmp_path):
    src = tmp_path / "fixture.png"
    cv2.imwrite(str(src), img)
    pf = tmp_path / "fixture.pieces.json"
    doc = _grey_dropped(doc)
    pieces.save(doc, str(pf))
    env = dict(os.environ, PYTHONPATH=ROOT)
    run = lambda *a: subprocess.run([sys.executable, "-m", "lineart_trace.cli", *a],
                                    capture_output=True, text=True, env=env, cwd=ROOT)
    r = run("diff", str(src), str(pf), "-o", str(tmp_path / "d.png"))
    assert r.returncode == 0, r.stderr
    assert "missing" in r.stdout and (tmp_path / "d.png").exists()
    r = run("paths", str(src), str(pf), "-o", str(tmp_path / "p.png"))
    assert r.returncode == 0 and (tmp_path / "p.png").exists(), r.stderr
    r = run("correct", str(src), str(pf), "--template")
    corr = json.loads(r.stdout)
    hole = _piece_at(doc, 195, 145, kind="hole")
    corr["edits"] = [{"op": "recolor", "pieces": [hole["n"]], "color": "source"}]
    cf = tmp_path / "c.json"
    cf.write_text(json.dumps(corr))
    r = run("correct", str(src), str(pf), str(cf), "-o", str(tmp_path / "out.json"))
    assert r.returncode == 0, r.stderr
    assert "0 recolor: missing -" in r.stdout
    corr["trace"]["sha256"] = "f" * 64
    cf.write_text(json.dumps(corr))
    r = run("correct", str(src), str(pf), str(cf), "-o", str(tmp_path / "out.json"))
    assert r.returncode != 0 and "redo the correction" in (r.stderr + r.stdout)
