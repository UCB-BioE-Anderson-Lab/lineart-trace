"""Whole scientist with junctions and eyes fixed.
Agent edits (structure): eyelids from anchors placed by eye; the nose cut off
where joining glued the right lid onto it.
Tools (geometry): line ends extended into the line or blob they stop short of,
then held there while the optimiser runs; stubs whose ink others already cover
dropped; ink nothing covers filled as shapes (pupils)."""
import sys, json; sys.path.insert(0, ".")
import cv2, numpy as np
from run_opt import d, paths, smooth_of
from optim import Judge, optimise, to_vec
from join import profile, fit_cornered
def catmull(pts):
    P = [np.array(p, float) for p in pts]
    P = [2 * P[0] - P[1]] + P + [2 * P[-1] - P[-2]]
    return [(tuple(P[i]), tuple(P[i] + (P[i + 1] - P[i - 1]) / 6), tuple(P[i + 1] - (P[i + 2] - P[i]) / 6), tuple(P[i + 1]))
            for i in range(1, len(P) - 2)]
from agent import build_object, svg_of, d_of, inside, S
from build_sci import poly
from lineart_trace.raster import flatten_path

H, W = d.ink.shape
mask = np.zeros((H, W), np.uint8)
cv2.fillPoly(mask, [(np.asarray(poly) * S).astype(np.int32)], 1)

def colour(p):
    col = np.median(d.src[np.clip(p[:, 1].astype(int), 0, d.h - 1), np.clip(p[:, 0].astype(int), 0, d.w - 1)], axis=0)
    return "#%02x%02x%02x" % tuple(int(v) for v in col[::-1])

def raster(curves, w, m=None):
    m = np.zeros((H, W), np.uint8) if m is None else m
    q = np.round(flatten_path(curves, 0.1) * S).astype(np.int32)
    cv2.polylines(m, [q], False, 1, max(1, int(round(w * S))))
    return m

# ---- agent cut: the right eye is joined to the hair; the hair ends at x 213.6 here
CUT = np.array([(205, 104.5), (213.6, 104.5), (213.6, 115.5), (205, 115.5)])
cm = np.zeros((H, W), np.uint8); cv2.fillPoly(cm, [(CUT * S).astype(np.int32)], 1)
d.blob = (d.blob & (1 - cm)).astype(np.uint8)

# ---- lines: start points, with the agent's structural edits
lines = []   # dict(pts, curves, smooth, colour)
EYE_L = [(182, 110.6), (186, 108.2), (190, 107.3), (195.6, 109.3)]
EYE_R = [(208.2, 108.6), (211, 107.6), (213.8, 107.8)]
for i, p in enumerate(paths):
    if len(p) < 4:
        continue
    if i == 3:                                   # left lid, dipped into the pupil
        p = np.array(EYE_L)
        lines.append(dict(pts=p, curves=catmull(EYE_L), smooth=[1, 2], col="#1d2022", tag="lid"))
        continue
    if i == 5:                                   # stub inside the right pupil
        continue
    if i == 2:                                   # nose, with the right lid glued on
        keep = ~((p[:, 0] > 207.0) & (p[:, 1] < 110.5))
        p = p[keep]
        lines.append(dict(pts=np.array(EYE_R), curves=catmull(EYE_R), smooth=[1], col="#1d2022", tag="lid"))
    cur, _ = fit_cornered(p)
    if cur:
        lines.append(dict(pts=p, curves=cur, smooth=smooth_of(cur), col=colour(p), tag=str(i)))

for L in lines:
    L["w"] = float(np.median(profile(d, L["pts"]))) if L["tag"] != "lid" else 2.2
    L["J"] = Judge(d, np.vstack([np.asarray(c) for c in L["curves"]]) if L["tag"] == "lid" else L["pts"], L["w"])
    L["curves"], L["w"], _, _ = optimise(L["J"], L["curves"], L["w"], L["smooth"])

# ---- fills (silhouette, blobs) without the chain-based dots
els, _ = build_object(d, poly, error=0.35)
fills = [e for e in els if e[0] == "fill"][:]
blob = (d.blob & mask).astype(np.uint8)

