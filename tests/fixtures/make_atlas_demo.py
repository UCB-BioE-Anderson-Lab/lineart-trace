"""Draw tests/fixtures/atlas-demo.png, a small atlas sheet, and its storyboard.

A sheet of four crop-marked cells in two rows: cell 00 the finished scene, then
a ball, a crate and a flag, each drawn larger in its own cell and roughly where
it sits in the scene. In the scene the ball sits in front of the crate (it
hides part of the crate's right side), so the depth order is measurable; the
objects arrive ball, crate, flag, so the ball comes first but must be
painted last: depth is measured, not taken from the order of arrival.

Run from the repository root:  python tests/fixtures/make_atlas_demo.py
"""
import json
import os

import cv2
import numpy as np

HERE = os.path.dirname(os.path.abspath(__file__))
PAPER = (241, 245, 246)            # BGR
INK = (40, 33, 23)
BLUE = (142, 80, 2)
ORANGE = (39, 109, 231)

# cells: (x0, y0, x1, y1) on the sheet
CELLS = [(40, 40, 440, 300), (480, 40, 880, 300), (40, 340, 440, 600), (480, 340, 880, 600)]
SCENE_SCALE = 0.9                  # the scene draws every object at 0.9 of its cell size


def crate(img, ox, oy, s):
    p = lambda x, y: (int(round(ox + x * s)), int(round(oy + y * s)))
    cv2.rectangle(img, p(60, 80), p(200, 200), (214, 226, 232), -1)
    cv2.rectangle(img, p(60, 80), p(200, 200), INK, max(2, int(round(4 * s))))
    cv2.line(img, p(60, 80), p(200, 200), INK, max(2, int(round(3 * s))))
    cv2.line(img, p(200, 80), p(60, 200), INK, max(2, int(round(3 * s))))


def ball(img, ox, oy, s):
    c = (int(round(ox + 230 * s)), int(round(oy + 170 * s)))
    cv2.circle(img, c, int(round(42 * s)), ORANGE, -1)
    cv2.circle(img, c, int(round(42 * s)), INK, max(2, int(round(4 * s))))


def flag(img, ox, oy, s):
    p = lambda x, y: (int(round(ox + x * s)), int(round(oy + y * s)))
    cv2.line(img, p(300, 40), p(300, 210), INK, max(2, int(round(4 * s))))
    pts = np.array([p(300, 40), p(370, 65), p(300, 90)], np.int32)
    cv2.fillPoly(img, [pts], BLUE)
    cv2.polylines(img, [pts], True, INK, max(2, int(round(3 * s))))


def marks(img, x0, y0, x1, y1, arm=16, t=3):
    for (cx, cy, dx, dy) in ((x0, y0, 1, 1), (x1, y0, -1, 1), (x0, y1, 1, -1), (x1, y1, -1, -1)):
        cv2.line(img, (cx, cy), (cx + dx * arm, cy), (20, 20, 20), t)
        cv2.line(img, (cx, cy), (cx, cy + dy * arm), (20, 20, 20), t)


def main():
    sheet = np.zeros((640, 920, 3), np.uint8)
    sheet[:] = PAPER
    for c in CELLS:
        marks(sheet, *c)
    x0, y0 = CELLS[0][:2]
    ox, oy = x0 + 18, y0 + 14      # the scene's own offset inside cell 00
    crate(sheet, ox, oy, SCENE_SCALE)
    flag(sheet, ox, oy, SCENE_SCALE)
    ball(sheet, ox, oy, SCENE_SCALE)
    for draw_one, (cx0, cy0, _, _) in zip((ball, crate, flag), CELLS[1:]):
        draw_one(sheet, cx0, cy0, 1.0)
    cv2.imwrite(os.path.join(HERE, "atlas-demo.png"), sheet)
    board = {"schema": "lineart.storyboard/1", "title": "atlas demo", "frame": [480, 300],
             "slides": [{"name": "yard", "sheet": "atlas-demo.png", "expect": 4,
                         "objects": [{"name": "ball"}, {"name": "crate"},
                                     {"name": "flag", "after": "medium"}],
                         "hold": "low"}]}
    with open(os.path.join(HERE, "atlas-demo.storyboard.json"), "w") as f:
        json.dump(board, f, indent=1)
        f.write("\n")


if __name__ == "__main__":
    main()
