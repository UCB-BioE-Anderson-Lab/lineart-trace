"""agentic.py: the tool the trace-by-agent skill drives.

The toolkit fits geometry; the agent decides structure, in decisions.json.

    python agentic.py prepare IMAGE WORK     lines found, joined, optimised; labels.png; decisions.json template
    python agentic.py build WORK             the nested drawing from decisions.json -> WORK/out.svg, elements.json
    python agentic.py solo WORK ID [ID ...]  one element (or several) alone over the source -> WORK/solo-ID.png
    python agentic.py score WORK             pixel score, whole and per element -> WORK/score.json, WORK/errors.png
    python agentic.py look WORK X0,Y0,X1,Y1  a gridded close-up of the source and of out.svg -> WORK/look-X0_Y0_X1_Y1.png
    python agentic.py measure WORK X0,Y0,X1,Y1  centre and width of every line crossing a thin strip
    python agentic.py refine WORK            fit the drawing to the source's pixels (paths: directions, handles, widths)
    python agentic.py diff WORK [X0,Y0,X1,Y1]  source | trace | both | difference -> WORK/diff*.png

diff and refine measure the built drawing (elements.json), not out.svg. A pixel at column
i spans x = i to i + 1: a line whose darkest pixel is column i is centred near i + 0.5.

Element ids: L# lines, A# areas, S# shapes, X# leftover ink shapes. Coordinates are
source pixels. decisions.json:

    {
      "outline": "auto",                  or [[x, y], ...] round the figure
      "areas": {"skin": [x, y]},          name an area by a point inside it, or by several
                                          points ([[x, y], [x, y]]): the areas under them become one
      "shapes": [{"name": "eyes", "parent": "skin",
                  "boxes": [[x0, y0, x1, y1]]}],   ink in the boxes becomes one filled
                                          shape; lines mostly inside a box are removed
      "cut": [[x0, y0, x1, y1]],          solid ink in these boxes is not part of any
                                          solid mass (frees an eye that touches the hair)
      "drop": ["L12", "X0"],              elements that are not real: any id (L, A, S, X)
      "walls": [[[x, y], [x, y]]],        dividing lines of your own, which split an area
                                          that the drawing's lines leave merged
      "line_parent": {"L7": "skin"},      put a line in a named area the tool did not choose
      "line_style": {"L32": {"width": 1.8, "colour": "#1d2022"}},   a line's fitted width or colour is wrong
      "keep_areas": [[x, y]]              points where a small region must stay an area
      "keep_lines": ["L12"]               lines a warning flags that you checked and keep
                                          (a thin paper gap that would be drawn as ink)
    }
A shape whose parent is null hangs from the figure itself.
"""
import json
import os
import pickle
import sys

import cv2
import numpy as np

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
sys.path.insert(0, os.path.join(HERE, "..", ".."))
from agent import S, Drawing, d_loops, d_of, svg_of, inside  # noqa: E402
from join import join_chains, fit_cornered, profile  # noqa: E402
from optim import Judge, optimise, to_vec, to_curves, kink  # noqa: E402
from lineart_trace.raster import flatten_path  # noqa: E402
from lineart_trace.fitting import fit_curve  # noqa: E402
from lineart_trace.color import separate_colors  # noqa: E402

INK = "#1d2022"


# ------------------------------------------------------------------ helpers
RK = 8          # supersampling of every drawing the tool measures: 1/8 px


def hexof(bgr):
    return "#%02x%02x%02x" % tuple(int(v) for v in bgr[::-1])


def bgr_of(hexc):
    return np.array([int(hexc[k:k + 2], 16) for k in (5, 3, 1)], np.float32)


def auto_outline(img):
    """Every piece of the drawing: one polygon round each separate piece of ink
    (a figure, an arrow beside it, a word), less crop marks left at the edge."""
    pap = np.median(img.reshape(-1, 3), axis=0)
    ink = (np.abs(img.astype(int) - pap).max(axis=2) > 60).astype(np.uint8)
    h, w = ink.shape
    n, lab, st, _ = cv2.connectedComponentsWithStats(ink, connectivity=8)
    for i in range(1, n):
        x, y, bw, bh, a = st[i]
        if (x <= 1 or y <= 1 or x + bw >= w - 1 or y + bh >= h - 1) and (min(bw, bh) <= 5 or a < 150):
            ink[lab == i] = 0                          # crop marks and frame lines from the sheet
    ink = cv2.morphologyEx(ink, cv2.MORPH_CLOSE, np.ones((9, 9), np.uint8))
    ink = cv2.dilate(ink, np.ones((7, 7), np.uint8))
    cs, _ = cv2.findContours(ink, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_NONE)
    polys = []
    for c in sorted(cs, key=cv2.contourArea, reverse=True):
        if cv2.contourArea(c) < 40:
            continue
        c = cv2.approxPolyDP(c, 1.0, True)
        polys.append([(float(x), float(y)) for [[x, y]] in c])
    return polys


def as_polys(outline):
    """An outline as a list of polygons: one polygon, or several."""
    if outline and isinstance(outline[0][0], (list, tuple)):
        return [[tuple(p) for p in q] for q in outline]
    return [[tuple(p) for p in outline]]


def inside_any(polys, pts):
    return np.any([inside(q, pts) for q in polys], axis=0)


def stroke_mask(shape, curves, w, thick=None):
    m = np.zeros(shape, np.uint8)
    q = np.round(flatten_path(curves, 0.1) * S).astype(np.int32)
    cv2.polylines(m, [q], False, 1, max(1, int(round((w if thick is None else thick) * S))))
    return m


def poly_mask(shape, poly, k=S):
    m = np.zeros(shape, np.uint8)
    for q in as_polys(poly):
        cv2.fillPoly(m, [(np.asarray(q) * k).astype(np.int32)], 1)
    return m


def box_mask(shape, boxes):
    m = np.zeros(shape, np.uint8)
    for b in boxes:
        cv2.rectangle(m, (int(b[0] * S), int(b[1] * S)), (int(b[2] * S), int(b[3] * S)), 1, -1)
    return m


def outline_of(m):
    out = np.zeros_like(m)
    cs, _ = cv2.findContours(m.astype(np.uint8), cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_NONE)
    cv2.drawContours(out, cs, -1, 1, -1)
    return out


def bbox(m):
    ys, xs = np.nonzero(m)
    if len(xs) == 0:
        return None
    return [float(xs.min()) / S, float(ys.min()) / S, float(xs.max() + 1) / S, float(ys.max() + 1) / S]


def length(curves):
    p = flatten_path(curves, 0.2)
    return float(np.hypot(*np.diff(p, axis=0).T).sum())


# ------------------------------------------------------------------ prepare
def _smooth_of(curves):
    v = to_vec(curves)
    return [k for k in range(1, len(curves)) if kink(v, [k]) < 0.05]


def _colour(d, p):
    return hexof(np.median(d.src[np.clip(p[:, 1].astype(int), 0, d.h - 1),
                                 np.clip(p[:, 0].astype(int), 0, d.w - 1)], axis=0))


def _split(c, t):
    p0, p1, p2, p3 = (np.array(x) for x in c)
    a, b, cc = p0 + t * (p1 - p0), p1 + t * (p2 - p1), p2 + t * (p3 - p2)
    ab, bc = a + t * (b - a), b + t * (cc - b)
    m = ab + t * (bc - ab)
    return (tuple(p0), tuple(a), tuple(ab), tuple(m)), (tuple(m), tuple(bc), tuple(cc), tuple(p3))


def _bez(c, t):
    p0, p1, p2, p3 = (np.array(x) for x in c)
    return (1 - t) ** 3 * p0 + 3 * (1 - t) ** 2 * t * p1 + 3 * (1 - t) * t ** 2 * p2 + t ** 3 * p3


def _ends(L):
    return [np.array(L["curves"][0][0]), np.array(L["curves"][-1][3])]


class _GroupJudge:
    def __init__(self, d, lines, members, pad=6):
        pts = np.vstack([flatten_path(lines[i]["curves"], 0.3) for i in members])
        lo = np.maximum(np.floor(pts.min(0) - pad).astype(int), 0)
        hi = np.minimum(np.ceil(pts.max(0) + pad).astype(int), [d.w, d.h])
        self.o = lo
        self.shape = ((hi[1] - lo[1]) * S, (hi[0] - lo[0]) * S)
        y0, x0 = lo[1] * S, lo[0] * S
        half = d.half[y0:y0 + self.shape[0], x0:x0 + self.shape[1]]
        edge = half - cv2.erode(half, np.ones((3, 3), np.uint8))
        near = np.zeros_like(half)
        for i in members:
            q = ((flatten_path(lines[i]["curves"], 0.3) - lo) * S).astype(np.int32)
            cv2.polylines(near, [q], False, 1, int((lines[i]["w"] + 4) * S))
        self.dt_src = cv2.distanceTransform((~edge.astype(bool)).astype(np.uint8), cv2.DIST_L2, 5) / S
        self.ys, self.xs = np.nonzero(edge & near)

    def score(self, cw):
        m = np.zeros(self.shape, np.uint8)
        for curves, w in cw:
            q = np.round((flatten_path(curves, 0.1) - self.o) * S).astype(np.int32)
            cv2.polylines(m, [q], False, 1, max(1, int(round(w * S))))
        e = (m - cv2.erode(m, np.ones((3, 3), np.uint8))).astype(bool)
        if not e.any() or len(self.ys) == 0:
            return 1e9
        dr = cv2.distanceTransform((~e).astype(np.uint8), cv2.DIST_L2, 5) / S
        return self.dt_src[e].mean() + dr[self.ys, self.xs].mean()


def _junctions(d, lines, slack=1.0):
    """Ends that meet become shared points; an end at the middle of a line splits it."""
    changed = True
    while changed:
        changed = False
        for A in lines:
            for e in _ends(A):
                for B in lines:
                    if B is A:
                        continue
                    ts = [(k, t, _bez(c, t)) for k, c in enumerate(B["curves"]) for t in np.linspace(0, 1, 25)]
                    k, t, P = min(ts, key=lambda r: np.hypot(*(r[2] - e)))
                    if np.hypot(*(P - e)) > B["w"] / 2 + A["w"] / 2 + slack or \
                            min(np.hypot(*(P - x)) for x in _ends(B)) < 2.5:
                        continue
                    c0, c1 = _split(B["curves"][k], float(t))
                    B2 = dict(B)
                    B2["curves"] = [c1] + B["curves"][k + 1:]
                    B2["smooth"] = [s - k - 1 for s in B["smooth"] if s > k + 1]
                    B["curves"] = B["curves"][:k] + [c0]
                    B["smooth"] = [s for s in B["smooth"] if s <= k]
                    lines.append(B2)
                    changed = True
                    break
                if changed:
                    break
            if changed:
                break
    E = [(i, j, e) for i, L in enumerate(lines) for j, e in enumerate(_ends(L))]
    parent = list(range(len(E)))

    def root(a):
        while parent[a] != a:
            a = parent[a]
        return a
    for a in range(len(E)):
        for b in range(a + 1, len(E)):
            ia, _, ea = E[a]
            ib, _, eb = E[b]
            if ia != ib and np.hypot(*(ea - eb)) <= max(lines[ia]["w"], lines[ib]["w"]) / 2 + slack:
                parent[root(a)] = root(b)
    groups = {}
    for a in range(len(E)):
        groups.setdefault(root(a), []).append(E[a][:2])
    nodes = [g for g in groups.values() if len({i for i, _ in g}) >= 2]
    merged = []
    for g in nodes:
        mem = {i for i, _ in g}
        for G in merged:
            if G["mem"] & mem:
                G["mem"] |= mem
                G["nodes"].append(g)
                break
        else:
            merged.append({"mem": set(mem), "nodes": [g]})
    for G in merged:
        members = sorted(G["mem"])
        node_of = {(i, j): n for n, g in enumerate(G["nodes"]) for i, j in g}
        _optimise_group(d, lines, members, node_of)
        _prune(d, lines, members)
    return [L for L in lines if not L.get("gone")]


