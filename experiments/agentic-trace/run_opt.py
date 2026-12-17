import sys, time, json; sys.path.insert(0, ".")
import cv2, numpy as np
from join import Drawing, join_chains, fit_cornered, profile
from agent import inside
from build_sci import poly
from optim import Judge, optimise, to_vec, kink
from lineart_trace.raster import flatten_path

d = Drawing("scene.png")
mine = [c for c in d.chains if inside(poly, c["pts"]).mean() >= 0.7]
paths, _ = join_chains(mine)

def smooth_of(curves):
    v = to_vec(curves); out = []
    for k in range(1, len(curves)):
        if kink(v, [k]) < 0.05: out.append(k)
    return out

def draw(curves_list, region, out, k=8):
    x0, y0, x1, y1 = region
    base = cv2.resize(d.src[y0:y1, x0:x1], None, fx=k, fy=k, interpolation=cv2.INTER_CUBIC)
    base = (base * 0.45 + 255 * 0.55).astype(np.uint8)
    for curves, w, col in curves_list:
        q = ((flatten_path(curves, 0.1) - [x0, y0]) * k).astype(np.int32)
        cv2.polylines(base, [q], False, col, 1, cv2.LINE_AA)
        for c in curves:
            for a, b in ((c[0], c[1]), (c[3], c[2])):
                A = tuple(((np.array(a) - [x0, y0]) * k).astype(int)); B = tuple(((np.array(b) - [x0, y0]) * k).astype(int))
                cv2.line(base, A, B, col, 1); cv2.circle(base, B, 2, col, -1)
            cv2.circle(base, tuple(((np.array(c[0]) - [x0, y0]) * k).astype(int)), 3, col, -1)
        cv2.circle(base, tuple(((np.array(curves[-1][3]) - [x0, y0]) * k).astype(int)), 3, col, -1)
    cv2.imwrite(out, base)
    return base

if __name__ == "__main__":
    res = {}
    for name, idx in (("lapel", 17), ("jaw", 8)):
        p = paths[idx]
        w = float(np.median(profile(d, p)))
        curves, _ = fit_cornered(p)
        J = Judge(d, p, w)
        s0 = J.score(curves, w)
        t = time.time()
        oc, ow, s1, ev = optimise(J, curves, w, smooth_of(curves))
        res[name] = dict(anchors=len(curves) + 1, start=round(float(s0), 3), after=round(float(s1), 3),
                         width=(round(float(w), 2), round(float(ow), 2)), evals=ev, secs=round(time.time() - t, 1))
        lo = np.floor(p.min(0) - 4).astype(int); hi = np.ceil(p.max(0) + 4).astype(int)
        draw([(curves, w, (0, 0, 220)), (oc, ow, (200, 90, 0))], (*lo, *hi), f"opt-{name}.png")
        json.dump({"curves": [[list(map(float, q)) for q in c] for c in oc], "width": float(ow)}, open(f"opt-{name}.json", "w"))
    print(json.dumps(res, indent=1))