# ---- stubs: drop a short line whose ink the others already cover
def others(skip):
    m = blob.copy()
    for L in lines:
        if L is not skip:
            raster(L["curves"], L["w"], m)
    return m
dropped = []
for L in sorted(lines, key=lambda L: len(flatten_path(L["curves"], 0.2))):
    length = np.hypot(*np.diff(flatten_path(L["curves"], 0.2), axis=0).T).sum()
    if length > 3.5 * L["w"] or L["tag"] == "lid":
        continue
    mine = raster(L["curves"], L["w"]) & d.half
    if mine.sum() == 0 or (mine & others(L)).sum() / mine.sum() > 0.6:
        lines[:] = [M for M in lines if M is not L]; dropped.append(L["tag"])

# ---- junctions: extend an end that stops short of other ink, then hold it there
snapped = 0
for L in lines:
    oth = cv2.dilate(others(L), np.ones((3, 3), np.uint8))
    v = to_vec(L["curves"]); n = len(v) // 2
    fixed = []
    for end, nb, idx in ((0, 1, 0), (n - 1, n - 2, n - 1)):
        P = v.reshape(-1, 2)[end].copy(); Q = v.reshape(-1, 2)[nb]
        t = P - Q
        if np.hypot(*t) < 1e-6:
            continue
        t /= np.hypot(*t)
        x, y = (P * S).astype(int)
        if 0 <= y < H and 0 <= x < W and oth[y, x]:
            continue                                  # already meets something
        for s in np.arange(0.25, L["w"] / 2 + 2.0, 0.25):
            X = P + t * s
            x, y = (X * S).astype(int)
            if not (0 <= y < H and 0 <= x < W):
                break
            if not d.half[y, x]:
                break                                 # left the ink: a real free end
            if oth[y, x]:
                X = P + t * (s + L["w"] / 4)
                vv = v.reshape(-1, 2)
                vv[end] = X; vv[nb] += X - P
                v = vv.ravel(); fixed += [2 * end, 2 * end + 1]
                snapped += 1
                break
    if fixed:
        from optim import to_curves
        L["curves"], L["w"], _, _ = optimise(L["J"], to_curves(v), L["w"], L["smooth"],
                                              steps=(0.5, 0.25, 0.12), fixed=set(fixed))

# ---- leftover ink nothing covers becomes shapes (pupils)
cov = others(None)
cov = cv2.dilate(cov, np.ones((3, 3), np.uint8))
left = (d.half & mask & (1 - cov)).astype(np.uint8)
left = cv2.morphologyEx(left, cv2.MORPH_OPEN, np.ones((5, 5), np.uint8))
n, lab, st, _ = cv2.connectedComponentsWithStats(left, connectivity=8)
shapes = []
for i in range(1, n):
    if st[i, cv2.CC_STAT_AREA] < 2 * S * S:
        continue
    reg = (lab == i).astype(np.uint8)
    reg = cv2.dilate(reg, np.ones((3, 3), np.uint8)) & d.half      # reach back under the line
    col = np.median(d.up[reg > 0], axis=0)
    shapes.append(("fill", d_of_loops := __import__("agent").d_loops(d._fit_region(reg, 0.35)),
                   "#%02x%02x%02x" % tuple(int(v) for v in col[::-1])))
    x, y, w_, h_ = st[i, :4] / S
    print("shape", round(x,1), round(y,1), round(w_,1), round(h_,1), shapes[-1][2])

strokes = [("stroke", d_of(L["curves"]), L["col"], L["w"]) for L in lines]
s = svg_of(fills + shapes + strokes, d.w, d.h)
open("out/whole-fixed.svg", "w").write(s)
sc = [float(L["J"].score(L["curves"], L["w"])) for L in lines]
ln = [len(flatten_path(L["curves"], 0.2)) for L in lines]
print({"lines": len(lines), "dropped stubs": dropped, "ends snapped": snapped, "leftover shapes": len(shapes),
       "edge distance": round(float(np.dot(sc, ln) / sum(ln)), 3),
       "worst": sorted(zip([L["tag"] for L in lines], [round(x, 2) for x in sc]), key=lambda t: -t[1])[:6]})
