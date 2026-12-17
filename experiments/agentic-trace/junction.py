"""Junctions as shared points. Ends of lines that meet become one node;
an end that meets the middle of another line splits that line there, so it
also ends on the node. Each junction's lines are then optimised together:
the node, their inner anchors and handles, and their widths, against the
edges of the union of their strokes (a line's edges inside another line's ink
are not edges, so lines stop competing for the same ink)."""
import sys, json, io, contextlib; sys.path.insert(0, ".")
import cv2, numpy as np
with contextlib.redirect_stdout(io.StringIO()):
    import fix
from fix import d, lines, fills, shapes, H, W, S, raster
from optim import to_vec, to_curves, kink
from agent import svg_of, d_of
from lineart_trace.raster import flatten_path

def split(c, t):
    p0, p1, p2, p3 = (np.array(x) for x in c)
    a, b, cc = p0 + t * (p1 - p0), p1 + t * (p2 - p1), p2 + t * (p3 - p2)
    ab, bc = a + t * (b - a), b + t * (cc - b); m = ab + t * (bc - ab)
    return (tuple(p0), tuple(a), tuple(ab), tuple(m)), (tuple(m), tuple(bc), tuple(cc), tuple(p3))

def bez(c, t):
    p0, p1, p2, p3 = (np.array(x) for x in c)
    return (1-t)**3*p0 + 3*(1-t)**2*t*p1 + 3*(1-t)*t**2*p2 + t**3*p3

def ends(L):
    return [np.array(L["curves"][0][0]), np.array(L["curves"][-1][3])]

def find_nodes(lines, slack=1.0):
    # 1. T meetings: an end near the middle of another line splits it
    splits = 0
    changed = True
    while changed:
        changed = False
        for A in lines:
            for e in ends(A):
                for B in lines:
                    if B is A:
                        continue
                    ts = [(k, t, bez(c, t)) for k, c in enumerate(B["curves"]) for t in np.linspace(0, 1, 25)]
                    k, t, P = min(ts, key=lambda r: np.hypot(*(r[2] - e)))
                    dist = np.hypot(*(P - e))
                    eb = ends(B)
                    if dist > B["w"] / 2 + A["w"] / 2 + slack or min(np.hypot(*(P - x)) for x in eb) < 2.5:
                        continue
                    c0, c1 = split(B["curves"][k], float(t))
                    B2 = dict(B); B2["curves"] = [c1] + B["curves"][k + 1:]; B2["tag"] = B["tag"] + "b"
                    B["curves"] = B["curves"][:k] + [c0]
                    B2["J"] = B["J"]; B2["smooth"] = [s - k - 1 for s in B["smooth"] if s > k + 1]
                    B["smooth"] = [s for s in B["smooth"] if s <= k]
                    lines.append(B2); splits += 1; changed = True
                    break
                if changed: break
            if changed: break
    # 2. cluster ends that are close
    E = [(i, j, e) for i, L in enumerate(lines) for j, e in enumerate(ends(L))]
    parent = list(range(len(E)))
    def root(a):
        while parent[a] != a: a = parent[a]
        return a
    for a in range(len(E)):
        for b in range(a + 1, len(E)):
            ia, ja, ea = E[a]; ib, jb, eb = E[b]
            if ia == ib: continue
            if np.hypot(*(ea - eb)) <= max(lines[ia]["w"], lines[ib]["w"]) / 2 + slack:
                parent[root(a)] = root(b)
    groups = {}
    for a in range(len(E)): groups.setdefault(root(a), []).append(E[a][:2])
    nodes = [g for g in groups.values() if len({i for i, _ in g}) >= 2]
    return nodes, splits

class GroupJudge:
    def __init__(self, members, pad=6):
        pts = np.vstack([flatten_path(lines[i]["curves"], 0.3) for i in members])
        lo = np.maximum(np.floor(pts.min(0) - pad).astype(int), 0)
        hi = np.minimum(np.ceil(pts.max(0) + pad).astype(int), [d.w, d.h])
        self.o = lo; self.shape = ((hi[1] - lo[1]) * S, (hi[0] - lo[0]) * S)
        y0, x0 = lo[1] * S, lo[0] * S
        half = d.half[y0:y0 + self.shape[0], x0:x0 + self.shape[1]]
        edge = half - cv2.erode(half, np.ones((3, 3), np.uint8))
        near = np.zeros_like(half)
        for i in members:
            q = ((flatten_path(lines[i]["curves"], 0.3) - lo) * S).astype(np.int32)
            cv2.polylines(near, [q], False, 1, int((lines[i]["w"] + 4) * S))
        se = (edge & near).astype(bool)
        self.dt_src = cv2.distanceTransform((~edge.astype(bool)).astype(np.uint8), cv2.DIST_L2, 5) / S
        self.ys, self.xs = np.nonzero(se)
        # ink of everything else (fills' blobs, other lines) counts as already drawn
        self.base = np.zeros(self.shape, np.uint8)
    def score(self, cw):
        m = self.base.copy()
        for curves, w in cw:
            q = np.round((flatten_path(curves, 0.1) - self.o) * S).astype(np.int32)
            cv2.polylines(m, [q], False, 1, max(1, int(round(w * S))))
        e = (m - cv2.erode(m, np.ones((3, 3), np.uint8))).astype(bool)
        if not e.any(): return 1e9
        a = self.dt_src[e].mean()
        dr = cv2.distanceTransform((~e).astype(np.uint8), cv2.DIST_L2, 5) / S
        return a + dr[self.ys, self.xs].mean()

