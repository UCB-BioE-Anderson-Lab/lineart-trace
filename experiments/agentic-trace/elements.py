"""Pathfinder divide: the silhouette is cut by the lines' own centre paths
(and the solid dark shapes) into faces; each face is filled with the colour
the source has inside it, and reaches under the lines that bound it, so
neighbouring colours share their boundary: the line drawn over it."""
import sys, io, contextlib, pickle; sys.path.insert(0, ".")
import cv2, numpy as np
with contextlib.redirect_stdout(io.StringIO()):
    import fix
from fix import d, shapes, H, W, S, mask
from agent import svg_of, d_of, d_loops
from lineart_trace.raster import flatten_path
from lineart_trace.color import separate_colors

lines = pickle.load(open("pruned-lines.pkl", "rb"))
EYES = [(180, 97, 198.5, 116.5), (206.6, 97, 213.8, 116.5)]      # left eye+brow, right eye+brow
def in_box(pts, b): return ((pts[:, 0] >= b[0]) & (pts[:, 0] <= b[2]) & (pts[:, 1] >= b[1]) & (pts[:, 1] <= b[3])).mean()
lines = [L for L in lines if max(in_box(flatten_path(L[0], 0.3), b) for b in EYES) < 0.6]
shapes = [e for e in shapes if True]
nose = np.zeros((H, W), np.uint8)
for curves, w, col, tag in lines:
    q = np.round(flatten_path(curves, 0.1) * S).astype(np.int32)
    cv2.polylines(nose, [q], False, 1, max(1, int(round(w * S))))
eye = np.zeros((H, W), np.uint8)
for b in EYES:
    cv2.rectangle(eye, (int(b[0] * S), int(b[1] * S)), (int(b[2] * S), int(b[3] * S)), 1, -1)
eye = (eye & d.half & (1 - d.blob) & (1 - cv2.dilate(nose, np.ones((3, 3), np.uint8)))).astype(np.uint8)
eye = cv2.morphologyEx(eye, cv2.MORPH_OPEN, np.ones((3, 3), np.uint8))
INK = "#1d2022"
eye_els = [("fill", d_loops(d._fit_region(eye, 0.3)), INK)]

# silhouette, as build_object makes it
pap = (1 - d.ink).astype(np.uint8)
n, lab, st, _ = cv2.connectedComponentsWithStats(pap, connectivity=4)
under = np.zeros((H, W), np.uint8)
for i in range(1, n):
    a = st[i, cv2.CC_STAT_AREA]
    if a < 8 * S * S: continue
    reg = (lab == i)
    if (reg & (mask > 0)).sum() < 0.6 * a: continue
    under[reg] = 1
under = cv2.dilate(under, np.ones((5, 5), np.uint8), iterations=2) & (under | d.ink) & mask
sil = cv2.morphologyEx((under | (d.ink & mask)).astype(np.uint8), cv2.MORPH_CLOSE, np.ones((9, 9), np.uint8))

# solid dark shapes (hair, borders) stay as their own fills, drawn over the faces
blob = (d.blob & mask).astype(np.uint8)
layers = separate_colors(d.up, 0, mask=blob, merge=14, blend=8)
dark, dark_els = np.zeros((H, W), np.uint8), []
for l in layers:
    if max(l.color) > 70: continue
    reg = cv2.morphologyEx((l.mask & blob).astype(np.uint8), cv2.MORPH_CLOSE, np.ones((3, 3), np.uint8))
    if reg.sum() < 4 * S * S: continue
    dark |= reg
    dark_els.append(("fill", d_loops(d._fit_region(reg, 0.35)), l.hex))

# cut: centre paths of every line, and the dark shapes
cut = dark.copy()
for curves, w, col, tag in lines:
    q = np.round(flatten_path(curves, 0.1) * S).astype(np.int32)
    cv2.polylines(cut, [q], False, 1, 2)