def _optimise_group(d, lines, members, node_of, steps=(0.5, 0.25, 0.12), lam=0.6, rounds=6):
    J = _GroupJudge(d, lines, members)
    nodes = {}
    for (i, j), n in node_of.items():
        nodes.setdefault(n, []).append(_ends(lines[i])[j])
    N = {n: np.mean(v, axis=0) for n, v in nodes.items()}
    vecs = {i: to_vec(lines[i]["curves"]) for i in members}
    ws = {i: lines[i]["w"] for i in members}

    def build(N, vecs, ws):
        out = []
        for i in members:
            v = vecs[i].copy().reshape(-1, 2)
            for j, idx, nb in ((0, 0, 1), (1, len(v) - 1, len(v) - 2)):
                if (i, j) in node_of:
                    delta = N[node_of[(i, j)]] - v[idx]
                    v[idx] += delta
                    v[nb] += delta
            out.append((to_curves(v.ravel()), ws[i]))
        return out

    def f(N, vecs, ws):
        cw = build(N, vecs, ws)
        return J.score(cw) + lam * sum(kink(to_vec(c), lines[i]["smooth"]) for (c, _), i in zip(cw, members))
    best = f(N, vecs, ws)
    for st in steps:
        for _ in range(rounds):
            imp = False
            for n in sorted(N):
                for ax in (0, 1):
                    for sg in (1, -1):
                        T = dict(N)
                        T[n] = N[n].copy()
                        T[n][ax] += sg * st
                        s = f(T, vecs, ws)
                        if s < best - 1e-5:
                            N, best, imp = T, s, True
                            break
            for i in members:
                nv = len(vecs[i])
                for k in range(nv):
                    a = k // 2
                    if (a == 0 and (i, 0) in node_of) or (a == nv // 2 - 1 and (i, 1) in node_of):
                        continue
                    for sg in (1, -1):
                        v = vecs[i].copy()
                        v[k] += sg * st
                        T = dict(vecs)
                        T[i] = v
                        s = f(N, T, ws)
                        if s < best - 1e-5:
                            vecs, best, imp = T, s, True
                            break
                for sg in (1, -1):
                    nw = ws[i] + sg * st * 0.5
                    if nw > 0.6:
                        T = dict(ws)
                        T[i] = nw
                        s = f(N, vecs, T)
                        if s < best - 1e-5:
                            ws, best, imp = T, s, True
                            break
            if not imp:
                break
    for (c, w), i in zip(build(N, vecs, ws), members):
        lines[i]["curves"], lines[i]["w"] = c, w


def _prune(d, lines, members):
    """In a junction, a short line that its junction is no worse without is a spur."""
    live = [i for i in members if not lines[i].get("gone")]
    J = _GroupJudge(d, lines, live)
    base = J.score([(lines[i]["curves"], lines[i]["w"]) for i in live])
    for i in sorted(live, key=lambda i: length(lines[i]["curves"])):
        if length(lines[i]["curves"]) > 4 * lines[i]["w"]:
            continue
        rest = [k for k in live if k != i]
        if not rest:
            break
        s = J.score([(lines[k]["curves"], lines[k]["w"]) for k in rest])
        if s <= base + 0.02:
            lines[i]["gone"] = True
            live, base = rest, s


def prepare(image, work):
    os.makedirs(work, exist_ok=True)
    d = Drawing(image)
    poly = auto_outline(d.src)
    mine = [c for c in d.chains if inside_any(poly, c["pts"]).mean() >= 0.7]
    paths, _ = join_chains(mine)
    lines = []
    for p in paths:
        if len(p) < 4:
            continue
        curves, _ = fit_cornered(p)
        if not curves:
            continue
        w = float(np.median(profile(d, p)))
        sm = _smooth_of(curves)
        J = Judge(d, p, w)
        oc, ow, _, _ = optimise(J, curves, w, sm)
        if J.score(oc, ow) > J.score(curves, w):
            oc, ow = curves, w
        lines.append(dict(curves=oc, w=ow, col=_colour(d, p), smooth=sm))
    lines = _junctions(d, lines)
    # a "line" lying along the soft edge of a solid mass (hair, a filled shirt) is
    # the skeleton of that edge's antialiasing, not a line of the drawing
    near_mass = cv2.distanceTransform((1 - d.blob).astype(np.uint8), cv2.DIST_L2, 5) / S
    kept, edge = [], 0
    for L in lines:
        p = flatten_path(L["curves"], 0.3)
        dist = near_mass[np.clip((p[:, 1] * S).astype(int), 0, d.ink.shape[0] - 1),
                         np.clip((p[:, 0] * S).astype(int), 0, d.ink.shape[1] - 1)]
        if (dist < L["w"] / 2 + 1.0).mean() > 0.7:
            edge += 1
            continue
        kept.append(L)
    lines = kept
    for k, L in enumerate(lines):
        L["id"] = f"L{k}"
    pickle.dump({"image": os.path.abspath(image), "poly": poly, "lines": lines}, open(os.path.join(work, "state.pkl"), "wb"))
    if not os.path.exists(os.path.join(work, "decisions.json")):
        json.dump({"outline": "auto", "areas": {}, "shapes": [], "cut": [], "drop": []},
                  open(os.path.join(work, "decisions.json"), "w"), indent=1)
    build(work)
    labels(work)
    print(f"prepare: {len(lines)} lines ({edge} more set aside as the soft edges of solid masses); wrote labels.png, decisions.json, out.svg, elements.json")


# ------------------------------------------------------------------ build
def _load(work):
    st = pickle.load(open(os.path.join(work, "state.pkl"), "rb"))
    dec = json.load(open(os.path.join(work, "decisions.json")))
    d = Drawing(st["image"])
    d.soft = 0.0
    st["poly"] = as_polys(st["poly"]) if st["poly"] and isinstance(st["poly"][0][0], (list, tuple)) \
        else [st["poly"]]                              # state from before outlines had pieces
    if dec.get("outline", "auto") != "auto":
        st["poly"] = as_polys(dec["outline"])
    return d, st, dec


def _fit_glyphs(m, error=0.2, min_area=1.0):
    """Closed loops round a mask's regions and holes, small ones kept (an i's dot)."""
    cs, _ = cv2.findContours(m.astype(np.uint8), cv2.RETR_CCOMP, cv2.CHAIN_APPROX_NONE)
    loops = []
    for c in cs:
        if cv2.contourArea(c) < min_area * S * S:
            continue
        fit = fit_curve(c[:, 0, :].astype(float), error * S, closed=True, corner_angle=60, smooth=2)
        if fit:
            loops.append([[tuple(np.asarray(p) / S) for p in cu] for cu in fit])
    return loops


def _text_block(d, t, k, warnings, sil=None):
    """A block of text: its letters traced as shapes, holes and dots kept, over a
    patch of the colour behind them that hides whatever the rest drew there.

    The letters are the pixels nearer the text's colour than the ground's: the
    ground is the commonest colour in the boxes, the text the colour furthest
    from it. Light text on a coloured box works the same way as dark on paper."""
    H, W = d.ink.shape
    box = box_mask((H, W), t["boxes"]) > 0
    px = d.up[box].astype(np.float32)
    if not len(px):
        warnings.append(f"text '{t.get('text', '')}': its boxes are empty")
        return []
    # the ground is the commonest colour in the boxes: a median is pulled toward the
    # letters by their antialiased halo, and on a small coloured disc toward the paper
    q = (px // 8).astype(np.int32)
    keys = q[:, 0] * 1024 + q[:, 1] * 32 + q[:, 2]
    vals, counts = np.unique(keys, return_counts=True)
    top = vals[np.argmax(counts)]
    ground = np.median(px[keys == top], axis=0)
    if t.get("ground"):
        ground = bgr_of(t["ground"])
    dist = np.abs(d.up.astype(np.float32) - ground).max(axis=2)
    far = np.percentile(dist[box], 97)
    if far < 40:
        warnings.append(f"text '{t.get('text', '')}': no letters in its boxes (nothing differs from the ground)")
        return []
    fg = np.median(d.up[box & (dist > 0.8 * far)], axis=0)
    if t.get("colour"):
        fg = bgr_of(t["colour"])
    # each pixel goes to whichever of the two colours it is nearer: the edge falls
    # half way through the antialiasing, where the drawing's edge is
    near_fg = np.linalg.norm(d.up.astype(np.float32) - fg, axis=2)
    near_gr = np.linalg.norm(d.up.astype(np.float32) - ground, axis=2)
    # smoothed before the cut, so the edge follows the letter, not the pixel grid
    side = cv2.GaussianBlur(near_gr - near_fg, (0, 0), 0.3 * S)
    glyph = (box & (side > 0)).astype(np.uint8)
    if glyph.sum() < 2 * S * S:
        warnings.append(f"text '{t.get('text', '')}': no letters found in its boxes")
        return []
    # the ground covers the whole box where the figure is: whatever the rest drew
    # there (the fill that ran the letters together) is hidden under it
    under = box.astype(np.uint8)
    if sil is not None:
        under &= cv2.dilate(sil.astype(np.uint8), np.ones((3, 3), np.uint8))
    # letters cut by a box edge: ink of the text's colour on both sides of the edge
    edge = box & ~cv2.erode(box.astype(np.uint8), np.ones((3, 3), np.uint8)).astype(bool)
    outside = cv2.dilate(box.astype(np.uint8), np.ones((5, 5), np.uint8)).astype(bool) & ~box
    cut_px = (edge & (glyph > 0)).sum()
    beyond = (outside & (near_fg < near_gr)).sum()
    if cut_px > 3 * S and beyond > 3 * S:
        ys_, xs_ = np.nonzero(edge & (glyph > 0))
        warnings.append(f"text '{t.get('text', '')}': letters run across the edge of its box near "
                        f"({xs_.mean() / S:.0f}, {ys_.mean() / S:.0f}); widen the box to take the whole letter")
    ys, xs = np.nonzero(glyph)
    out = [dict(id=f"T{k}g", name=f"behind '{t.get('text', '')}'", kind="ground", parent=None,
                colour=hexof(ground), box=bbox(under), loops=_fit_region_holes(under))]
    out.append(dict(id=f"T{k}", name=t.get("text", ""), kind="text", parent=None, colour=hexof(fg),
                    box=[xs.min() / S, ys.min() / S, xs.max() / S, ys.max() / S],
                    loops=_fit_glyphs(glyph, t.get("error", 0.2))))
    return out


def _fit_region_holes(m):
    cs, _ = cv2.findContours(m.astype(np.uint8), cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_NONE)
    loops = []
    for c in cs:
        fit = fit_curve(c[:, 0, :].astype(float), 0.5 * S, closed=True, corner_angle=60, smooth=2)
        if fit:
            loops.append([[tuple(np.asarray(p) / S) for p in cu] for cu in fit])
    return loops


# ------------------------------------------------------------------ connect the dots
def _dir(a):
    return np.array([np.cos(a), np.sin(a)])


def _straight_curves(pp):
    """A straight-sided path: its anchors are the corners of a polygon, each corner
    rounded to the path's radius (0 for sharp)."""
    P, closed, r = np.array(pp["P"], float), pp["closed"], max(0.0, pp.get("radius", 0.0))
    n = len(P)
    line = lambda a, b: [list(map(float, a)), list(map(float, a + (b - a) / 3)),
                         list(map(float, a + 2 * (b - a) / 3)), list(map(float, b))]
    ends = []                       # per anchor: where the edge before it stops and after it starts
    arcs = []
    for j in range(n):
        if not closed and j in (0, n - 1) or r <= 0:
            ends.append((P[j], P[j]))
            arcs.append(None)
            continue
        a, b = P[j - 1], P[(j + 1) % n]
        u, v = P[j] - a, b - P[j]
        lu, lv = np.linalg.norm(u), np.linalg.norm(v)
        if lu < 1e-6 or lv < 1e-6:
            ends.append((P[j], P[j]))
            arcs.append(None)
            continue
        u, v = u / lu, v / lv
        phi = float(np.arccos(np.clip(u @ v, -1, 1)))          # how far the path turns
        if phi < 1e-3:
            ends.append((P[j], P[j]))
            arcs.append(None)
            continue
        t = min(r * np.tan(phi / 2), lu / 2, lv / 2)
        rr = t / np.tan(phi / 2)
        A, B = P[j] - u * t, P[j] + v * t
        h = 4 / 3 * np.tan(phi / 4) * rr
        ends.append((A, B))
        arcs.append([list(map(float, q)) for q in (A, A + u * h, B - v * h, B)])
    out = []
    for j in range(n if closed else n - 1):
        jb = (j + 1) % n
        out.append(line(ends[j][1], ends[jb][0]))
        if arcs[jb] is not None:
            out.append(arcs[jb])
    return out


def _path_curves(pp):
    """Cubic curves through a path's anchors: each anchor has a place, a direction
    in and out (the same unless it is a corner) and a handle length each way."""
    if pp.get("straight"):
        return _straight_curves(pp)
    P, ang, ln, closed = np.array(pp["P"], float), pp["ang"], pp["len"], pp["closed"]
    n = len(P)
    out = []
    for j in range(n if closed else n - 1):
        a, b = P[j], P[(j + 1) % n]
        jb = (j + 1) % n
        if pp.get("line_after") and pp["line_after"][j]:
            c1, c2 = a + (b - a) / 3, a + 2 * (b - a) / 3
        else:
            c1 = a + ln[j][1] * _dir(ang[j][1])
            c2 = b - ln[jb][0] * _dir(ang[jb][0])
        out.append([[float(v) for v in q] for q in (a, c1, c2, b)])
    return out


def _path_init(spec):
    pts = spec["anchors"]
    P = np.array([q[:2] for q in pts], float)
    corner = [len(q) > 2 and bool(q[2]) for q in pts]
    # 2 marks a corner whose next segment is straight
    line_after = [len(q) > 2 and q[2] == 2 for q in pts]
    closed = bool(spec.get("closed", False))
    n = len(P)
    ang, ln = [], []
    for j in range(n):
        prv = P[j - 1] if (closed or j > 0) else None
        nxt = P[(j + 1) % n] if (closed or j < n - 1) else None
        if prv is None:
            t_in = t_out = nxt - P[j]
        elif nxt is None:
            t_in = t_out = P[j] - prv
        elif corner[j]:
            t_in, t_out = P[j] - prv, nxt - P[j]
        else:
            t_in = t_out = nxt - prv
        ang.append([float(np.arctan2(t_in[1], t_in[0])), float(np.arctan2(t_out[1], t_out[0]))])
        li = np.linalg.norm(P[j] - prv) / 3 if prv is not None else 0.0
        lo = np.linalg.norm(nxt - P[j]) / 3 if nxt is not None else 0.0
        ln.append([float(li), float(lo)])
    # handle lengths from where the two tangents meet: for an arc turning by t, each
    # handle is 4/3 tan(t/4) / tan(t/2) of the way to that point, which is exact for
    # circles and for ellipses, where chord/3 bulges a flat ellipse into a box
    for j in range(n if closed else n - 1):
        jb = (j + 1) % n
        a, b = P[j], P[jb]
        ta, tb = _dir(ang[j][1]), _dir(ang[jb][0])
        M = np.array([ta, -tb]).T
        if abs(np.linalg.det(M)) < 1e-6:
            continue
        s_, u_ = np.linalg.solve(M, b - a)
        chord = np.linalg.norm(b - a)
        t = float(np.arccos(np.clip(ta @ tb, -1, 1)))
        if s_ <= 0 or u_ <= 0 or s_ > 2 * chord or u_ > 2 * chord or not (1e-3 < t < np.pi - 1e-3):
            continue
        kap = 4 / 3 * np.tan(t / 4) / np.tan(t / 2)
        ln[j][1], ln[jb][0] = float(kap * s_), float(kap * u_)
    pp = dict(P=P.tolist(), P0=P.tolist(), corner=corner, ang=ang, len=ln, closed=closed,
              straight=bool(spec.get("straight")), radius=float(spec.get("radius", 0.0)),
              slack=float(spec.get("slack", 1.5)), fix=list(spec.get("fix", [])), line_after=line_after)
    if spec.get("symmetric"):
        # mirror pairs about an upright axis: each anchor's partner is the anchor
        # nearest its mirror image; one on the axis is its own partner
        X = float((P[:, 0].min() + P[:, 0].max()) / 2)
        part = []
        for j in range(n):
            mx = np.array([2 * X - P[j, 0], P[j, 1]])
            part.append(int(np.argmin(np.linalg.norm(P - mx, axis=1))))
        pp["axis"], pp["partner"] = X, part
        for j in range(n):
            if part[j] == j:                     # on the axis: level, with equal handles
                a = 0.0 if np.cos(ang[j][1]) >= 0 else np.pi
                pp["ang"][j] = [a, a]
                pp["P"][j][0] = X
        _symmetrise(pp)
    return pp


def _symmetrise(pp):
    """Copy each left anchor onto its right partner, mirrored; a mirror reverses
    the path's direction, so in and out change places."""
    if "axis" not in pp:
        return
    X = pp["axis"]
    for j, q in enumerate(pp["partner"]):
        if q == j:
            pp["P"][j][0] = X
            m = (pp["len"][j][0] + pp["len"][j][1]) / 2
            pp["len"][j] = [m, m]
        elif pp["P0"][j][0] < X:
            pp["P"][q] = [2 * X - pp["P"][j][0], pp["P"][j][1]]
            pp["ang"][q] = [-pp["ang"][j][1], -pp["ang"][j][0]]
            pp["len"][q] = [pp["len"][j][1], pp["len"][j][0]]


def _closed_loop(curves):
    cs = [list(map(list, c)) for c in curves]
    a, b = np.array(cs[-1][3]), np.array(cs[0][0])
    if np.linalg.norm(a - b) > 1e-6:
        cs.append([list(a), list(a + (b - a) / 3), list(a + 2 * (b - a) / 3), list(b)])
    return cs


def _stroke_colour(d, curves, w, cover=None):
    """The ink of a stroke: the darkest third of the source in a band round it
    (the band is wider than the line, so the line's own pixels are the dark ones)."""
    m = np.zeros((d.h, d.w), np.uint8)
    cv2.polylines(m, [np.round(flatten_path(curves, 0.3)).astype(np.int32)], False, 1, max(1, int(round(w + 2))))
    if cover is not None:
        m &= (~cover).astype(np.uint8)
    px = d.src[m > 0].astype(np.float32)
    if len(px) < 3:
        return "#111111"
    lum = px.mean(axis=1)
    return hexof(np.median(px[lum <= np.percentile(lum, 33)], axis=0))


def _path_elements(d, spec, k, warnings):
    """A path the agent placed by eye: a fill, a stroke, or both."""
    if len(spec.get("anchors", [])) < 2:
        warnings.append(f"path {k} ({spec.get('name', '')}) needs two anchors or more")
        return []
    pp = _path_init(spec)
    curves = _path_curves(pp)
    w = float(spec.get("stroke", 2.0))
    name = spec.get("name", "")
    q = flatten_path(curves, 0.3)
    out = []
    fill = spec.get("fill")
    if fill:
        loop = _closed_loop(curves)
        if fill == "auto":
            m = np.zeros((d.h, d.w), np.uint8)
            cv2.fillPoly(m, [np.round(flatten_path(loop, 0.3)).astype(np.int32)], 1)
            inner = cv2.erode(m, np.ones((int(w) + 3, int(w) + 3), np.uint8))
            px = d.src[(inner if inner.sum() >= 4 else m) > 0]
            if len(px):
                # the commonest colour inside, not the median: ink and edges pull a median grey
                q_ = (px // 8).astype(np.int32)
                key = q_[:, 0] * 1024 + q_[:, 1] * 32 + q_[:, 2]
                vals, counts = np.unique(key, return_counts=True)
                fill = hexof(np.median(px[key == vals[np.argmax(counts)]], axis=0))
            else:
                fill = "#ffffff"
        out.append(dict(id=f"P{k}f", name=name, kind="path fill", parent=None, colour=fill,
                        box=[float(q[:, 0].min()), float(q[:, 1].min()), float(q[:, 0].max()), float(q[:, 1].max())],
                        loops=[loop], pair=k))
    if w > 0:
        col = spec.get("colour")
        if not col:
            col = _stroke_colour(d, curves, w)
        out.append(dict(id=f"P{k}", name=name, kind="path", parent=None, colour=col,
                        colour_given=bool(spec.get("colour")),
                        box=[float(q[:, 0].min() - w / 2), float(q[:, 1].min() - w / 2),
                             float(q[:, 0].max() + w / 2), float(q[:, 1].max() + w / 2)],
                        curves=curves, w=w, pair=k))
    out[0]["path"] = pp
    for e in out:
        e.setdefault("path", pp)
    return out


def _tune_paths(d, el, k=RK, rounds=3):
    """For each path placed by eye: its anchors stay within a pixel and a half of
    where they were put; their directions, handle lengths and the stroke's width
    move until the drawing's pixels match the source's as closely as they can."""
    src = d.src.astype(np.float32)
    bg = tuple(int(v) for v in np.median(d.src.reshape(-1, 3), axis=0))
    moves = [0]
    groups = {}
    for i, e in enumerate(el):
        if "pair" in e:
            groups.setdefault(e["pair"], []).append(i)
    for rnd in range(rounds):
        for key, idx in groups.items():
            pp = el[idx[0]]["path"]
            stroke = [i for i in idx if "curves" in el[i]]

            def regen():
                _symmetrise(pp)
                cs = _path_curves(pp)
                for i in idx:
                    el[i]["path"] = pp
                    if "loops" in el[i]:
                        el[i]["loops"] = [_closed_loop(cs)]
                    else:
                        el[i]["curves"] = cs
            P = np.array(pp["P"])
            wmax = max([el[i]["w"] for i in stroke] + [0])
            x0, y0 = max(0, int(P[:, 0].min() - wmax - 6)), max(0, int(P[:, 1].min() - wmax - 6))
            x1, y1 = min(d.w, int(P[:, 0].max() + wmax + 7)), min(d.h, int(P[:, 1].max() + wmax + 7))
            H_, W_ = (y1 - y0) * k, (x1 - x0) * k
            below = np.full((H_, W_, 3), bg, np.uint8)
            above = np.zeros((H_, W_, 3), np.uint8)
            amask = np.zeros((H_, W_), np.uint8)
            for j, o in enumerate(el):
                b = o.get("box")
                if j in idx or not b or b[2] < x0 or b[0] > x1 or b[3] < y0 or b[1] > y1:
                    continue
                if j < idx[0]:
                    _draw(below, o, k, x0, y0)
                else:
                    _draw(above, o, k, x0, y0, amask)
            ab = amask > 0
            target = src[y0:y1, x0:x1]

            def cost():
                img = below.copy()
                for i in idx:
                    _draw(img, el[i], k, x0, y0)
                img[ab] = above[ab]
                small = _soften(cv2.resize(img, (x1 - x0, y1 - y0), interpolation=cv2.INTER_AREA).astype(np.float32), d.soft)
                return float(np.linalg.norm(small - target, axis=2).sum())

            # the knobs: (get, set, step)
            knobs = []
            n = len(pp["P"])
            P0 = np.array(pp["P0"])
            sym = "axis" in pp
            for j in range(n):
                if sym and pp["partner"][j] != j and pp["P0"][j][0] > pp["axis"]:
                    continue                         # a right anchor follows its left partner
                on_axis = sym and pp["partner"][j] == j
                slack = pp.get("slack", 1.5)
                for ax in (() if "anchors" in pp.get("fix", []) else (1,) if on_axis else (0, 1)):
                    def g(j=j, ax=ax): return pp["P"][j][ax]
                    def s_(v, j=j, ax=ax, slack=slack):
                        pp["P"][j][ax] = float(np.clip(v, P0[j][ax] - slack, P0[j][ax] + slack))
                    knobs.append((g, s_, 0.4))
                if pp.get("straight"):
                    continue                         # a straight path has no directions or handles
                if on_axis:
                    pass
                elif pp["corner"][j]:
                    for side in (0, 1):
                        def g(j=j, side=side): return pp["ang"][j][side]
                        def s_(v, j=j, side=side): pp["ang"][j][side] = v
                        knobs.append((g, s_, 0.12))
                else:
                    def g(j=j): return pp["ang"][j][1]
                    def s_(v, j=j): pp["ang"][j][0] = pp["ang"][j][1] = v
                    knobs.append((g, s_, 0.12))
                for side in (0, 1):
                    if pp["len"][j][side] <= 0 and not pp["closed"]:
                        continue
                    def g(j=j, side=side): return pp["len"][j][side]
                    def s_(v, j=j, side=side):
                        # a handle longer than its curve's chord ties the curve in a loop
                        o = (j - 1 if side == 0 else j + 1) % n
                        chord = float(np.linalg.norm(np.array(pp["P"][j]) - np.array(pp["P"][o])))
                        pp["len"][j][side] = float(np.clip(v, 0.0, 0.75 * chord))
                    knobs.append((g, s_, 0.8))
            if sym:
                def g(): return pp["axis"]
                def s_(v):
                    pp["axis"] = float(np.clip(v, pp["P0"][0][0] * 0 + v, v))
                knobs.append((g, s_, 0.3))
            if pp.get("straight") and pp.get("radius", 0) > 0 and "radius" not in pp.get("fix", []):
                def g(): return pp["radius"]
                def s_(v): pp["radius"] = float(max(0.0, v))
                knobs.append((g, s_, 0.5))
            for i in (stroke if "width" not in pp.get("fix", []) else []):
                def g(i=i): return el[i]["w"]
                def s_(v, i=i): el[i]["w"] = float(max(0.5, v))
                knobs.append((g, s_, 0.3))
            regen()
            for i in stroke:
                if not el[i].get("colour_given"):
                    el[i]["colour"] = _stroke_colour(d, el[i]["curves"], el[i]["w"])
            best = cost()
            for scale in (1.0, 0.5, 0.25):
                improved = True
                while improved:
                    improved = False
                    for g, s_, st in knobs:
                        for sgn in (1, -1):
                            old = g()
                            s_(old + sgn * st * scale)
                            regen()
                            c = cost()
                            if c < best - 1e-3:
                                best, improved = c, True
                                moves[0] += 1
                                break
                            s_(old)
                            regen()
    for e in el:
        if "pair" in e:
            q = flatten_path(e["loops"][0] if "loops" in e else e["curves"], 0.3)
            hw = e.get("w", 0) / 2 if "curves" in e else 0
            e["box"] = [float(q[:, 0].min() - hw), float(q[:, 1].min() - hw),
                        float(q[:, 0].max() + hw), float(q[:, 1].max() + hw)]
    return moves[0]


def build(work):
    d, st, dec = _load(work)
    H, W = d.ink.shape
    poly = st["poly"]
    mask = poly_mask((H, W), poly)
    if dec.get("cut"):
        d.blob = (d.blob & (1 - box_mask((H, W), dec["cut"]))).astype(np.uint8)
    drop = set(dec.get("drop", []))
    warnings = []

    def in_boxes(L, boxes):
        p = flatten_path(L["curves"], 0.3)
        return box_mask((H, W), boxes)[np.clip((p[:, 1] * S).astype(int), 0, H - 1),
                                       np.clip((p[:, 0] * S).astype(int), 0, W - 1)].mean() >= 0.6
    cand = [L for L in st["lines"] if L["id"] not in drop]
    all_boxes = [b for s in dec.get("shapes", []) for b in s["boxes"]]
    outside = [L for L in cand if not all_boxes or not in_boxes(L, all_boxes)]
    linem0 = np.zeros((H, W), np.uint8)
    for L in outside:
        linem0 |= stroke_mask((H, W), L["curves"], L["w"])
    shapes, removed = [], set()
    for k, s in enumerate(dec.get("shapes", [])):
        # a shape takes the ink in its boxes (faint grey ink too), less solid masses and lines kept
        m = box_mask((H, W), s["boxes"]) & d.ink & (1 - d.blob) & (1 - cv2.dilate(linem0, np.ones((3, 3), np.uint8)))
        m = cv2.morphologyEx(m.astype(np.uint8), cv2.MORPH_OPEN, np.ones((3, 3), np.uint8))
        if m.sum() < 2 * S * S or not d._fit_region(m.astype(np.uint8), 0.35):
            warnings.append(f"shape '{s['name']}' is empty or too small to draw as a shape: the lines in its "
                            f"boxes are kept as lines")
            continue
        cy_, cx_ = [int(v) for v in np.argwhere(m).mean(axis=0) / S]
        dark_px = d.up[(m > 0) & (d.inkd > 0.5)] if ((m > 0) & (d.inkd > 0.5)).any() else d.up[m > 0]
        col = s.get("colour") or hexof(np.median(dark_px, axis=0))
        shapes.append(dict(id=f"S{cx_}_{cy_}", name=s["name"], kind="shape", parent=s.get("parent"), mask=m,
                           colour=col))
        removed |= {L["id"] for L in cand if in_boxes(L, s["boxes"])}
    texts = []
    for t in dec.get("text", []):
        removed |= {L["id"] for L in cand if in_boxes(L, t["boxes"])}
    lines = [L for L in cand if L["id"] not in removed]
    # the silhouette: paper regions inside the outline, and its own ink
    pap = (1 - d.ink).astype(np.uint8)
    n, lab, stt, _ = cv2.connectedComponentsWithStats(pap, connectivity=4)
    under = np.zeros((H, W), np.uint8)
    for i in range(1, n):
        a = stt[i, cv2.CC_STAT_AREA]
        if a < 8 * S * S:
            continue
        reg = lab == i
        if (reg & (mask > 0)).sum() >= 0.6 * a:
            under[reg] = 1
    under = cv2.dilate(under, np.ones((5, 5), np.uint8), iterations=2) & (under | d.ink) & mask
    sil = cv2.morphologyEx((under | (d.ink & mask)).astype(np.uint8), cv2.MORPH_CLOSE, np.ones((9, 9), np.uint8))
    # solid dark masses
    blob = (d.blob & mask).astype(np.uint8)
    dark = np.zeros((H, W), np.uint8)
    if blob.any():
        for l in separate_colors(d.up, 0, mask=blob, merge=14, blend=8):
            if max(l.color) > 70:
                continue
            reg = cv2.morphologyEx((l.mask & blob).astype(np.uint8), cv2.MORPH_CLOSE, np.ones((3, 3), np.uint8))
            if reg.sum() >= 4 * S * S:
                dark |= reg
    linem = np.zeros((H, W), np.uint8)
    for L in lines:
        linem |= stroke_mask((H, W), L["curves"], L["w"])
    shape_all = np.zeros((H, W), np.uint8)
    for s in shapes:
        shape_all |= s["mask"]
    # divide the silhouette by the lines' centres (and solid masses, and shapes) into areas
    cut = dark | shape_all
    for L in lines:
        cut |= stroke_mask((H, W), L["curves"], 0, thick=0.5)
    for wall in dec.get("walls", []):                  # agent's own dividing lines
        q = np.round(np.asarray(wall, float) * S).astype(np.int32)
        cv2.polylines(cut, [q], False, 1, 2)
    faces = (sil & (1 - cut)).astype(np.uint8)
    n, lab, stt, _ = cv2.connectedComponentsWithStats(faces, connectivity=4)
    for wall in dec.get("walls", []):
        wm = np.zeros((H, W), np.uint8)
        cv2.polylines(wm, [np.round(np.asarray(wall, float) * S).astype(np.int32)], False, 1, 2)
        around = set(np.unique(lab[(cv2.dilate(wm, np.ones((5, 5), np.uint8)) > 0) & (faces > 0)])) - {0}
        if len(around) <= 1:
            warnings.append(f"wall {wall} splits nothing: it must run from line to line right across "
                            f"the neck, with both ends inside the lines' ink")
        for j in around:
            if 10 * S * S <= stt[j, cv2.CC_STAT_AREA] < 40 * S * S:   # smaller is wall jitter inside ink
                ys_, xs_ = np.nonzero(lab == j)
                warnings.append(f"wall {wall} leaves a small piece ({stt[j, cv2.CC_STAT_AREA] / S / S:.0f} px) "
                                f"near ({xs_.mean() / S:.0f}, {ys_.mean() / S:.0f}) on one side: has it cut the "
                                f"tip off an area?")
    for p_ in dec.get("keep_areas", []):
        X, Y = int(p_[0] * S), int(p_[1] * S)
        j = lab[Y, X] if 0 <= Y < H and 0 <= X < W else 0
        if j == 0:
            warnings.append(f"keep_areas {p_} is on a line's centre or outside the figure, so it keeps nothing; "
                            f"move it into the paper")
        elif stt[j, cv2.CC_STAT_AREA] < 1.5 * S * S:
            warnings.append(f"keep_areas {p_}: that region is {stt[j, cv2.CC_STAT_AREA] / S / S:.1f} px, "
                            f"below the 1.5 px the tool can keep")
    reach = int(np.ceil((max([L["w"] for L in lines] + [2.0]) / 2 + 0.75) * S))
    ink_bgr = bgr_of(INK)
    up = d.up.astype(np.float32)
    areas = []
    for i in range(1, n):
        if stt[i, cv2.CC_STAT_AREA] < 1.5 * S * S:
            continue
        f = (lab == i).astype(np.uint8)
        core = cv2.erode(f, np.ones((3, 3), np.uint8), iterations=S)
        c = np.median(d.up[(core if core.any() else f) > 0], axis=0)
        inkfrac = float(d.half[f > 0].mean())
        forced = any(f[int(p[1] * S), int(p[0] * S)] for p in dec.get("keep_areas", [])
                     if 0 <= int(p[1] * S) < H and 0 <= int(p[0] * S) < W)
        if forced:  # the agent says this is an area, so take its colour from its lightest pixels
            light = d.up[(f > 0) & (d.inkd < 0.35)]
            if len(light):
                c = np.median(light, axis=0)
        if inkfrac > 0.5 and float(c.max() - c.min()) < 40 and not forced:
            continue                                     # ink: the silhouette shows here
        # grow under the lines that bound it, but never into a neighbouring area
        grown = cv2.dilate(f, cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (2 * reach + 1,) * 2)) & sil \
            & ((lab == i) | (lab == 0)).astype(np.uint8)
        near = np.linalg.norm(up - c.astype(np.float32), axis=2) < np.linalg.norm(up - ink_bgr, axis=2)
        m = cv2.morphologyEx((grown & near).astype(np.uint8), cv2.MORPH_CLOSE, np.ones((3, 3), np.uint8)) & grown
        dt = cv2.distanceTransform(f, cv2.DIST_L2, 5)
        yy, xx = np.unravel_index(int(np.argmax(dt)), dt.shape)
        areas.append(dict(id=f"A{xx // S}_{yy // S}", name="", kind="area", mask=m, region=f, colour=hexof(c), parent="her",
                          seed=[float(xx) / S, float(yy) / S]))
    for name, at in dec.get("areas", {}).items():
        pts = [at] if isinstance(at[0], (int, float)) else at
        hit = []
        for pt in pts:
            X, Y = int(pt[0] * S), int(pt[1] * S)
            for a in areas:
                if a["mask"][Y, X] or outline_of(a["mask"])[Y, X]:
                    if a not in hit:
                        hit.append(a)
                    break
            else:
                warnings.append(f"no area at {pt} for '{name}'")
        if hit and hit[0]["name"] and hit[0]["name"] != name:
            warnings.append(f"'{name}' and '{hit[0]['name']}' name the same area ({hit[0]['id']}); it keeps "
                            f"'{name}'. If they are two things, the area is merged: wall it first")
        if hit:                                        # several points: one area made of all of them
            first = hit[0]
            for a in hit[1:]:
                first["mask"] = first["mask"] | a["mask"]
                first["region"] = first["region"] | a["region"]
                areas.remove(a)
            first["name"] = name
            first["joined"] = len(hit) > 1             # made of several parts on purpose
            first["points"] = pts
    areas = [a for a in areas if a["id"] not in drop]
    named = {a["name"]: a for a in areas if a["name"]}
    for p_ in dec.get("keep_areas", []):
        X, Y = int(p_[0] * S), int(p_[1] * S)
        if not any(a["mask"][Y, X] for a in areas) and not any(w.startswith(f"keep_areas {p_}") for w in warnings):
            warnings.append(f"keep_areas {p_} kept nothing: no area is drawn there (too small, or the tool "
                            f"judged it ink); note it in the review")
    disc = cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (int(float(os.environ.get("NECK", "3.5")) * S),) * 2)
    for a in areas:
        tb_ = box_mask((H, W), [b for t in dec.get("text", []) for b in t["boxes"]])
        op = cv2.morphologyEx((a["mask"] & (1 - tb_)).astype(np.uint8), cv2.MORPH_OPEN, disc)   # letters cut paper into bits
        n2, lab2, st2, _ = cv2.connectedComponentsWithStats(op, connectivity=4)
        big = [j for j in range(1, n2) if st2[j, cv2.CC_STAT_AREA] >= 15 * S * S]
        named_parts = {lab2[int(p[1] * S), int(p[0] * S)] for p in a.get("points", [])} & set(big)
        if len(big) >= 2 and len(named_parts) < len(big):   # a part with none of its points: merged
            # where each part joins the rest: the narrowest point on the shortest path between
            # them inside the area, found at source scale
            def shrink(m_):
                return (cv2.resize(m_.astype(np.float32), (W // S, H // S), interpolation=cv2.INTER_AREA) > 0
                        ).astype(np.uint8)
            small = shrink(a["mask"] | a["region"])
            width = cv2.distanceTransform(small, cv2.DIST_L2, 5)

            def geodesic(seed):
                dist = np.full(small.shape, 1e9)
                cur = seed & small
                dist[cur > 0] = 0
                for step in range(1, 600):
                    nxt = cv2.dilate(cur, np.ones((3, 3), np.uint8)) & small
                    new_px = (nxt > 0) & (dist >= 1e9)
                    if not new_px.any():
                        break
                    dist[new_px] = step
                    cur = nxt
                return dist
            parts = [shrink(lab2 == j_) for j_ in big]
            geo = [geodesic(p_) for p_ in parts]
            necks = []
            for k1 in range(len(big)):
                for k2 in range(k1 + 1, len(big)):
                    g = geo[k1] + geo[k2]
                    others = sum(parts)
                    ok = (small > 0) & (others == 0)
                    if not (g[ok] < 1e9).any():
                        continue
                    on_path = (g <= g[ok].min() + 1) & ok
                    # a pair joined only through a third part has no neck of its own
                    if (g[ok].min() > min(geo[k1][parts[k2] > 0].min(), 1e9) + 2):
                        continue
                    cand = np.where(on_path, width, 1e9)
                    yy, xx = np.unravel_index(int(np.argmin(cand)), cand.shape)
                    necks.append((int(g[ok].min()), xx, yy, on_path))
            necks.sort(key=lambda t: t[:3])        # the paths themselves are arrays: never compare them
            keep = necks[:len(big) - 1] or [(0, *[int(v) for v in np.argwhere(small).mean(axis=0)[::-1]])]
            where = " and ".join(f"({k_[1]}, {k_[2]})" for k_ in keep)
            # a picture: the source faded, the area's parts in colour, the joining paths in red
            k3 = 3
            pic = (cv2.resize(d.src, (d.w * k3, d.h * k3), interpolation=cv2.INTER_CUBIC) * 0.45 + 140).astype(np.uint8)
            for c_, p_ in zip([(80, 200, 80), (200, 140, 60), (60, 160, 220), (160, 80, 200)], parts):
                pm = cv2.resize(p_, (d.w * k3, d.h * k3), interpolation=cv2.INTER_NEAREST) > 0
                pic[pm] = (0.5 * pic[pm] + 0.5 * np.array(c_)).astype(np.uint8)
            for k_ in keep:
                if len(k_) > 3:
                    pm = cv2.resize(k_[3].astype(np.uint8), (d.w * k3, d.h * k3), interpolation=cv2.INTER_NEAREST) > 0
                    pic[pm] = (0, 0, 230)
            ys_, xs_ = np.nonzero(cv2.resize(small, (d.w * k3, d.h * k3), interpolation=cv2.INTER_NEAREST))
            y0_, y1_ = max(0, ys_.min() - 30), ys_.max() + 30
            x0_, x1_ = max(0, xs_.min() - 30), xs_.max() + 30
            crop = np.ascontiguousarray(pic[y0_:y1_, x0_:x1_])
            for x in range((x0_ // k3) // 10 * 10 + 10, x1_ // k3, 10):
                cv2.line(crop, ((x * k3) - x0_, 0), ((x * k3) - x0_, 8), (200, 0, 200), 1)
                cv2.putText(crop, str(x), ((x * k3) - x0_ + 2, 18), 0, 0.33, (200, 0, 200), 1)
            for y in range((y0_ // k3) // 10 * 10 + 10, y1_ // k3, 10):
                cv2.line(crop, (0, (y * k3) - y0_), (8, (y * k3) - y0_), (200, 0, 200), 1)
                cv2.putText(crop, str(y), (10, (y * k3) - y0_ + 4), 0, 0.33, (200, 0, 200), 1)
            cv2.imwrite(os.path.join(work, f"merged-{a['id']}.png"), crop)
            warnings.append(f"area {a['id']}{' ' + a['name'] if a['name'] else ''} looks like {len(big)} regions "
                            f"joined through narrow necks near {where} (merged-{a['id']}.png marks the parts in colour and "
                            f"the paths that join them in red); if they are separate in the drawing, put a wall "
                            f"across each red path where it passes between two lines")
    # leftover ink nothing covers (pupils, marks) becomes small shapes
    cov = dark | shape_all | linem
    for a in areas:
        if float(d.half[a["mask"] > 0].mean() if a["mask"].any() else 0) > 0.5:
            cov |= a["mask"]                           # a coloured area (the shirt) covers its own ink
    tbox = box_mask((H, W), [b for t in dec.get("text", []) for b in t["boxes"]])
    left = (d.half & mask & (1 - tbox) & (1 - cv2.dilate(cov, np.ones((3, 3), np.uint8)))).astype(np.uint8)
    left = cv2.morphologyEx(left, cv2.MORPH_OPEN, np.ones((5, 5), np.uint8))
    n, lab, stt, _ = cv2.connectedComponentsWithStats(left, connectivity=8)
    extras = []
    for i in range(1, n):
        if stt[i, cv2.CC_STAT_AREA] < 2 * S * S:
            continue
        reg = cv2.dilate((lab == i).astype(np.uint8), np.ones((3, 3), np.uint8)) & d.half
        cy, cx = [int(v) for v in np.argwhere(reg).mean(axis=0) / S]
        extras.append(dict(id=f"X{cx}_{cy}", name="leftover ink", kind="shape", parent=None, mask=reg,
                           colour=hexof(np.median(d.up[reg > 0], axis=0))))
    # parents: a shape's named parent; a line or leftover inside a named area belongs to it
    for s in shapes:
        if s["parent"] and s["parent"] not in named:
            warnings.append(f"shape '{s['name']}' names parent '{s['parent']}', which no area is called")
        elif s["parent"]:
            near = cv2.dilate(outline_of(named[s["parent"]]["mask"]), np.ones((3, 3), np.uint8), iterations=4 * S)
            cy, cx = [int(v) for v in np.argwhere(s["mask"]).mean(axis=0)]
            if not near[cy, cx]:
                warnings.append(f"shape '{s['name']}' is centred at ({cx / S:.0f}, {cy / S:.0f}), more than 4 px "
                                f"from its parent '{s['parent']}': is that the right parent?")
    extras = [e for e in extras if e["id"] not in drop]
    for e in extras:
        for nm, a in named.items():
            if (e["mask"] & outline_of(a["mask"])).sum() > 0.8 * e["mask"].sum():
                e["parent"] = nm
    shapes = [s for s in shapes if s["id"] not in drop]
    line_nodes = []
    for L in lines:
        lm = stroke_mask((H, W), L["curves"], L["w"])
        par = None
        for nm, a in named.items():
            reachm = cv2.dilate(a["mask"], np.ones((3, 3), np.uint8), iterations=3 * S)
            if (lm & reachm).sum() > 0.8 * lm.sum():
                par = nm
        par = dec.get("line_parent", {}).get(L["id"], par)
        sty = dec.get("line_style", {}).get(L["id"], {})
        if sty:
            L = dict(L, w=float(sty.get("width", L["w"])), col=sty.get("colour", L["col"]))
        line_nodes.append(dict(id=L["id"], name="", kind="line", parent=par, curves=L["curves"],
                               w=L["w"], colour=L["col"], mask=lm))
    # lines that run on top of each other: centrelines within 1 px for 2.5 px or more
    flat = {L["id"]: flatten_path(L["curves"], 0.3) for L in line_nodes}
    for i1, A in enumerate(line_nodes):
        for B in line_nodes[i1 + 1:]:
            pa, pb = flat[A["id"]], flat[B["id"]]
            if len(pa) < 2 or len(pb) < 2:
                continue
            if (pa.min(0) > pb.max(0) + 2).any() or (pb.min(0) > pa.max(0) + 2).any():
                continue
            short, other, ps, po = (A, B, pa, pb) if length(A["curves"]) <= length(B["curves"]) else (B, A, pb, pa)
            near = np.min(np.linalg.norm(ps[:, None] - po[None], axis=2), axis=1) < 1.0
            shared = near.mean() * length(short["curves"])
            ok_ids = set(dec.get("keep_lines", []))
            if shared >= 2.5 and near.mean() >= 0.25 and short["id"] not in ok_ids:
                warnings.append(f"{short['id']} runs on top of {other['id']} for {shared:.0f} px "
                                f"({near.mean():.0%} of it): one line drawn twice, or a fragment? drop it, "
                                f"unless it carries the other into a junction")
    # draw from the outside in
    els, elements = [], []

    def emit_fill(node, m):
        loops = d._fit_region(m.astype(np.uint8), 0.35)
        if not loops:
            return
        els.append(("fill", d_loops(loops), node["colour"]))
        elements.append(dict(id=node["id"], name=node.get("name", ""), kind=node["kind"],
                             parent=node.get("parent"), colour=node["colour"], box=bbox(m), loops=loops))
    # the silhouette is ink: where the source is plainly paper and nothing else is
    # drawn (a strip too thin to be an area), it has a hole
    pap_col = np.median(d.up.reshape(-1, 3), axis=0)
    light = (np.abs(d.up.astype(np.int32) - pap_col).max(axis=2) < 45)
    cover = np.zeros((H, W), np.uint8)
    for a_ in areas:
        cover |= a_["mask"].astype(np.uint8)
    for s_ in shapes + extras:
        cover |= s_["mask"].astype(np.uint8)
    holes = (sil > 0) & light & (cover == 0) & (cv2.dilate(linem, np.ones((3, 3), np.uint8)) == 0)
    holes = cv2.morphologyEx(holes.astype(np.uint8), cv2.MORPH_OPEN, np.ones((2, 2), np.uint8))
    sil_drawn = (sil & (1 - holes)).astype(np.uint8)
    emit_fill(dict(id="her", name="her", kind="area", parent=None, colour=INK), sil_drawn)
    for a in areas:
        kids = [s for s in shapes + extras if s.get("parent") == a["name"] and a["name"]]
        m = a["mask"] & sil
        emit_fill(a, outline_of(m) & sil if kids else m)
        clip = outline_of(m)
        for s in kids:
            emit_fill(s, s["mask"] & sil)      # belongs to the parent, but keeps its own outline
        for L in line_nodes:
            if a["name"] and L["parent"] == a["name"]:
                els.append(("stroke", d_of(L["curves"]), L["colour"], L["w"]))
                elements.append(dict(id=L["id"], name="", kind="line", parent=a["name"], colour=L["colour"],
                                     box=bbox(L["mask"]), curves=L["curves"], w=L["w"]))
    for s in shapes + extras:
        if not s.get("parent") or s["parent"] not in named:
            emit_fill(s, s["mask"] & sil)
    for L in line_nodes:
        if L["parent"] is None:
            els.append(("stroke", d_of(L["curves"]), L["colour"], L["w"]))
            elements.append(dict(id=L["id"], name="", kind="line", parent="her", colour=L["colour"],
                                 box=bbox(L["mask"]), curves=L["curves"], w=L["w"]))
    # paths drawn by connecting the dots: they replace what they name
    gone_ids = set()
    for spec in dec.get("paths", []):
        gone_ids |= set(spec.get("replaces", []))
    if gone_ids:
        everything = "*" in gone_ids
        if everything:
            warnings.clear()             # they were about the trace, which is gone
        keep = [i for i, e in enumerate(elements) if not (everything or e["id"] in gone_ids)]
        unknown = gone_ids - {"*"} - {e["id"] for e in elements}
        if unknown:
            warnings.append(f"paths replace {', '.join(sorted(unknown))}, which the trace does not have")
        elements = [elements[i] for i in keep]
        els = []
        for e in elements:
            tup = lambda cs: [[tuple(q) for q in c] for c in cs]
            if "loops" in e:
                els.append(("text", d_loops([tup(l) for l in e["loops"]]), e["colour"], e["name"])
                           if e["kind"] == "text" else ("fill", d_loops([tup(l) for l in e["loops"]]), e["colour"]))
            else:
                els.append(("stroke", d_of(tup(e["curves"])), e["colour"], e["w"]))
    for k_, spec in enumerate(dec.get("paths", [])):
        tup = lambda cs: [[tuple(q) for q in c] for c in cs]
        for e in _path_elements(d, spec, k_, warnings):
            elements.append(e)
            if "loops" in e:
                els.append(("fill", d_loops([tup(l) for l in e["loops"]]), e["colour"]))
            else:
                els.append(("stroke", d_of(tup(e["curves"]), e["path"]["closed"]), e["colour"], e["w"]))
    for k_, t in enumerate(dec.get("text", [])):
        for e in _text_block(d, t, k_, warnings, sil):
            if e["kind"] == "ground":
                els.append(("fill", d_loops(e["loops"]), e["colour"]))
            else:
                els.append(("text", d_loops(e["loops"]), e["colour"], t.get("text", "")))
            elements.append(e)
    open(os.path.join(work, "out.svg"), "w").write(svg_of(els, d.w, d.h))
    json.dump(elements, open(os.path.join(work, "elements.json"), "w"))
    tree = {}
    for e in elements:
        tree.setdefault(e["parent"] or "scene", []).append(f'{e["id"]}{" " + e["name"] if e["name"] else ""}')
    print("build:", len(elements), "elements")
    for p, ch in tree.items():
        print(f"  in {p}: {len(ch)}: " + ", ".join(ch))
    for w in warnings:
        print("WARNING:", w)


# ------------------------------------------------------------------ render, views, score
def render(d, elements, k=S, bg=(241, 246, 247)):
    H, W = d.h * k, d.w * k
    img = np.full((H, W, 3), bg, np.uint8)
    for e in elements:
        col = tuple(int(v) for v in bgr_of(e["colour"]))
        if "loops" in e:
            polys = [np.round(flatten_path(l, 0.2) * k).astype(np.int32) for l in e["loops"]]
            cv2.fillPoly(img, polys, col)
        else:
            q = np.round(flatten_path(e["curves"], 0.1) * k).astype(np.int32)
            cv2.polylines(img, [q], False, col, max(1, int(round(e["w"] * k))))
    return img


def labels(work, k=3):
    d, st, dec = _load(work)
    el = json.load(open(os.path.join(work, "elements.json")))
    base = cv2.resize(d.src, None, fx=k, fy=k, interpolation=cv2.INTER_CUBIC)
    base = (base * 0.45 + 255 * 0.55).astype(np.uint8)
    for e in el:
        if e["kind"] == "line":
            q = np.round(flatten_path(e["curves"], 0.3) * k).astype(np.int32)
            cv2.polylines(base, [q], False, (200, 110, 0), 1)
            m = q[len(q) // 2]
            cv2.putText(base, e["id"], (int(m[0]) + 3, int(m[1])), 0, 0.35, (200, 110, 0), 1)
        elif e["box"] and e["id"] != "her":
            x0, y0, x1, y1 = [v * k for v in e["box"]]
            col = (0, 150, 0) if e["id"].startswith("A") else (0, 0, 220)
            cv2.rectangle(base, (int(x0), int(y0)), (int(x1), int(y1)), col, 1)
            cv2.putText(base, e["id"] + (" " + e["name"] if e["name"] else ""), (int(x0) + 2, int(y0) + 11),
                        0, 0.38, col, 1)
    for x in range(0, d.w, 10):                        # ruler: SOURCE pixels (the picture is 3x)
        cv2.line(base, (x * k, 0), (x * k, 6 if x % 50 else 12), (200, 0, 200), 1)
        if x % 50 == 0:
            cv2.putText(base, str(x), (x * k + 2, 22), 0, 0.35, (200, 0, 200), 1)
    for y in range(0, d.h, 10):
        cv2.line(base, (0, y * k), (6 if y % 50 else 12, y * k), (200, 0, 200), 1)
        if y % 50 == 0:
            cv2.putText(base, str(y), (14, y * k + 4), 0, 0.35, (200, 0, 200), 1)
    cv2.imwrite(os.path.join(work, "labels.png"), base)


def solo(work, ids, k=8):
    d, st, dec = _load(work)
    el = {e["id"]: e for e in json.load(open(os.path.join(work, "elements.json")))}
    for i in ids:
        if i not in el:
            sys.exit(f"solo: no element {i} in the last build; ids now: {', '.join(sorted(el))}")
        e = el[i]
        x0, y0, x1, y1 = e["box"]
        x0, y0 = max(0, int(x0) - 6), max(0, int(y0) - 6)
        x1, y1 = min(d.w, int(x1) + 7), min(d.h, int(y1) + 7)
        kk = max(3, min(k, int(700 / max(x1 - x0, y1 - y0))))
        src = cv2.resize(d.src[y0:y1, x0:x1], None, fx=kk, fy=kk, interpolation=cv2.INTER_CUBIC)
        faded = (src * 0.4 + 255 * 0.6).astype(np.uint8)
        over = faded.copy()
        lay = render(d, [e], k=kk, bg=(255, 0, 255))[y0 * kk:y1 * kk, x0 * kk:x1 * kk]
        drawn = np.abs(lay.astype(int) - np.array([255, 0, 255])).max(axis=2) > 0
        over[drawn] = (0.45 * over[drawn] + 0.55 * np.array([0, 0, 230])).astype(np.uint8)
        alone = np.full_like(src, 150)                  # mid grey, so paper-coloured areas show
        alone[drawn] = lay[drawn]
        gap = np.full((src.shape[0], 6, 3), 90, np.uint8)
        out = np.hstack([src, gap, over, gap, alone])
        for x in range(x0 - x0 % 5 + 5, x1, 5):          # ruler in source pixels on every panel
            for off in (0, src.shape[1] + 6, 2 * src.shape[1] + 12):
                X = off + (x - x0) * kk
                cv2.line(out, (X, out.shape[0] - (10 if x % 10 == 0 else 5)), (X, out.shape[0]), (200, 0, 200), 1)
                if x % 10 == 0 and off == 0:
                    cv2.putText(out, str(x), (X + 2, out.shape[0] - 12), 0, 0.33, (200, 0, 200), 1)
        for y in range(y0 - y0 % 5 + 5, y1, 5):
            Y = (y - y0) * kk
            cv2.line(out, (0, Y), (10 if y % 10 == 0 else 5, Y), (200, 0, 200), 1)
            if y % 10 == 0:
                cv2.putText(out, str(y), (12, Y + 4), 0, 0.33, (200, 0, 200), 1)
        cv2.putText(out, f"{i} {e['kind']} {e['name']}  source | over the source | alone", (4, 14), 0, 0.45,
                    (200, 0, 200), 1)
        cv2.imwrite(os.path.join(work, f"solo-{i}.png"), out)
    print("solo:", ", ".join(f"solo-{i}.png" for i in ids))


def score(work):
    d, st, dec = _load(work)
    el = json.load(open(os.path.join(work, "elements.json")))
    k = S
    src = cv2.resize(d.src, None, fx=k, fy=k, interpolation=cv2.INTER_CUBIC).astype(int)
    out = render(d, el, k).astype(int)
    mask = np.ones((d.h * k, d.w * k), bool)          # the whole picture: nothing left out goes unseen
    paper = np.array([241, 246, 247])
    a = np.abs(src - paper).max(axis=2)
    b = np.abs(out - paper).max(axis=2)
    miss = mask & (a > 110) & (b < 30)
    add = mask & (a < 30) & (b > 110)
    wrong = mask & (a > 110) & (b > 110) & (np.abs(src - out).max(axis=2) > 90)
    tot = {"missing": int(miss.sum() / k / k), "added": int(add.sum() / k / k), "wrong colour": int(wrong.sum() / k / k)}
    per = []
    for e in el:
        if not e["box"] or e["id"] == "her":
            continue
        x0, y0, x1, y1 = [int(v * k) for v in e["box"]]
        sl = (slice(max(0, y0 - k), y1 + k), slice(max(0, x0 - k), x1 + k))
        n = int((miss[sl].sum() + add[sl].sum() + wrong[sl].sum()) / k / k)
        side = (e["box"][2] - e["box"][0]) + (e["box"][3] - e["box"][1])
        per.append({"id": e["id"], "name": e["name"], "kind": e["kind"], "errors in its box": n,
                    "per unit of size": round(n / max(side, 1.0), 2)})
    per.sort(key=lambda r: -r["per unit of size"])
    json.dump({"whole": tot, "elements": per}, open(os.path.join(work, "score.json"), "w"), indent=1)
    vis = (src * 0.35 + 255 * 0.65).astype(np.uint8)
    vis[miss] = (0, 0, 230)
    vis[add] = (200, 0, 220)
    vis[wrong] = (0, 140, 255)
    vis = cv2.resize(vis, (d.w * 3, d.h * 3), interpolation=cv2.INTER_AREA)   # 3x, like labels.png
    cv2.imwrite(os.path.join(work, "errors.png"), vis)
    print("score:", tot)
    print("most errors for their size:", ", ".join(f'{r["id"]} {r["per unit of size"]}' for r in per[:10]))


def paint(d, elements, k=RK, bg=None, soft=None):
    """The trace at the source's size, drawn at k times and shrunk so each edge
    pixel takes the share of ink that covers it, then softened as the source's
    edges are (see `_softness`): what refine fits and diff scores."""
    bg = tuple(int(v) for v in np.median(d.src.reshape(-1, 3), axis=0)) if bg is None else bg
    big = np.full((d.h * k, d.w * k, 3), bg, np.uint8)
    for e in elements:
        _draw(big, e, k, 0, 0)
    small = cv2.resize(big, (d.w, d.h), interpolation=cv2.INTER_AREA)
    return _soften(small, d.soft if soft is None else soft)


def _soften(img, sigma):
    if not sigma:
        return img
    return cv2.GaussianBlur(img.astype(np.float32), (0, 0), sigma).astype(img.dtype) \
        if img.dtype != np.float32 else cv2.GaussianBlur(img, (0, 0), sigma)


def _softness(work, d, el):
    """How soft the source's edges are: the blur that brings the crisp trace
    closest to it. Fitting a crisp drawing to soft pixels without this favours
    wobbly, pixel-following outlines over clean ones."""
    f = os.path.join(work, "softness.json")
    if os.path.exists(f):
        return json.load(open(f))["sigma"]
    best = (1e9, 0.0)
    for sg in (0.0, 0.3, 0.45, 0.6, 0.75, 0.9, 1.1):
        best = min(best, (float(deviation(d.src, paint(d, el, soft=sg))[0].mean()), sg))
    json.dump({"sigma": best[1]}, open(f, "w"))
    return best[1]


def deviation(src, out):
    """Per pixel, how far the trace's colour is from the source's (0 to 255), and
    its sign: positive where the trace is darker."""
    s, o = src.astype(np.float32), out.astype(np.float32)
    dev = np.linalg.norm(s - o, axis=2) / np.sqrt(3)
    sign = np.sign(s.mean(axis=2) - o.mean(axis=2))
    return dev, sign


def diff(work, region=None):
    """The trace laid over the source, and their colour difference: where the trace
    is darker than the drawing (red) or lighter (blue), as strong as it is off.
    Lists the elements whose neighbourhood holds the most difference."""
    d, st, dec = _load(work)
    el = json.load(open(os.path.join(work, "elements.json")))
    d.soft = _softness(work, d, el)
    out = paint(d, el)
    dev, sign = deviation(d.src, out)
    x0, y0, x1, y1 = (0, 0, d.w, d.h) if region is None else [int(v) for v in region.split(",")]
    k = max(3, int(900 / max(x1 - x0, y1 - y0) / 3))
    crop = lambda a: cv2.resize(a[y0:y1, x0:x1], None, fx=k, fy=k, interpolation=cv2.INTER_NEAREST)
    src_, out_ = crop(d.src), crop(paint(d, el, soft=0))      # the trace as it is: crisp
    over = (src_.astype(np.float32) * 0.5 + out_.astype(np.float32) * 0.5).astype(np.uint8)
    heat = np.full_like(src_, 255)
    dv = cv2.resize(dev[y0:y1, x0:x1], None, fx=k, fy=k, interpolation=cv2.INTER_NEAREST)
    sg = cv2.resize(sign[y0:y1, x0:x1], None, fx=k, fy=k, interpolation=cv2.INTER_NEAREST)
    a = np.clip(dv / 70.0, 0, 1)[..., None]
    red, blue = np.array([40, 40, 230], np.float32), np.array([220, 120, 20], np.float32)
    col = np.where(sg[..., None] > 0, red, blue)
    grey = cv2.cvtColor(cv2.cvtColor(src_, cv2.COLOR_BGR2GRAY), cv2.COLOR_GRAY2BGR)
    faint = (grey.astype(np.float32) * 0.2 + 255 * 0.8)
    heat = (faint * (1 - a) + col * a).astype(np.uint8)
    gap = np.full((src_.shape[0], 6, 3), 90, np.uint8)
    pic = np.hstack([src_, gap, out_, gap, over, gap, heat])
    for x in range(x0 - x0 % 10 + 10, x1, 10):
        for off in range(4):
            X = off * (src_.shape[1] + 6) + (x - x0) * k
            cv2.line(pic, (X, 0), (X, 6), (200, 0, 200), 1)
            if off == 0:
                cv2.putText(pic, str(x), (X + 2, 16), 0, 0.33, (200, 0, 200), 1)
    for y in range(y0 - y0 % 10 + 10, y1, 10):
        Y = (y - y0) * k
        cv2.line(pic, (0, Y), (6, Y), (200, 0, 200), 1)
        cv2.putText(pic, str(y), (8, Y + 4), 0, 0.33, (200, 0, 200), 1)
    name = "diff.png" if region is None else f"diff-{x0}_{y0}_{x1}_{y1}.png"
    cv2.imwrite(os.path.join(work, name), pic)
    # which elements sit where the difference is
    per = []
    for e in el:
        if not e.get("box") or e["id"] == "her":
            continue
        m = np.zeros((d.h, d.w), np.uint8)
        if "loops" in e:
            for l in e["loops"]:
                cv2.polylines(m, [np.round(flatten_path(l, 0.3)).astype(np.int32)], True, 1, 3)
        else:
            cv2.polylines(m, [np.round(flatten_path(e["curves"], 0.3)).astype(np.int32)], False, 1,
                          max(3, int(e["w"]) + 3))
        per.append((float(dev[m > 0].sum() / 255), e["id"]))
    per.sort(reverse=True)
    total = float(dev.mean())
    if region is not None:
        print(f"in the region: mean colour difference {float(dev[y0:y1, x0:x1].mean()):.2f}")
    print(f"diff: mean colour difference {total:.2f} (0 is a perfect match), in {name}: "
          f"source | trace | both | difference (red: trace darker, blue: trace lighter)")
    print("most difference along:", ", ".join(f"{i} {v:.0f}" for v, i in per[:10]))
    return total


# ------------------------------------------------------------------ refine
def _params_of(e):
    """An element's points as one flat list of free points: the curves' control
    points, with each joint between two curves one point, not two."""
    paths = e["loops"] if "loops" in e else [e["curves"]]
    pts, index = [], []
    for li, path in enumerate(paths):
        closed = "loops" in e
        rows = []
        for ci, c in enumerate(path):
            row = []
            for pi in range(4):
                if pi == 0 and ci > 0:
                    row.append(rows[ci - 1][3])          # the joint with the curve before
                elif pi == 3 and closed and ci == len(path) - 1:
                    row.append(rows[0][0])               # a loop closes on its first point
                else:
                    pts.append([float(c[pi][0]), float(c[pi][1])])
                    row.append(len(pts) - 1)
            rows.append(row)
        index.append(rows)
    return np.array(pts, np.float64), index


def _set_params(e, pts, index):
    paths = [[[tuple(pts[i]) for i in row] for row in rows] for rows in index]
    if "loops" in e:
        e["loops"] = paths
    else:
        e["curves"] = paths[0]


def _draw(img, e, k, ox, oy, mask=None):
    """Draw one element at k times, its corners at 1/8 of a supersampled pixel.
    OpenCV draws a line of thickness t as t + 1 pixels wide, so t is one less
    than the width asked for: a 2 px line measures 2 px, as in a browser."""
    if e.get("gone"):
        return
    col = tuple(int(v) for v in bgr_of(e["colour"]))
    off = np.array([ox, oy], np.float64)
    fx = lambda q: np.round((q - off) * k * 8).astype(np.int32)
    if "loops" in e:
        m = np.zeros(img.shape[:2], np.uint8)
        for l in e["loops"]:
            t = np.zeros_like(m)
            cv2.fillPoly(t, [fx(flatten_path(l, 0.2))], 1, cv2.LINE_8, 3)
            m ^= t
        img[m > 0] = col
        if mask is not None:
            mask |= m
    else:
        q = fx(flatten_path(e["curves"], 0.12))
        t = max(1, int(round(e["w"] * k)) - 1)
        cv2.polylines(img, [q], False, col, t, cv2.LINE_8, 3)
        if mask is not None:
            cv2.polylines(mask, [q], False, 1, t, cv2.LINE_8, 3)


def refine(work, rounds=2, k=RK, only=None):
    """Move every element's anchor points, and each line's width, and set every
    element's colour, so that the trace's pixels come as close as they can to the
    source's: the measure is the mean colour difference of `diff`. Each point is
    judged in the window its curves cover, with everything there drawn in drawing
    order, so a fill under a line and a line over a fill count as they are seen."""
    d, st, dec = _load(work)
    path = os.path.join(work, "elements.json")
    el = json.load(open(path))
    src = d.src.astype(np.float32)
    bg = tuple(int(v) for v in np.median(d.src.reshape(-1, 3), axis=0))
    d.soft = _softness(work, d, el)
    before = float(deviation(d.src, paint(d, el))[0].mean())
    order = [i for i in range(len(el)) if el[i].get("box") and el[i]["kind"] not in ("text", "ground")
             and "pair" not in el[i]]
    if only:
        order = [i for i in order if el[i]["id"] in only]

    def window(i, x0, y0, x1, y1):
        """What is drawn under element i and over it, in the window, at k times."""
        x0, y0 = max(0, int(np.floor(x0))), max(0, int(np.floor(y0)))
        x1, y1 = min(d.w, int(np.ceil(x1)) + 1), min(d.h, int(np.ceil(y1)) + 1)
        H_, W_ = (y1 - y0) * k, (x1 - x0) * k
        below = np.full((H_, W_, 3), bg, np.uint8)
        above = np.zeros((H_, W_, 3), np.uint8)
        amask = np.zeros((H_, W_), np.uint8)
        for j, o in enumerate(el):
            b = o.get("box")
            if j == i or not b or b[2] < x0 or b[0] > x1 or b[3] < y0 or b[1] > y1:
                continue
            if j < i:
                _draw(below, o, k, x0, y0)
            else:
                _draw(above, o, k, x0, y0, amask)
        ab = amask > 0
        target = src[y0:y1, x0:x1]

        def cost(e):
            img = below.copy()
            _draw(img, e, k, x0, y0)
            img[ab] = above[ab]
            small = _soften(cv2.resize(img, (x1 - x0, y1 - y0), interpolation=cv2.INTER_AREA).astype(np.float32), d.soft)
            return float(np.linalg.norm(small - target, axis=2).sum())
        return cost, (x0, y0, x1, y1), below, ab

    moved = 0
    for rnd in range(rounds):
        for i in order:
            e = el[i]
            pad = 2 + (e.get("w", 0) or 0)
            bx0, by0, bx1, by1 = e["box"]
            small_el = (bx1 - bx0) * (by1 - by0) < 120 * 120
            # colour, and a line's width, judged over the whole element when it is small
            if small_el:
                cost, (x0, y0, x1, y1), below, ab = window(i, bx0 - pad, by0 - pad, bx1 + pad, by1 + pad)
                best = start = cost(e)
                m = np.zeros(below.shape[:2], np.uint8)
                _draw(below.copy(), e, k, x0, y0, m)
                vis = cv2.resize(((m > 0) & ~ab).astype(np.uint8), (x1 - x0, y1 - y0), interpolation=cv2.INTER_AREA)
                core = vis if e["kind"] == "line" else cv2.erode(vis, np.ones((2, 2), np.uint8))
                if core.sum() >= 3:
                    trial = dict(e, colour=hexof(np.median(d.src[y0:y1, x0:x1][core > 0], axis=0)))
                    c = cost(trial)
                    if c < best:
                        e["colour"], best = trial["colour"], c
                if e["kind"] == "line":
                    for step in (0.4, 0.2, 0.1):
                        for sgn in (1, -1):
                            while True:
                                w0 = e["w"]
                                e["w"] = max(0.4, w0 + sgn * step)
                                c = cost(e)
                                if c < best - 1e-3:
                                    best = c
                                else:
                                    e["w"] = w0
                                    break
                if best < start - 1e-3:
                    moved += 1
            # each point, in the window of the curves it moves
            pts, index = _params_of(e)
            users = {}
            for rows in index:
                for row in rows:
                    for p_ in row:
                        users.setdefault(p_, []).append(row)
            for pi in range(len(pts)):
                near_pts = np.array([pts[q] for row in users.get(pi, []) for q in row])
                if not len(near_pts):
                    continue
                lo, hi = near_pts.min(axis=0) - pad - 1, near_pts.max(axis=0) + pad + 1
                cost, _, _, _ = window(i, lo[0], lo[1], hi[0], hi[1])
                best = start = cost(e)
                for step in (0.5, 0.25, 0.12):
                    improved = True
                    while improved:
                        improved = False
                        for ax in (0, 1):
                            for sgn in (1, -1):
                                pts[pi, ax] += sgn * step
                                _set_params(e, pts, index)
                                c = cost(e)
                                if c < best - 1e-3:
                                    best, improved = c, True
                                    break
                                pts[pi, ax] -= sgn * step
                                _set_params(e, pts, index)
                if best < start - 1e-3:
                    moved += 1
            xs, ys = pts[:, 0], pts[:, 1]
            hw = (e.get("w", 0) or 0) / 2
            e["box"] = [float(xs.min() - hw), float(ys.min() - hw), float(xs.max() + hw), float(ys.max() + hw)]
    # ---- fewer points: a drawing's curves are simpler than a pixel chain. Two curves
    # become one, and a line or mark goes, when the trace drifts from the source by
    # no more than the element's tolerance in pixels along it (decisions "smooth").
    from lineart_trace.fitting import _chord_params, _solve
    smooth = dec.get("smooth", {})
    tol_of = lambda e: float(smooth.get(e["id"], smooth.get("default", 0.0)))
    INK = 300.0                     # colour difference of one pixel moved off a line's edge
    path_moves = _tune_paths(d, el, k) if any("pair" in e for e in el) else 0
    npts_before = sum(len(_params_of(e)[0]) for e in el if e.get("box") and e["kind"] != "text")

    def length(cs):
        q = flatten_path(cs, 0.3)
        return float(np.hypot(*np.diff(q, axis=0).T).sum()) if len(q) > 1 else 0.0

    def unit(v, alt):
        v = np.asarray(v, float)
        n = np.linalg.norm(v)
        if n < 1e-6:
            v, n = np.asarray(alt, float), np.linalg.norm(alt)
        return v / max(n, 1e-9)

    def merge(c1, c2):
        pts_ = np.vstack([flatten_path([c1], 0.15), flatten_path([c2], 0.15)[1:]])
        p0, p3 = np.array(c1[0], float), np.array(c2[3], float)
        t1 = unit(np.array(c1[1], float) - p0, pts_[1] - p0)
        t2 = unit(np.array(c2[2], float) - p3, pts_[-2] - p3)
        c = _solve(pts_, _chord_params(pts_), t1, t2)
        return [[float(v) for v in q] for q in c]

    def polish(e, li, ci, cost):
        pts, index = _params_of(e)
        mine = sorted(set(index[li][ci]))
        best = cost(e)
        for step in (0.5, 0.25, 0.12):
            improved = True
            while improved:
                improved = False
                for pi in mine:
                    for ax in (0, 1):
                        for sgn in (1, -1):
                            pts[pi, ax] += sgn * step
                            _set_params(e, pts, index)
                            c = cost(e)
                            if c < best - 1e-3:
                                best, improved = c, True
                                break
                            pts[pi, ax] -= sgn * step
                            _set_params(e, pts, index)
        return best

    merges = 0
    for i in order:
        e = el[i]
        tol = tol_of(e)
        if tol <= 0:
            continue
        closed = "loops" in e
        pad = 2 + (e.get("w", 0) or 0)
        tried = set()
        while True:
            paths = e["loops"] if closed else [e["curves"]]
            done_one = False
            for li, cs in enumerate(paths):
                n = len(cs)
                if n < (3 if closed else 2):
                    continue
                for ci in range(n if closed else n - 1):
                    cj = (ci + 1) % n
                    key = (li, json.dumps(cs[ci]), json.dumps(cs[cj]))
                    if key in tried:
                        continue
                    tried.add(key)
                    pts_ = np.array(cs[ci] + cs[cj], float)
                    lo, hi = pts_.min(axis=0) - pad - 1, pts_.max(axis=0) + pad + 1
                    cost, _, _, _ = window(i, lo[0], lo[1], hi[0], hi[1])
                    base = cost(e)
                    trial = json.loads(json.dumps(e))
                    tp = trial["loops"][li] if closed else trial["curves"]
                    m = merge(cs[ci], cs[cj])
                    if closed and cj == 0:           # the loop's seam: the merged curve leads
                        tp[0] = m
                        del tp[n - 1]
                        at = 0
                    else:
                        tp[ci] = m
                        del tp[cj]
                        at = ci
                    if closed:                       # keep the loop closed on its first point
                        tp[-1][3] = list(tp[0][0])
                    got = polish(trial, li, at, cost)
                    if got - base <= tol * INK * length([m]):
                        e.clear()
                        e.update(trial)
                        merges += 1
                        done_one = True
                        break
                if done_one:
                    break
            if not done_one:
                break
    # ---- lines and marks that add nothing: a line drawn twice, a stroke under ink
    gone = 0
    for i in order:
        e = el[i]
        if e["kind"] not in ("line", "shape") or tol_of(e) <= 0:
            continue
        b = e["box"]
        cost, _, _, _ = window(i, b[0] - 2, b[1] - 2, b[2] + 2, b[3] + 2)
        cs = e["curves"] if "curves" in e else e["loops"][0]
        if cost(dict(e, gone=True)) - cost(e) <= tol_of(e) * INK * length(cs) * (1 if "curves" in e else 0.5):
            e["gone"] = True
            gone += 1
    removed = [e["id"] for e in el if e.get("gone")]
    el = [e for e in el if not e.get("gone")]
    for e in el:
        if e.get("box") and e["kind"] != "text" and "pair" not in e:
            pts, _ = _params_of(e)
            hw = (e.get("w", 0) or 0) / 2
            e["box"] = [float(pts[:, 0].min() - hw), float(pts[:, 1].min() - hw),
                        float(pts[:, 0].max() + hw), float(pts[:, 1].max() + hw)]
    npts_after = sum(len(_params_of(e)[0]) for e in el if e.get("box") and e["kind"] != "text")
    print(f"simplify: {npts_before} points -> {npts_after}; {merges} pairs of curves made one; "
          f"removed {', '.join(removed) or 'nothing'}")

    after = float(deviation(d.src, paint(d, el))[0].mean())
    json.dump(el, open(path, "w"))
    _write_svg(work, d, el)
    print(f"refine: mean colour difference {before:.2f} -> {after:.2f} ({100 * (1 - after / before):.0f}% less); "
          f"{moved} trace points and settings moved, {path_moves} path settings moved")
    return before, after


def _write_svg(work, d, el):
    tup = lambda cs: [[tuple(p) for p in c] for c in cs]
    els = []
    for e in el:
        if "loops" in e:
            dd = d_loops([tup(l) for l in e["loops"]])
            els.append(("text", dd, e["colour"], e["name"]) if e["kind"] == "text" else ("fill", dd, e["colour"]))
        else:
            els.append(("stroke", d_of(tup(e["curves"]), bool(e.get("path", {}).get("closed"))), e["colour"], e["w"]))
    open(os.path.join(work, "out.svg"), "w").write(svg_of(els, d.w, d.h))


def measure(work, region):
    """Where lines cross a thin strip, in the coordinates anchors use (a pixel at
    column i spans x = i to i + 1, so a line whose darkest pixel is column i is
    centred near i + 0.5). A strip wider than tall is read row by row along x;
    a taller one column by column along y. For each, every run of ink: its
    centre, weighted by how dark each pixel is, and its width."""
    d, st, dec = _load(work)
    x0, y0, x1, y1 = [int(v) for v in region.split(",")]
    paper = np.median(d.src.reshape(-1, 3), axis=0).astype(np.float32)
    ink = np.abs(d.src.astype(np.float32) - paper).max(axis=2) / 255.0
    along_x = (x1 - x0) >= (y1 - y0)
    for c in (range(y0, y1) if along_x else range(x0, x1)):
        prof = ink[c, x0:x1] if along_x else ink[y0:y1, c]
        start = x0 if along_x else y0
        runs, i = [], 0
        while i < len(prof):
            if prof[i] > 0.25:
                j = i
                while j < len(prof) and prof[j] > 0.25:
                    j += 1
                lo, hi = max(0, i - 1), min(len(prof), j + 1)
                wgt = prof[lo:hi]
                pos = np.arange(lo, hi) + start + 0.5
                runs.append(f"{float((pos * wgt).sum() / wgt.sum()):.2f} (width {float(wgt.sum()):.1f})")
                i = j
            else:
                i += 1
        print(f"{'y' if along_x else 'x'} {c + 0.5}: " + (", ".join(runs) or "no ink"))


def look(work, region, k=None):
    d, st, dec = _load(work)
    el = json.load(open(os.path.join(work, "elements.json")))
    x0, y0, x1, y1 = [int(v) for v in region.split(",")]
    k = k or max(3, int(600 / max(x1 - x0, y1 - y0)))
    src = cv2.resize(d.src[y0:y1, x0:x1], None, fx=k, fy=k, interpolation=cv2.INTER_CUBIC)
    out = render(d, el, k)[y0 * k:y1 * k, x0 * k:x1 * k]
    panels = []
    for im in (src, out):
        im = im.copy()
        for x in range(x0 - x0 % 5 + 5, x1, 5):
            cv2.line(im, ((x - x0) * k, 0), ((x - x0) * k, im.shape[0]), (255, 170, 170) if x % 10 else (230, 90, 90), 1)
            if x % 10 == 0:
                cv2.putText(im, str(x), ((x - x0) * k + 2, 10), 0, 0.3, (200, 0, 200), 1)
        for y in range(y0 - y0 % 5 + 5, y1, 5):
            cv2.line(im, (0, (y - y0) * k), (im.shape[1], (y - y0) * k), (255, 170, 170) if y % 10 else (230, 90, 90), 1)
            if y % 10 == 0:
                cv2.putText(im, str(y), (2, (y - y0) * k + 10), 0, 0.3, (200, 0, 200), 1)
        panels.append(im)
    name = f"look-{x0}_{y0}_{x1}_{y1}.png"
    cv2.imwrite(os.path.join(work, name), np.hstack([panels[0], np.full((src.shape[0], 6, 3), 90, np.uint8), panels[1]]))
    print(f"look: {name} (source | trace)")


if __name__ == "__main__":
    cmd = sys.argv[1]
    if cmd == "prepare":
        prepare(sys.argv[2], sys.argv[3])
    elif cmd == "build":
        build(sys.argv[2])
        labels(sys.argv[2])
    elif cmd == "solo":
        solo(sys.argv[2], sys.argv[3:])
    elif cmd == "score":
        score(sys.argv[2])
    elif cmd == "look":
        look(sys.argv[2], sys.argv[3])
    elif cmd == "measure":
        measure(sys.argv[2], sys.argv[3])
    elif cmd == "refine":
        refine(sys.argv[2], only=set(sys.argv[3:]) or None)
    elif cmd == "diff":
        diff(sys.argv[2], sys.argv[3] if len(sys.argv) > 3 else None)
    else:
        raise SystemExit(__doc__)
