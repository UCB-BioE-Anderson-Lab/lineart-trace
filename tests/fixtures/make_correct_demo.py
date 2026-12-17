"""Draw tests/fixtures/correct-demo.png and the pieces and correction beside it.

The picture is drawn antialiased, the way a generated picture is: a head of
hair in two near identical blacks that abut, with a paper highlight through
it; a blue cap outlined in black; a grey disc filling a dark ring. With
`grain`, the noise of a generated picture is added, which is what splits one
black into two inks (tests/test_correction.py draws it that way).

The pieces file is the picture's outline trace with the grey disc deleted, as
the tracer leaves a minor ink it took for paper: the ring's hole shows paper
where the picture is grey. The correction fills that hole from the picture.
These three are the examples of the diff, paths and correct records.

Run from the repository root:  python tests/fixtures/make_correct_demo.py
"""
import json
import os
import sys

import cv2
import numpy as np

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.dirname(os.path.dirname(HERE)))

PAPER = (241, 245, 246)
BLACK_A = (28, 30, 32)
BLACK_B = (48, 50, 52)          # 8 Lab units from BLACK_A: one ink to the eye
BLUE = (120, 75, 6)
GREY = (150, 150, 150)


def draw(grain: float = 0.0):
    s = 4
    big = np.full((200 * s, 260 * s, 3), PAPER, np.uint8)

    def P(*xy):
        return tuple(int(v * s) for v in xy)
    # hair: two blacks that meet along a wavy seam, with a highlight through both
    cv2.ellipse(big, P(70, 90), P(50, 60), 0, 0, 360, BLACK_A, -1, cv2.LINE_AA)
    pts = np.array([P(70 + 30 * np.sin(y / 9.0), y) for y in range(20, 160)] +
                   [P(130, 160), P(130, 20)], np.int32)
    m = np.zeros(big.shape[:2], np.uint8)
    cv2.fillPoly(m, [pts], 1)
    e = np.zeros_like(m)
    cv2.ellipse(e, P(70, 90), P(50, 60), 0, 0, 360, 1, -1)
    big[(m & e) > 0] = BLACK_B
    cv2.ellipse(big, P(62, 70), P(28, 7), -20, 0, 360, PAPER, -1, cv2.LINE_AA)
    # a blue cap outlined in black
    cv2.rectangle(big, P(160, 40), P(230, 80), BLUE, -1)
    cv2.rectangle(big, P(160, 40), P(230, 80), BLACK_A, int(3 * s), cv2.LINE_AA)
    # a grey disc filling a dark ring
    cv2.circle(big, P(195, 145), int(30 * s), BLACK_A, int(4 * s), cv2.LINE_AA)
    cv2.circle(big, P(195, 145), int(29 * s), GREY, -1, cv2.LINE_AA)
    img = cv2.resize(big, (260, 200), interpolation=cv2.INTER_AREA).astype(float)
    if grain:
        # the grain of a generated picture, which is what splits one black into two
        img += np.random.default_rng(1).normal(0, grain, img.shape)
    return np.clip(img, 0, 255).astype(np.uint8)



def main():
    from lineart_trace import pathfinder, pieces
    from lineart_trace.trace import trace_image
    img = draw()
    png = os.path.join(HERE, "correct-demo.png")
    cv2.imwrite(png, img)
    doc = pieces.document(trace_image(img, colors=0, mode="outline", flatten=False,
                                      min_fill_area=4), "correct-demo.png",
                          {"colors": 0, "mode": "outline", "flatten": False,
                           "min_fill_area": 4})
    grey = [p for p in doc["pieces"] if p["kind"] == "region"
            and abs(int(p["color"][1:3], 16) - GREY[2]) < 15
            and abs(int(p["color"][5:7], 16) - GREY[0]) < 15]
    assert len(grey) == 1, [p["color"] for p in doc["pieces"]]
    doc = pathfinder.apply_edit(doc, {"op": "delete", "pieces": [grey[0]["n"]]})
    doc["options"] = {"colors": 0, "mode": "outline", "flatten": False, "min_fill_area": 4}
    doc["source"] = "correct-demo.png"
    pieces.save(doc, os.path.join(HERE, "correct-demo.pieces.json"))
    hole = [p for p in doc["pieces"] if p["kind"] == "hole"
            and _holds(p["curves"], 195, 145)]
    assert len(hole) == 1
    corr = pathfinder.template(doc)
    corr["edits"] = [{"op": "recolor", "pieces": [hole[0]["n"]], "color": "source"}]
    with open(os.path.join(HERE, "correct-demo.correction.json"), "w") as f:
        json.dump(corr, f, indent=1)
        f.write("\n")
    print(f"correct-demo: {doc['count']} pieces, sha256 {doc['sha256'][:12]}, "
          f"hole {hole[0]['n']}")


def _holds(curves, x, y):
    from lineart_trace.raster import flatten_path
    pts = flatten_path(curves, 0.5).astype(np.float32)
    return cv2.pointPolygonTest(pts, (float(x), float(y)), False) >= 0


if __name__ == "__main__":
    main()
