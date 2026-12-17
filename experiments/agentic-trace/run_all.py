import sys, time, json, re; sys.path.insert(0, ".")
import numpy as np
from run_opt import d, paths, smooth_of
from optim import Judge, optimise
from join import profile, fit_cornered
from agent import build_object, svg_of, d_of
from build_sci import poly

els, _ = build_object(d, poly, error=0.35)
fills = [e for e in els if e[0] == "fill"]
lines_fit, lines_opt, rows = [], [], []
t0 = time.time()
for i, p in enumerate(paths):
    if len(p) < 4:
        continue
    col = np.median(d.src[np.clip(p[:, 1].astype(int), 0, d.h - 1), np.clip(p[:, 0].astype(int), 0, d.w - 1)], axis=0)
    hexc = "#%02x%02x%02x" % tuple(int(v) for v in col[::-1])
    w = float(np.median(profile(d, p)))
    curves, _ = fit_cornered(p)
    if not curves:
        continue
    J = Judge(d, p, w)
    s0 = float(J.score(curves, w))
    oc, ow, s1, _ = optimise(J, curves, w, smooth_of(curves))
    s1 = float(J.score(oc, ow))
    keep = oc if s1 <= s0 else curves
    kw = ow if s1 <= s0 else w
    lines_fit.append(("stroke", d_of(curves), hexc, w))
    lines_opt.append(("stroke", d_of(keep), hexc, kw))
    rows.append((i, len(p), len(curves) + 1, round(s0, 3), round(min(s0, s1), 3)))
for name, ls in (("whole-fit", lines_fit), ("whole-opt", lines_opt)):
    s = svg_of(fills + ls, d.w, d.h)
    open(f"out/{name}.svg", "w").write(s)
a = np.array([r[3] for r in rows]); b = np.array([r[4] for r in rows]); L = np.array([r[1] for r in rows], float)
print("lines", len(rows), "secs", round(time.time() - t0, 1))
print("edge distance, length weighted: fitter %.3f  optimised %.3f" % ((a * L).sum() / L.sum(), (b * L).sum() / L.sum()))
print("worst after optimising:", sorted(rows, key=lambda r: -r[4])[:8])
json.dump(rows, open("whole-rows.json", "w"))
