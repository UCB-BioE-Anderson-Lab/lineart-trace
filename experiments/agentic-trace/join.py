"""Joins and line ends, on top of agent.py's chains.

join_chains : chains whose ends meet are joined into one path where the line
              carries straight on through the meeting (turning less than
              `turn` degrees); a break with only two ends always joins
profile     : the line's width along its length, read from the half-ink
              distance transform, smoothed
outline     : a line drawn as a filled shape, its centreline offset by half
              the width on each side and closed with round ends, so it
              thickens and tapers as the source does
"""
import sys

import cv2
import numpy as np

sys.path.insert(0, ".")
from agent import S, Drawing, d_of, d_loops, inside  # noqa: E402
from lineart_trace.fitting import fit_curve  # noqa: E402


def _dir(p, end, k=8):
    """Unit direction pointing out of the chain at `end` (0 start, 1 end), in scene px."""
    q = p if end == 1 else p[::-1]
    a = q[max(0, len(q) - 1 - k)]
    b = q[-1]
    v = b - a
    return v / max(np.hypot(*v), 1e-9)


def join_chains(chains, reach=2.0, turn=40.0):
    paths = [c["pts"].copy() for c in chains]
    alive = [True] * len(paths)
    changed = True
    joins = 0
    while changed:
        changed = False
        ends = [(i, e, paths[i][0 if e == 0 else -1]) for i in range(len(paths)) if alive[i] for e in (0, 1)]
        # group ends into meetings
        used = set()
        for a in range(len(ends)):
            if a in used:
                continue
            grp = [b for b in range(len(ends)) if b not in used
                   and np.hypot(*(ends[b][2] - ends[a][2])) <= reach]
            if len(grp) < 2:
                continue
            best, pair = 180.0, None
            for x in range(len(grp)):
                for y in range(x + 1, len(grp)):
                    i, ei, _ = ends[grp[x]]
                    j, ej, _ = ends[grp[y]]
                    if i == j:
                        continue
                    u, v = _dir(paths[i], ei), _dir(paths[j], ej)
                    ang = np.degrees(np.arccos(np.clip(-(u @ v), -1, 1)))   # 0 = straight on
                    if ang < best:
                        best, pair = ang, (grp[x], grp[y])
            if pair is None or (best > turn and len(grp) > 2):
                used.update(grp)
                continue
            (i, ei, _), (j, ej, _) = ends[pair[0]], ends[pair[1]]
            pi = paths[i] if ei == 1 else paths[i][::-1]
            pj = paths[j] if ej == 0 else paths[j][::-1]
            paths[i] = np.vstack([pi, pj])
            alive[j] = False
            joins += 1
            changed = True
            break
    return [p for p, a in zip(paths, alive) if a], joins


def profile(d, pts):
    xs = np.clip((pts[:, 0] * S).astype(int), 0, d.dt.shape[1] - 1)
    ys = np.clip((pts[:, 1] * S).astype(int), 0, d.dt.shape[0] - 1)
    # the distance transform on the centreline is the half width (in S px)
    w = 2 * d.dt[ys, xs] / S
    k = 7
    pad = np.pad(w, k, mode="edge")
    w = np.array([np.median(pad[i:i + 2 * k + 1]) for i in range(len(w))])
    w = np.convolve(np.pad(w, 4, mode="edge"), np.ones(9) / 9, mode="valid")
    return np.maximum(w, 0.6)


def _resample(p, step=0.5):
    seg = np.hypot(*np.diff(p, axis=0).T)
    s = np.concatenate([[0], np.cumsum(seg)])
    t = np.arange(0, s[-1] + 1e-9, step)
    return np.stack([np.interp(t, s, p[:, 0]), np.interp(t, s, p[:, 1])], 1)


def outline(d, pts, error=0.3):
    p = _resample(pts)
    if len(p) < 4:
        return None
    # smooth the centreline a little before offsetting
    k = 5
    sm = np.stack([np.convolve(np.pad(p[:, i], k, mode="edge"), np.ones(2 * k + 1) / (2 * k + 1), "valid")
                   for i in range(2)], 1)
    sm[0], sm[-1] = p[0], p[-1]
    w = profile(d, sm)
    t = np.gradient(sm, axis=0)
    t /= np.maximum(np.linalg.norm(t, axis=1, keepdims=True), 1e-9)
    n = np.stack([-t[:, 1], t[:, 0]], 1)
    L = sm + n * (w / 2)[:, None]
    R = sm - n * (w / 2)[:, None]

    def cap(c, r, a0):
        ang = a0 + np.linspace(0, np.pi, 10)[1:-1]
        return c + r * np.stack([np.cos(ang), np.sin(ang)], 1)
    a_end = np.arctan2(n[-1, 1], n[-1, 0])
    a_start = np.arctan2(-n[0, 1], -n[0, 0])
    ring = np.vstack([L, cap(sm[-1], w[-1] / 2, a_end - np.pi), R[::-1],
                      cap(sm[0], w[0] / 2, a_start - np.pi)])
    fit = fit_curve(ring * S, error * S, closed=True, corner_angle=0, smooth=0)
    return [[tuple(np.asarray(q) / S) for q in cu] for cu in fit] if fit else None


