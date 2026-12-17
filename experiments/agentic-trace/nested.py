"""Her as nested dolls, drawn from the outside in. Each node is an area, a
shape or a line; a node's mask is clipped to its parent's, so a child never
spills out of its parent and shares the parent's boundary where they meet.
  scene (paper)
    her silhouette (ink: the dark the lines are made of)
      areas the lines divide her into: coat panels, shirt, hands, hair highlights
      skin of the face
        eyes and brows (shapes)
        nose, mouth (lines)
      lines of the coat, hair and body"""
import sys, io, contextlib, json; sys.path.insert(0, ".")
import cv2, numpy as np
with contextlib.redirect_stdout(io.StringIO()):
    import elements as E
from elements import d, S, H, W, INK, sil, fm, lines, eye, EYES
from agent import svg_of, d_of, d_loops
from lineart_trace.raster import flatten_path

MODE = sys.argv[1] if len(sys.argv) > 1 else "grown"     # grown: areas reach under lines; exact: areas stop at the ink

def node(name, kind, mask=None, colour=None, d_path=None, width=None, children=()):
    return dict(name=name, kind=kind, mask=mask, colour=colour, d=d_path, width=width, children=list(children))

def hexof(c): return "#%02x%02x%02x" % tuple(int(v) for v in c[::-1])

def exact(grown, c):
    """the area's own colour inside its region: where the source is that colour"""
    ink = np.array([int(INK[k:k + 2], 16) for k in (5, 3, 1)], np.float32)      # BGR
    up = d.up.astype(np.float32)
    near = np.linalg.norm(up - c.astype(np.float32), axis=2) < np.linalg.norm(up - ink, axis=2)
    m = (grown & near).astype(np.uint8)
    return cv2.morphologyEx(m, cv2.MORPH_CLOSE, np.ones((3, 3), np.uint8)) & grown

def line_mask(curves, w):
    m = np.zeros((H, W), np.uint8)
    cv2.polylines(m, [np.round(flatten_path(curves, 0.1) * S).astype(np.int32)], False, 1, max(1, int(round(w * S))))
    return m

# --- which area is the skin of her face: the one under a point I pick on her cheek
SKIN_AT = (200, 128)
areas, skin = [], None
for f, grown, hexc, c in fm:
    if hexc == INK:
        continue                                   # ink areas are the silhouette showing through
    m = grown if MODE == "grown" else exact(grown, c)
    n = node(f"area {hexc}", "area", m, hexc)
    if f[int(SKIN_AT[1] * S), int(SKIN_AT[0] * S)]:
        n["name"] = "skin"; skin = n
    areas.append(n)

# --- children of the skin: eyes and brows (shapes), nose and mouth (lines)
skin_reach = cv2.dilate(skin["mask"], np.ones((3, 3), np.uint8), iterations=3 * S)
skin["children"].append(node("eyes and brows", "shape", eye & skin_reach, INK))
body_lines, face_lines = [], []
for curves, w, col, tag in lines:
    lm = line_mask(curves, w)
    inside = (lm & skin_reach).sum() / max(1, lm.sum())
    (face_lines if inside > 0.8 else body_lines).append(node(f"line {tag}", "line", lm, col, d_of(curves), w))
skin["children"] += face_lines

her = node("her", "area", sil, INK, children=areas + body_lines)
scene = node("scene", "area", np.ones((H, W), np.uint8), "#F7F6F1", children=[her])

def outline_of(m):
    """a parent's outline with its holes filled: what its children are clipped to"""
    out = np.zeros_like(m)
    cs, _ = cv2.findContours(m.astype(np.uint8), cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_NONE)
    cv2.drawContours(out, cs, -1, 1, -1)
    return out

# --- draw from the outside in, each mask clipped to its parent's outline
els, tree = [], []
def draw(n, parent_mask, depth):
    m = n["mask"] & parent_mask if n["kind"] != "line" else None
    if n["kind"] == "line":
        els.append(("stroke", n["d"], n["colour"], n["width"]))
    elif n is not scene:
        if m.sum() < S * S:
            return
        els.append(("fill", d_loops(d._fit_region(m, 0.35)), n["colour"]))
    tree.append("  " * depth + f'{n["name"]} ({n["kind"]}, {n["colour"]})')
    for ch in n["children"]:
        draw(ch, outline_of(m) if m is not None else parent_mask, depth + 1)
draw(scene, np.ones((H, W), np.uint8), 0)
open(f"out/whole-nested-{MODE}.svg", "w").write(svg_of(els, d.w, d.h))
# a short tree: collapse runs of siblings of one kind
from itertools import groupby
short = []
for k, g in groupby(tree, key=lambda t: (len(t) - len(t.lstrip()), t.strip().split(" ")[0])):
    g = list(g)
    short.append(g[0] if len(g) == 1 else g[0].split(" (")[0].rsplit(" ", 1)[0] + f"  ... x{len(g)} {k[1]}s")
print(MODE, "elements", len(els)); print("\n".join(short))
