import sys, json; sys.path.insert(0, ".")
import numpy as np
from run_opt import d, paths, draw
from optim import Judge, optimise
from join import profile
from run_hand import cases

def split(c, t=0.5):
    p0, p1, p2, p3 = (np.array(x) for x in c)
    a, b, cc = p0 + t * (p1 - p0), p1 + t * (p2 - p1), p2 + t * (p3 - p2)
    ab, bc = a + t * (b - a), b + t * (cc - b)
    m = ab + t * (bc - ab)
    return [(tuple(p0), tuple(a), tuple(ab), tuple(m)), (tuple(m), tuple(bc), tuple(cc), tuple(p3))]

out = {}
for name, (idx, curves, smooth) in cases.items():
    p = paths[idx]
    w = float(np.median(profile(d, p)))
    J = Judge(d, p, w)
    cur, w2, s, _ = optimise(J, curves, w, smooth)
    trail = [(len(cur) + 1, round(float(s), 3))]
    sm = list(smooth)
    for _ in range(3):
        best = None
        for i in range(len(cur)):
            trial = cur[:i] + split(cur[i]) + cur[i + 1:]
            tsm = [k if k <= i else k + 1 for k in sm] + [i + 1]
            oc, ow, ts, _ = optimise(J, trial, w2, tsm, steps=(0.5, 0.25, 0.12))
            if best is None or ts < best[2]:
                best = (oc, ow, ts, tsm)
        if best[2] > s - 0.03:
            break
        cur, w2, s, sm = best
        trail.append((len(cur) + 1, round(float(s), 3)))
    out[name] = trail
    lo = np.floor(p.min(0) - 4).astype(int); hi = np.ceil(p.max(0) + 4).astype(int)
    draw([(cur, w2, (200, 90, 0))], (*lo, *hi), f"grow-{name}.png")
print(json.dumps(out))