faces_mask = (sil & (1 - cut)).astype(np.uint8)
n, lab, st, _ = cv2.connectedComponentsWithStats(faces_mask, connectivity=4)
faces, cols, info, fm = [], [], [], []
reach = int(np.ceil((max(w for _, w, _, _ in lines) / 2 + 0.75) * S))
for i in range(1, n):
    if st[i, cv2.CC_STAT_AREA] < 1.5 * S * S: continue
    f = (lab == i).astype(np.uint8)
    core = cv2.erode(f, np.ones((3, 3), np.uint8), iterations=2 * S) & (1 - d.ink) | \
           (cv2.erode(f, np.ones((3, 3), np.uint8), iterations=2 * S) & (d.ink & (1 - d.half)) * 0)
    pix = d.up[core > 0] if core.sum() > 4 else d.up[f > 0]
    # a face is the paper unless the source is coloured inside it
    colour_pix = d.up[(cv2.erode(f, np.ones((3, 3), np.uint8), iterations=S) > 0)]
    if len(colour_pix) == 0: colour_pix = d.up[f > 0]
    c = np.median(colour_pix, axis=0)
    grown = cv2.dilate(f, cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (2 * reach + 1, 2 * reach + 1))) & sil
    inkfrac = float(d.half[f > 0].mean())
    info.append((len(faces), st[i, :4] / S, inkfrac, "#%02x%02x%02x" % tuple(int(v) for v in c[::-1])))
    chroma = float(c.max() - c.min())
    hexc = INK if (inkfrac > 0.5 and chroma < 40) else "#%02x%02x%02x" % tuple(int(v) for v in c[::-1])
    faces.append(("fill", d_loops(d._fit_region(grown if hexc != INK else (f | (cv2.dilate(f, np.ones((3,3),np.uint8), iterations=reach) & d.half & sil)), 0.35)), hexc))
    fm.append((f, grown, hexc, c))
# lighter faces first, so a darker face's reach under a line wins
faces.sort(key=lambda e: -sum(int(e[2][k:k + 2], 16) for k in (1, 3, 5)))
strokes = [("stroke", d_of(c), col, w) for c, w, col, _ in lines]
import re
def _xy(e): return [float(v) for v in re.findall(r'-?[\d.]+', e[1])[:2]]
shapes = [e for e in shapes if len(_xy(e)) == 2 and not any(b[0] - 1 <= _xy(e)[0] <= b[2] + 1 and b[1] - 1 <= _xy(e)[1] <= b[3] + 1 for b in EYES)]
open("out/whole-elements.svg", "w").write(svg_of(faces + dark_els + shapes + eye_els + strokes, d.w, d.h))
print("faces", len(faces), "dark shapes", len(dark_els), "colours", sorted({e[2] for e in faces}))

import json
json.dump([(k, [float(x) for x in b], round(fr, 2), col) for k, b, fr, col in info], open("faces.json", "w"))
# labelled view: faces outlined and numbered, lines numbered
k = 3
base = cv2.resize(d.src, None, fx=k, fy=k, interpolation=cv2.INTER_CUBIC)
base = (base * 0.45 + 255 * 0.55).astype(np.uint8)
for j, b, fr, col in info:
    x, y, w_, h_ = b
    c = (0, 0, 220) if fr > 0.5 else (0, 150, 0)
    cv2.rectangle(base, (int(x * k), int(y * k)), (int((x + w_) * k), int((y + h_) * k)), c, 1)
    cv2.putText(base, f"F{j}", (int(x * k) + 2, int(y * k) + 11), 0, 0.4, c, 1)
for n, (curves, w, col, tag) in enumerate(lines):
    q = np.round(flatten_path(curves, 0.3) * k).astype(np.int32)
    cv2.polylines(base, [q], False, (200, 110, 0), 1)
    m = q[len(q) // 2]; cv2.putText(base, f"L{n}", (int(m[0]) + 3, int(m[1])), 0, 0.35, (200, 110, 0), 1)
cv2.imwrite("labels2.png", base[40 * k:300 * k, 40 * k:275 * k])