def build(d, poly, mode, error=0.35):
    """The scientist as before, but her lines joined, and drawn as `stroke`
    (constant width, butt-free round caps) or as `profile` outlines."""
    from agent import build_object
    els, _ = build_object(d, poly, error=error)
    els = [e for e in els if e[0] == "fill"]
    mine = [c for c in d.chains if inside(poly, c["pts"]).mean() >= 0.7]
    paths, joins = join_chains(mine)
    for p in paths:
        col = np.median(d.src[np.clip(p[:, 1].astype(int), 0, d.h - 1),
                               np.clip(p[:, 0].astype(int), 0, d.w - 1)], axis=0)
        hexc = "#%02x%02x%02x" % tuple(int(v) for v in col[::-1])
        if mode == "stroke":
            fit = fit_curve(p * S, 0.8 * S, closed=False, corner_angle=60, smooth=7)
            if fit:
                w = float(np.median(profile(d, p)))
                els.append(("stroke", d_of([[tuple(np.asarray(q) / S) for q in cu] for cu in fit]), hexc, w))
        else:
            o = outline(d, p)
            if o:
                els.append(("fill", d_of(o, True), hexc))
    return els, {"chains": len(mine), "joined into": len(paths), "joins": joins}


if __name__ == "__main__":
    from agent import svg_of
    from build_sci import poly
    d = Drawing("scene.png")
    import re
    for mode in ("stroke", "profile"):
        els, n = build(d, poly, mode)
        s = svg_of(els, d.w, d.h)
        open(f"out/joined-{mode}.svg", "w").write(s)
        print(mode, n, "segments", len(re.findall("C", s)), "bytes", len(s))


# ------------------------------------------------------------------ corners
def rdp(p, eps):
    if len(p) < 3:
        return [0, len(p) - 1]
    a, b = p[0], p[-1]
    ab = b - a
    L = np.hypot(*ab)
    if L < 1e-9:
        d = np.hypot(*(p - a).T)
    else:
        d = np.abs(ab[0] * (p[:, 1] - a[1]) - ab[1] * (p[:, 0] - a[0])) / L
    i = int(np.argmax(d))
    if d[i] <= eps:
        return [0, len(p) - 1]
    left = rdp(p[:i + 1], eps)
    right = rdp(p[i:], eps)
    return left[:-1] + [i + r for r in right]


def corners(p, eps=0.9, turn=35.0, closed=False):
    """Indices where the line turns sharply: vertices of a simplified polyline
    whose turn exceeds `turn` degrees."""
    v = rdp(p, eps)
    out = []
    for k in range(1, len(v) - 1):
        a, b, c = p[v[k - 1]], p[v[k]], p[v[k + 1]]
        u, w = b - a, c - b
        if np.hypot(*u) < 1.5 or np.hypot(*w) < 1.5:
            continue
        ang = np.degrees(np.arccos(np.clip(u @ w / (np.hypot(*u) * np.hypot(*w)), -1, 1)))
        if ang > turn:
            out.append(v[k])
    return out


def _line(q):
    c = q.mean(axis=0)
    _, _, vt = np.linalg.svd(q - c)
    return c, vt[0]


def sharpen(p, cs, k0=8, k1=36):
    """Move each corner to where straight runs either side of it meet, cutting
    away the rounded stretch the thinning left; returns the path, new corner indices."""
    out, idx, last = [], [], 0
    for c in cs:
        a0, a1 = max(last, c - k1), c - k0
        b0, b1 = c + k0, min(len(p), c + k1)
        if a1 - a0 < 6 or b1 - b0 < 6:
            continue
        (ca, da), (cb, db) = _line(p[a0:a1]), _line(p[b0:b1])
        M = np.array([da, -db]).T
        if abs(np.linalg.det(M)) < 1e-3:
            continue
        t = np.linalg.solve(M, cb - ca)
        X = ca + t[0] * da
        if np.hypot(*(X - p[c])) > 3.0:
            continue
        out.append(p[last:a1])
        out.append(X[None])
        idx.append(sum(len(o) for o in out) - 1)
        last = b0
    out.append(p[last:])
    return np.vstack(out), idx


def fit_cornered(p, error=0.5):
    cs = corners(p)
    p, cs = sharpen(p, cs)
    cuts = [0] + cs + [len(p) - 1]
    curves = []
    for a, b in zip(cuts[:-1], cuts[1:]):
        seg = p[a:b + 1]
        if len(seg) < 2:
            continue
        if b - a <= 3:
            f = [(tuple(seg[0] * S), tuple(seg[0] * S), tuple(seg[-1] * S), tuple(seg[-1] * S))]
        else:
            f = fit_curve(seg * S, error * S, closed=False, corner_angle=0, smooth=3)
        curves += [[tuple(np.asarray(q) / S) for q in cu] for cu in f]
    return curves, len(cs)


def build_cornered(d, poly, error=0.35):
    from agent import build_object
    els, _ = build_object(d, poly, error=error)
    els = [e for e in els if e[0] == "fill"]
    mine = [c for c in d.chains if inside(poly, c["pts"]).mean() >= 0.7]
    paths, joins = join_chains(mine)
    nc = 0
    for p in paths:
        col = np.median(d.src[np.clip(p[:, 1].astype(int), 0, d.h - 1),
                               np.clip(p[:, 0].astype(int), 0, d.w - 1)], axis=0)
        hexc = "#%02x%02x%02x" % tuple(int(v) for v in col[::-1])
        cur, k = fit_cornered(p)
        nc += k
        if cur:
            w = float(np.median(profile(d, p)))
            els.append(("stroke", d_of(cur), hexc, w))
    return els, {"paths": len(paths), "corners": nc}
