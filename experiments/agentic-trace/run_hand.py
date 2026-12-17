import sys, json; sys.path.insert(0, ".")
import numpy as np
from run_opt import d, paths, draw
from optim import Judge, optimise
from join import profile, fit_cornered

def straight(pts):
    pts = [np.array(p, float) for p in pts]
    return [(tuple(a), tuple(a + (b - a) / 3), tuple(a + 2 * (b - a) / 3), tuple(b)) for a, b in zip(pts[:-1], pts[1:])]

def catmull(pts):
    P = [np.array(p, float) for p in pts]
    P = [2 * P[0] - P[1]] + P + [2 * P[-1] - P[-2]]
    out = []
    for i in range(1, len(P) - 2):
        a, b = P[i], P[i + 1]
        out.append((tuple(a), tuple(a + (P[i + 1] - P[i - 1]) / 6), tuple(b - (P[i + 2] - P[i]) / 6), tuple(b)))
    return out

cases = {
    "lapel": (17, straight([(124, 165), (125, 197), (139.5, 202), (130.5, 214), (153, 258)]), []),
    "jaw": (8, catmull([(156.5, 132), (167, 148), (190, 158.5)]), [1]),
}
res = {}
for name, (idx, curves, smooth) in cases.items():
    p = paths[idx]
    w = float(np.median(profile(d, p)))
    J = Judge(d, p, w)
    s0 = J.score(curves, w)
    oc, ow, s1, ev = optimise(J, curves, w, smooth)
    fc, _ = fit_cornered(p)
    fo = json.load(open(f"opt-{name}.json"))
    res[name] = {"by eye: anchors": len(curves) + 1, "start": round(float(s0), 3), "after": round(float(s1), 3),
                 "fitter: anchors": len(fc) + 1, "fitter optimised": round(float(J.score([tuple(map(tuple, c)) for c in fo["curves"]], fo["width"])), 3),
                 "width": round(float(ow), 2)}
    lo = np.floor(p.min(0) - 4).astype(int); hi = np.ceil(p.max(0) + 4).astype(int)
    draw([(curves, w, (0, 0, 220)), (oc, ow, (200, 90, 0))], (*lo, *hi), f"hand-opt-{name}.png")
print(json.dumps(res, indent=1))
