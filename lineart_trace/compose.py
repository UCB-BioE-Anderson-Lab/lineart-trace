"""Composing a scene from separately drawn objects (an atlas sheet), ready to animate.

Cell 00 of an atlas is the finished scene; every later cell is one object,
drawn roughly where it sits. Putting the objects back together takes three
measurements and one trace:

- `register` finds where, and at what scale, each object sits in the scene:
  the object's ink is matched against the scene near where its cell says it
  should be, over a small range of scales. The match score is reported, so a
  badly placed object is a number, not a surprise.
- `depth_order` decides which object is in front where two overlap. Order of
  appearance is not depth: a person can arrive first and stand in front of a
  shelf that arrives later. For each overlapping pair both stackings are
  painted and compared with the scene; the one that looks like the scene
  wins. Ties and cycles fall back to the order of appearance.
- `silhouette` is an object's outline filled solid: traced line art is
  transparent inside its lines, so without a backing in the paper colour a
  shelf behind a person would show through her coat.
- each object is traced with the toolkit's tracer, in colour.

`check` paints the placed objects (as pictures, in depth order, on paper) and
compares the result with the scene: how much of the scene's ink they cover,
how much they put where the scene has none, and how much of the scene's ink
no object accounts for.
"""
from dataclasses import dataclass, field
from typing import Dict, List, Optional, Tuple

import cv2
import numpy as np

from .trace import trace_image

__all__ = ["Placed", "ink_of", "register", "register_all", "clip_to_scene", "silhouette", "depth_order", "paint", "check",
           "trace_object", "trace_patch"]


@dataclass
class Placed:
    n: int                        # cell number on the sheet (1 is the first object)
    name: str
    patch: np.ndarray             # the object's picture, cropped to its ink (BGR)
    ink: np.ndarray               # 0/1 ink mask of the patch
    sil: np.ndarray               # 0/1 silhouette of the patch
    x: float = 0.0                # where the patch's top left lands in the scene
    y: float = 0.0
    scale: float = 1.0
    score: float = 0.0            # match score, -1 to 1
    extra: Dict = field(default_factory=dict)

    @property
    def box(self) -> Tuple[int, int, int, int]:
        h, w = self.patch.shape[:2]
        return (int(round(self.x)), int(round(self.y)),
                int(round(self.x + w * self.scale)), int(round(self.y + h * self.scale)))


def ink_of(img: np.ndarray, paper, thresh: int = 45, min_area: int = 12) -> np.ndarray:
    """0/1 mask of everything that is not paper, specks under `min_area` dropped."""
    d = np.abs(img[:, :, :3].astype(int) - np.array(paper, int)).max(axis=2)
    m = (d > thresh).astype(np.uint8)
    n, lab, st, _ = cv2.connectedComponentsWithStats(m, 8)
    keep = np.zeros(n, np.uint8)
    keep[1:] = st[1:, cv2.CC_STAT_AREA] >= min_area
    return keep[lab]


def silhouette(ink: np.ndarray, close: int = 5) -> np.ndarray:
    """The ink's outline filled solid: gaps up to `close` px bridged, enclosed paper filled."""
    k = cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (2 * close + 1, 2 * close + 1))
    m = cv2.morphologyEx(ink, cv2.MORPH_CLOSE, k)
    h, w = m.shape
    # An object the sheet's cell cut through (a cloud running off the cell's
    # side) has an open outline there: close it along each edge it reaches,
    # from its first inked pixel on that edge to its last.
    for line in (m[0], m[-1], m[:, 0], m[:, -1]):
        on = np.flatnonzero(line)
        if len(on) > 1:
            line[on[0]:on[-1] + 1] = 1
    pad = np.zeros((h + 2, w + 2), np.uint8)
    pad[1:-1, 1:-1] = m
    flood = pad.copy()
    cv2.floodFill(flood, None, (0, 0), 1)
    holes = (flood == 0).astype(np.uint8)[1:-1, 1:-1]
    return ((m | holes) > 0).astype(np.uint8) | ink


