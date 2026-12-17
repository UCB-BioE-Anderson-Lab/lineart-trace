"""Fit a stroked Bezier path to one line of the bitmap by moving its anchors
and handles to shrink an edge distance.

score(path): edges of the rendered stroke against edges of this line in the
source. Both ways: every rendered edge pixel's distance to the nearest source
edge, and every source edge pixel of this line (those near the starting path)
to the nearest rendered edge. Mean of each, in scene px, summed; corners that
are rounded off, bulges and wrong widths all cost.

optimise(path): pattern search over every control point and the width:
try each coordinate plus and minus a step, keep what lowers the score, halve
the step when nothing does. Smooth anchors are kept smooth by a penalty on
the kink between their in and out handles.
"""
import sys

import cv2
import numpy as np

sys.path.insert(0, ".")
sys.path.insert(0, __import__("os").path.join(__import__("os").path.dirname(__import__("os").path.abspath(__file__)), "..", ".."))
from lineart_trace.raster import flatten_path  # noqa: E402

S = 4


class Judge:
    def __init__(self, d, start_pts, width, pad=6):
        lo = np.floor(start_pts.min(0) - pad).astype(int)
        hi = np.ceil(start_pts.max(0) + pad).astype(int)
        lo = np.maximum(lo, 0)
        hi = np.minimum(hi, [d.w, d.h])
        self.o = lo
        self.shape = ((hi[1] - lo[1]) * S, (hi[0] - lo[0]) * S)
        y0, x0 = lo[1] * S, lo[0] * S
        half = d.half[y0:y0 + self.shape[0], x0:x0 + self.shape[1]]
        edge = half - cv2.erode(half, np.ones((3, 3), np.uint8))
        # this line's own edges: within width/2 + 2 px of where it starts
        near = np.zeros_like(half)
        q = ((start_pts - lo) * S).astype(np.int32)
        cv2.polylines(near, [q], False, 1, int((width + 4) * S))
        self.src_edge = (edge & near).astype(bool)
        self.dt_src = cv2.distanceTransform((~(edge.astype(bool))).astype(np.uint8), cv2.DIST_L2, 5) / S
        self.ys, self.xs = np.nonzero(self.src_edge)

    def render(self, curves, width):
        m = np.zeros(self.shape, np.uint8)
        pts = ((flatten_path(curves, 0.1) - self.o) * S)
        cv2.polylines(m, [np.round(pts).astype(np.int32)], False, 1, max(1, int(round(width * S))),
                      cv2.LINE_8)
        return m

    def score(self, curves, width):
        m = self.render(curves, width)
        e = (m - cv2.erode(m, np.ones((3, 3), np.uint8))).astype(bool)
        if not e.any():
            return 1e9
        a = self.dt_src[e].mean()
        dt_r = cv2.distanceTransform((~e).astype(np.uint8), cv2.DIST_L2, 5) / S
        b = dt_r[self.ys, self.xs].mean()
        return a + b


def to_vec(curves):
    v = [curves[0][0]]
    for c in curves:
        v += [c[1], c[2], c[3]]
    return np.array(v, float).ravel()


def to_curves(v):
    p = v.reshape(-1, 2)
    return [(tuple(p[i]), tuple(p[i + 1]), tuple(p[i + 2]), tuple(p[i + 3]))
            for i in range(0, len(p) - 1, 3)]


def kink(v, smooth):
    p = v.reshape(-1, 2)
    pen = 0.0
    for k in smooth:                       # anchor index k joins curve k-1 and k
        a = 3 * k
        u, w = p[a] - p[a - 1], p[a + 1] - p[a]
        nu, nw = np.hypot(*u), np.hypot(*w)
        if nu > 1e-6 and nw > 1e-6:
            pen += 1 - (u @ w) / (nu * nw)
    return pen


def optimise(judge, curves, width, smooth=(), steps=(1.0, 0.5, 0.25, 0.12), lam=0.6,
             fix_width=False, rounds=8, fixed=()):
    v = to_vec(curves)
    w = width
    f = lambda v, w: judge.score(to_curves(v), w) + lam * kink(v, smooth)
    best = f(v, w)
    evals = 1
    for st in steps:
        for _ in range(rounds):
            improved = False
            for i in range(len(v)):
                if i in fixed:
                    continue
                for sgn in (1, -1):
                    t = v.copy()
                    t[i] += sgn * st
                    s = f(t, w)
                    evals += 1
                    if s < best - 1e-5:
                        v, best, improved = t, s, True
                        break
            if not fix_width:
                for sgn in (1, -1):
                    s = f(v, w + sgn * st * 0.5)
                    evals += 1
                    if s < best - 1e-5 and w + sgn * st * 0.5 > 0.5:
                        w, best, improved = w + sgn * st * 0.5, s, True
                        break
            if not improved:
                break
    return to_curves(v), w, best, evals