def optimise_group(members, node_of, steps=(0.5, 0.25, 0.12), lam=0.6, rounds=6):
    """node_of: {(line, end): node index}; nodes start at the mean of their ends."""
    J = GroupJudge(members)
    nodes = {}
    for (i, j), n in node_of.items():
        nodes.setdefault(n, []).append(ends(lines[i])[j])
    N = {n: np.mean(v, axis=0) for n, v in nodes.items()}
    keys = sorted(N)
    vecs = {i: to_vec(lines[i]["curves"]) for i in members}
    ws = {i: lines[i]["w"] for i in members}
    def build(N, vecs, ws):
        out = []
        for i in members:
            v = vecs[i].copy().reshape(-1, 2)
            for j, idx, nb in ((0, 0, 1), (1, len(v) - 1, len(v) - 2)):
                if (i, j) in node_of:
                    delta = N[node_of[(i, j)]] - v[idx]
                    v[idx] += delta; v[nb] += delta
            out.append((to_curves(v.ravel()), ws[i]))
        return out
    def f(N, vecs, ws):
        cw = build(N, vecs, ws)
        pen = sum(kink(to_vec(c), lines[i]["smooth"]) for (c, _), i in zip(cw, members))
        return J.score(cw) + lam * pen
    best = f(N, vecs, ws); s0 = J.score(build(N, vecs, ws))
    for st in steps:
        for _ in range(rounds):
            imp = False
            for n in keys:
                for ax in (0, 1):
                    for sg in (1, -1):
                        T = dict(N); T[n] = N[n].copy(); T[n][ax] += sg * st
                        s = f(T, vecs, ws)
                        if s < best - 1e-5: N, best, imp = T, s, True; break
            for i in members:
                nv = len(vecs[i])
                for k in range(nv):
                    a = k // 2
                    if (a == 0 and (i, 0) in node_of) or (a == nv // 2 - 1 and (i, 1) in node_of):
                        continue
                    for sg in (1, -1):
                        v = vecs[i].copy(); v[k] += sg * st
                        T = dict(vecs); T[i] = v
                        s = f(N, T, ws)
                        if s < best - 1e-5: vecs, best, imp = T, s, True; break
                for sg in (1, -1):
                    nw = ws[i] + sg * st * 0.5
                    if nw > 0.6:
                        T = dict(ws); T[i] = nw
                        s = f(N, vecs, T)
                        if s < best - 1e-5: ws, best, imp = T, s, True; break
            if not imp: break
    cw = build(N, vecs, ws)
    for (c, w), i in zip(cw, members):
        lines[i]["curves"], lines[i]["w"] = c, w
    return J, s0, J.score(cw)

if __name__ == "__main__":
    nodes, splits = find_nodes(lines)
    # junctions whose lines share members are optimised as one group
    groups = []
    for g in nodes:
        mem = {i for i, _ in g}
        for G in groups:
            if G["mem"] & mem:
                G["mem"] |= mem; G["nodes"].append(g); break
        else:
            groups.append({"mem": set(mem), "nodes": [g]})
    print("lines", len(lines), "T splits", splits, "junctions", len(nodes), "groups", len(groups),
          "sizes", sorted(len(G["mem"]) for G in groups))
    res = []
    for G in groups:
        members = sorted(G["mem"])
        node_of = {(i, j): n for n, g in enumerate(G["nodes"]) for i, j in g}
        J, s0, s1 = optimise_group(members, node_of)
        G["J"], G["members"], G["node_of"] = J, members, node_of
        res.append((round(float(s0), 3), round(float(s1), 3), [lines[i]["tag"] for i in members]))
    for r in sorted(res, key=lambda r: -r[1])[:10]: print(r)
    json.dump([[list(map(list, c)) for c in L["curves"]] for L in lines], open("junction-lines.json", "w"))
    strokes = [("stroke", d_of(L["curves"]), L["col"], L["w"]) for L in lines]
    open("out/whole-junction.svg", "w").write(svg_of(fills + shapes + strokes, d.w, d.h))
    import pickle; pickle.dump(groups and [(G["members"], G["node_of"]) for G in groups], open("groups.pkl", "wb"))

def prune_spurs(groups):
    """In each junction, try each short line away; keep it away if the
    junction's edge distance gets no worse."""
    gone = []
    for members, node_of in groups:
        J = GroupJudge(members)
        live = list(members)
        base = J.score([(lines[i]["curves"], lines[i]["w"]) for i in live])
        for i in sorted(members, key=lambda i: len(flatten_path(lines[i]["curves"], 0.2))):
            L = lines[i]
            length = np.hypot(*np.diff(flatten_path(L["curves"], 0.2), axis=0).T).sum()
            if length > 4 * L["w"] or L["tag"] == "lid":
                continue
            rest = [k for k in live if k != i]
            s = J.score([(lines[k]["curves"], lines[k]["w"]) for k in rest])
            if s <= base + 0.02:
                live, base = rest, s; gone.append(i)
    return gone

if __name__ == "__main__":
    import pickle
    gone = prune_spurs(pickle.load(open("groups.pkl", "rb")))
    print("spurs removed:", [lines[i]["tag"] for i in gone])
    keep = [L for i, L in enumerate(lines) if i not in gone]
    strokes = [("stroke", d_of(L["curves"]), L["col"], L["w"]) for L in keep]
    open("out/whole-junction-pruned.svg", "w").write(svg_of(fills + shapes + strokes, d.w, d.h))
    pickle.dump([(L["curves"], L["w"], L["col"], L["tag"]) for L in keep], open("pruned-lines.pkl", "wb"))