def crop_object(cell: np.ndarray, paper, pad: int = 4) -> Optional[Tuple[np.ndarray, np.ndarray, int, int]]:
    """(patch, ink, x0, y0): the cell cropped to its ink, and where that sits in the cell.

    Ink touching the cell's edge that is thin (at most 5 px across) or small
    (under 150 px) is left over from the sheet's crop marks and frame lines,
    not part of the object; it is blanked to paper before cropping.
    """
    cell = cell.copy()
    ink = ink_of(cell, paper)
    h, w = ink.shape
    n, lab, st, _ = cv2.connectedComponentsWithStats(ink, 8)
    for i in range(1, n):
        x, y, bw, bh, a = st[i]
        edge = x <= 1 or y <= 1 or x + bw >= w - 1 or y + bh >= h - 1
        if edge and (min(bw, bh) <= 5 or a < 150):
            cell[lab == i] = paper
            ink[lab == i] = 0
    ys, xs = np.nonzero(ink)
    if not len(xs):
        return None
    h, w = ink.shape
    x0, y0 = max(0, xs.min() - pad), max(0, ys.min() - pad)
    x1, y1 = min(w, xs.max() + pad + 1), min(h, ys.max() + pad + 1)
    return cell[y0:y1, x0:x1].copy(), ink[y0:y1, x0:x1].copy(), int(x0), int(y0)


def register(scene: np.ndarray, patch: np.ndarray, guess: Tuple[float, float],
             window: int = 60, scales=None) -> Tuple[float, float, float, float]:
    """(x, y, scale, score): where `patch` best matches `scene` near `guess`.

    Coarse first (scales 0.5 to 1.3, a window of a third of the scene), then
    fine round the best (steps of 0.01, the given window). An image model
    draws the finished scene smaller or larger than the objects, by as much
    as a third on the sheets tried.
    """
    if scales is None:
        H, W = scene.shape[:2]
        coarse = register(scene, patch, guess, max(window, max(H, W) // 3),
                          np.arange(0.5, 1.301, 0.05))
        x, y, s0, _ = coarse
        return register(scene, patch, (x, y), window // 2 + 10,
                        np.arange(s0 - 0.05, s0 + 0.0501, 0.01))
    g_scene = cv2.cvtColor(scene, cv2.COLOR_BGR2GRAY).astype(np.float32)
    g_patch = cv2.cvtColor(patch, cv2.COLOR_BGR2GRAY).astype(np.float32)
    H, W = g_scene.shape
    best = (guess[0], guess[1], 1.0, -2.0)
    for sc in scales:
        p = cv2.resize(g_patch, None, fx=sc, fy=sc, interpolation=cv2.INTER_AREA)
        ph, pw = p.shape
        if ph >= H or pw >= W:
            continue
        x0 = int(max(0, guess[0] - window))
        y0 = int(max(0, guess[1] - window))
        x1 = int(min(W, guess[0] + pw + window))
        y1 = int(min(H, guess[1] + ph + window))
        if x1 - x0 < pw or y1 - y0 < ph:
            continue
        r = cv2.matchTemplate(g_scene[y0:y1, x0:x1], p, cv2.TM_CCOEFF_NORMED)
        _, mx, _, (bx, by) = cv2.minMaxLoc(r)
        if mx > best[3]:
            best = (float(x0 + bx), float(y0 + by), float(sc), float(mx))
    return best


def register_all(scene: np.ndarray, items: List[Tuple[np.ndarray, float, float]],
                 sure: float = 0.7) -> Tuple[List[Tuple[float, float, float, float]], Dict]:
    """Place every object of one sheet: (x, y, scale, score) each, and how the sheet maps.

    A placement is a proposal: draw it back (the slide's check picture) and
    correct a wrong one in the storyboard with ``"place": [x, y, scale]``.

    `items` is (patch, x, y) per object, x and y where the patch sits in its
    own cell. An image model draws a sheet's finished scene at one scale and
    offset from its object cells, so: place each object on its own (coarse
    then fine), take the scale and offset from the objects that matched
    surely (score at least `sure`), then place every object again near where
    that mapping puts it, at that scale give or take 0.04. Sparse objects (a
    shelf, an arrow) match poorly alone and well once the sheet's mapping is
    known. With fewer than two sure objects the first placements stand.
    """
    first = [register(scene, p, (x, y)) for p, x, y in items]
    good = [(r, it) for r, it in zip(first, items) if r[3] >= sure]
    if len(good) < 2:
        return first, {"sure": len(good), "mapping": None}
    sc = float(np.median([r[2] for r, _ in good]))
    tx = float(np.median([r[0] - sc * it[1] for r, it in good]))
    ty = float(np.median([r[1] - sc * it[2] for r, it in good]))
    out = []
    for (p, x, y), r0 in zip(items, first):
        r = register(scene, p, (sc * x + tx, sc * y + ty), 25,
                     np.arange(sc - 0.04, sc + 0.0401, 0.01))
        # A sure first placement stands at its own scale: an image model does not
        # keep one scale across a sheet (on one sheet, 0.99 for a person and 0.74
        # for a close-up, both matching surely). An unsure one is replaced by the
        # placement near the sheet's mapping, unless that is worse still.
        keep_first = r0[3] >= sure or r0[3] > r[3] + 0.15
        out.append(r0 if keep_first else r)
    return out, {"sure": len(good), "mapping": {"scale": round(sc, 3), "dx": round(tx, 1),
                                                 "dy": round(ty, 1)}}


def clip_to_scene(o: Placed, scene: np.ndarray, paper, reach: int = 3) -> None:
    """Keep only the object's ink that lies on the scene's ink (within `reach` px).

    For an object drawn with parts the finished scene does not have. Its
    picture outside the kept ink becomes paper, and its silhouette is redrawn.
    """
    H, W = scene.shape[:2]
    s_ink = ink_of(scene, paper)
    near = cv2.dilate(s_ink, np.ones((2 * reach + 1, 2 * reach + 1), np.uint8))
    # the scene's ink, brought back into the patch's own pixels
    M = np.float32([[1 / o.scale, 0, -o.x / o.scale], [0, 1 / o.scale, -o.y / o.scale]])
    h, w = o.patch.shape[:2]
    back = cv2.warpAffine(near * 255, M, (w, h), flags=cv2.INTER_NEAREST) > 0
    drop = (o.ink > 0) & ~back
    o.patch[drop] = paper
    o.ink = (o.ink > 0) & back
    o.ink = o.ink.astype(np.uint8)
    o.sil = silhouette(o.ink)
    o.extra["clipped_px"] = int(drop.sum())


def _placed_layer(o: Placed, shape) -> Tuple[np.ndarray, np.ndarray]:
    """The object's picture and silhouette warped into a canvas of `shape`."""
    H, W = shape[:2]
    M = np.float32([[o.scale, 0, o.x], [0, o.scale, o.y]])
    pic = cv2.warpAffine(o.patch, M, (W, H), flags=cv2.INTER_LINEAR, borderValue=(0, 0, 0))
    sil = cv2.warpAffine(o.sil * 255, M, (W, H), flags=cv2.INTER_LINEAR) > 127
    return pic, sil


def paint(objects: List[Placed], order: List[int], shape, paper) -> np.ndarray:
    """The placed objects painted in `order` (indices into objects) on paper."""
    canvas = np.zeros(shape[:2] + (3,), np.uint8)
    canvas[:] = paper
    for i in order:
        pic, sil = _placed_layer(objects[i], shape)
        canvas[sil] = pic[sil]
    return canvas


def depth_order(objects: List[Placed], scene: np.ndarray, paper) -> Tuple[List[int], List[Dict]]:
    """Back to front order (indices), and the evidence for every overlapping pair."""
    n = len(objects)
    layers = [_placed_layer(o, scene.shape) for o in objects]
    front = {i: set() for i in range(n)}     # front[i]: objects i is in front of
    evidence = []
    sc = scene.astype(int)
    for i in range(n):
        for j in range(i + 1, n):
            ov = layers[i][1] & layers[j][1]
            if ov.sum() < 30:
                continue
            ei = np.abs(layers[i][0][ov].astype(int) - sc[ov]).mean()   # i on top
            ej = np.abs(layers[j][0][ov].astype(int) - sc[ov]).mean()   # j on top
            if abs(ei - ej) < 2.0:
                top = None
            else:
                top = i if ei < ej else j
            if top is not None:
                front[top].add(j if top == i else i)
            evidence.append({"a": objects[i].name, "b": objects[j].name, "overlap_px": int(ov.sum()),
                             "front": objects[top].name if top is not None else None,
                             "error_a_on_top": round(float(ei), 1),
                             "error_b_on_top": round(float(ej), 1)})
    # back to front: repeatedly take the earliest-appearing object that is in front of
    # nothing still waiting (so it can go at the back)
    waiting, order = list(range(n)), []
    while waiting:
        ready = [i for i in waiting if not (front[i] & set(waiting))]
        pick = min(ready) if ready else min(waiting)          # a cycle: appearance order
        order.append(pick)
        waiting.remove(pick)
    return order, evidence


def check(objects: List[Placed], order: List[int], scene: np.ndarray, paper) -> Dict:
    """How well the placed objects, painted in order, reproduce the scene."""
    painted = paint(objects, order, scene.shape, paper)
    s_ink = ink_of(scene, paper).astype(bool)
    p_ink = ink_of(painted, paper).astype(bool)
    k = np.ones((5, 5), np.uint8)
    s_near = cv2.dilate(s_ink.astype(np.uint8), k) > 0
    p_near = cv2.dilate(p_ink.astype(np.uint8), k) > 0
    covered = float((s_ink & p_near).sum() / max(1, s_ink.sum()))
    spill = float((p_ink & ~s_near).sum() / max(1, p_ink.sum()))
    any_sil = np.zeros(scene.shape[:2], bool)
    for o in objects:
        any_sil |= _placed_layer(o, scene.shape)[1]
    unaccounted = float((s_ink & ~(cv2.dilate(any_sil.astype(np.uint8), k) > 0)).sum()
                        / max(1, s_ink.sum()))
    return {"coverage": round(covered, 3), "spill": round(spill, 3),
            "unaccounted": round(unaccounted, 3), "painted": painted}


def trace_object(o: Placed, paper, error: float = 1.0, upscale: int = 2, **kw):
    """The object's TraceResult, traced in colour from its patch, in the patch's pixels.

    Traced in outline mode (spec 3.17): every ink as filled shapes on its true
    edge, coloured inks grown under the darkest one, near-identical inks
    merged first, written with a half pixel trap. Measured on the 49 objects
    of the C6 comic against the centreline trace this replaced: paper showing
    through ink 1,410 px to 85, ink over paper 636 to 56, a quarter the SVG,
    a tenth the time. Centreline tracing drew a tapering line or a hair curl
    at one width and left seams between abutting fills.

    The patch is framed in a wide paper margin first: the tracer takes the
    commonest colour for the paper, and a patch cropped tight round a solid
    object (a black phone, a dark chair) is mostly ink, which it would read
    inside out. It is enlarged `upscale` times (cubic) before tracing, so
    curves are fitted to a smooth edge rather than a staircase of pixels.
    Lighting is not flattened (``flatten=False``): an atlas is drawn, not
    photographed, and flattening hollows a large solid shape. Any other
    tracing setting may be passed, for one object or a zone (spec 3.17).
    """
    kw.setdefault("mode", "outline")
    kw.setdefault("flatten", False)
    if kw["mode"] == "centreline":
        kw.setdefault("prune", 1.0)
        kw.setdefault("extend_ends", True)
    return trace_patch(o.patch, paper, error, upscale, **kw)


def trace_patch(patch: np.ndarray, paper, error: float = 1.0, upscale: int = 2, **kw):
    """`trace_object` on a bare picture: framed in paper, enlarged, traced, brought back.

    The pieces of an exported object (``animate --export``) record that they
    came this way, so a correction's ``retrace`` traces them the same way.
    """
    kw.setdefault("mode", "outline")
    kw.setdefault("flatten", False)
    h, w = patch.shape[:2]
    m = max(20, (max(h, w) + 1) // 2)
    framed = cv2.copyMakeBorder(patch, m, m, m, m, cv2.BORDER_CONSTANT,
                                value=tuple(int(v) for v in paper))
    k = max(1, int(upscale))
    if k > 1:
        framed = cv2.resize(framed, None, fx=k, fy=k, interpolation=cv2.INTER_CUBIC)
    res = trace_image(framed, colors=0, error=error * k, **kw)

    def back(p):
        return tuple(np.asarray(p, float) / k - m)
    for st in res.strokes:
        st.curves = [[back(p) for p in c] for c in st.curves]
        st.width = st.width / k
    for f in res.fills:
        f.loops = [[[back(p) for p in c] for c in loop] for loop in f.loops]
    res.stroke_width = res.stroke_width / k
    res.size = (w, h)
    return res
