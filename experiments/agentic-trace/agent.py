"""Prototype tools for an agentic tracer: the drawing supplies geometry, the
agent supplies structure.

  chains  : the drawing's ink lines as numbered centreline chains, each with
            numbered anchors (the ends of its fitted curves), and its width
  blobs   : ink too thick to be a line (hair, a dark fill), as regions
  fill_at : the region containing a point, bounded by ink (paper side) or
            the ink region itself (ink side), fitted to curves
  compose : a path built from chains named by number, with anchor ranges and
            reversal, joined and refitted

Everything is computed at S times the scene's size and reported in scene px.
"""
import json
import sys

import cv2
import numpy as np

sys.path.insert(0, __import__("os").path.join(__import__("os").path.dirname(__import__("os").path.abspath(__file__)), "..", ".."))
from lineart_trace.fitting import fit_curve  # noqa: E402
from lineart_trace.graph import skeleton_chains  # noqa: E402
from lineart_trace.raster import flatten_path  # noqa: E402
from lineart_trace.thinning import skeletonize  # noqa: E402

S = 4


class Drawing:
    def __init__(self, path, thick=5.0):
        self.src = cv2.imread(path)
        self.h, self.w = self.src.shape[:2]
        up = cv2.resize(self.src, None, fx=S, fy=S, interpolation=cv2.INTER_CUBIC)
        self.up = up
        g = cv2.cvtColor(up, cv2.COLOR_BGR2GRAY).astype(np.float32) / 255
        self.dark = 1 - g
        # ink: anything well away from paper (blue counts as ink too)
        paper = np.median(up.reshape(-1, 3), axis=0)
        self.inkd = np.abs(up.astype(np.float32) - paper).max(axis=2) / 255
        self.ink = (self.inkd > 0.35).astype(np.uint8)
        # width is measured on the half-ink mask: where a viewer puts the edge
        self.half = (self.inkd > 0.5).astype(np.uint8)
        self.dt = cv2.distanceTransform(self.half, cv2.DIST_L2, 5)
        # blobs: ink a disc `thick` scene px across fits inside (an opening),
        # so lines leaving a blob stay lines
        k = cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (int(thick * S),) * 2)
        blob = cv2.morphologyEx(self.ink, cv2.MORPH_OPEN, k)
        # a junction of lines can hold the disc too; a blob must be big
        n, lab, st, _ = cv2.connectedComponentsWithStats(blob, connectivity=8)
        keep = np.zeros(n, bool)
        keep[1:] = st[1:, cv2.CC_STAT_AREA] >= 60 * S * S
        self.blob = keep[lab].astype(np.uint8)
        lines = self.ink & (1 - self.blob)
        skel = skeletonize(lines > 0)
        raw = skeleton_chains(skel.astype(np.uint8), prune=3 * S)
        self.chains = []
        for c in raw:
            pts = np.array([(x, y) for y, x in c], float)
            if len(pts) < 2 * S:
                continue
            w = 2 * float(np.median(self.dt[pts[:, 1].astype(int), pts[:, 0].astype(int)])) / S
            fit = fit_curve(pts, 0.6 * S, closed=False, corner_angle=60, smooth=3)
            anchors = [fit[0][0]] + [c[3] for c in fit] if fit else [pts[0], pts[-1]]
            self.chains.append({"n": len(self.chains), "pts": pts / S, "width": round(w, 2),
                                "anchors": np.array(anchors, float) / S})

    # ---------------------------------------------------------------- views
    def view(self, region, out, scale=None, only=None):
        x0, y0, x1, y1 = region
        sc = scale or max(2, int(900 / max(x1 - x0, y1 - y0)))
        base = cv2.resize(self.src[y0:y1, x0:x1], None, fx=sc, fy=sc, interpolation=cv2.INTER_CUBIC)
        base = (base.astype(np.float32) * 0.35 + 255 * 0.65).astype(np.uint8)
        rng = np.random.default_rng(3)
        for c in self.chains:
            if only is not None and c["n"] not in only:
                continue
            p = c["pts"]
            if not ((p[:, 0] > x0) & (p[:, 0] < x1) & (p[:, 1] > y0) & (p[:, 1] < y1)).any():
                continue
            col = tuple(int(v) for v in rng.integers(30, 200, 3))
            q = ((p - [x0, y0]) * sc).astype(np.int32)
            cv2.polylines(base, [q], False, col, 2, cv2.LINE_AA)
            for i, a in enumerate(c["anchors"]):
                A = tuple(((a - [x0, y0]) * sc).astype(int))
                cv2.circle(base, A, 3, (0, 0, 200), -1)
                if sc >= 4:
                    cv2.putText(base, str(i), (A[0] + 3, A[1] + 10), 0, 0.3, (0, 0, 160), 1)
            m = q[len(q) // 2]
            cv2.putText(base, str(c["n"]), (int(m[0]) + 4, int(m[1]) - 4), 0, 0.45, col, 2, cv2.LINE_AA)
        # blobs outlined
        bl = self.blob[y0 * S:y1 * S, x0 * S:x1 * S]
        cs, _ = cv2.findContours(bl, cv2.RETR_LIST, cv2.CHAIN_APPROX_NONE)
        for cc in cs:
            cv2.polylines(base, [(cc.astype(float) * sc / S).astype(np.int32)], True, (200, 120, 0), 1)
        for x in range((x0 // 10 + 1) * 10, x1, 10):
            cv2.line(base, ((x - x0) * sc, 0), ((x - x0) * sc, 8), (200, 0, 200), 1)
            if x % 20 == 0:
                cv2.putText(base, str(x), ((x - x0) * sc + 2, 18), 0, 0.33, (200, 0, 200), 1)
        for y in range((y0 // 10 + 1) * 10, y1, 10):
            cv2.line(base, (0, (y - y0) * sc), (8, (y - y0) * sc), (200, 0, 200), 1)
            if y % 20 == 0:
                cv2.putText(base, str(y), (10, (y - y0) * sc + 4), 0, 0.33, (200, 0, 200), 1)
        cv2.imwrite(out, base)

    # ---------------------------------------------------------------- fills
    def fill_at(self, x, y, side="paper", error=0.35):
        """The region containing (x, y): bounded by ink, or the ink region itself."""
        X, Y = int(x * S), int(y * S)
        m = (1 - self.ink) if side == "paper" else self.ink
        n, lab = cv2.connectedComponents(m.astype(np.uint8), connectivity=4)
        if not m[Y, X]:
            raise ValueError(f"({x}, {y}) is not {side}")
        reg = (lab == lab[Y, X]).astype(np.uint8)
        if side == "paper":
            # reach under the surrounding line to its centre, so fill meets stroke
            reg = cv2.dilate(reg, np.ones((5, 5), np.uint8), iterations=2) & (reg | self.ink)
        return self._fit_region(reg, error)

    def _fit_region(self, reg, error):
        cs, hier = cv2.findContours(reg, cv2.RETR_CCOMP, cv2.CHAIN_APPROX_NONE)
        loops = []
        for c in cs:
            if cv2.contourArea(c) < 6 * S * S:
                continue
            pts = c[:, 0, :].astype(float)
            fit = fit_curve(pts, error * S, closed=True, corner_angle=60, smooth=3)
            if fit:
                loops.append([[tuple(np.asarray(p) / S) for p in cu] for cu in fit])
        return loops

    # ---------------------------------------------------------------- compose
    def compose(self, parts, closed=False, error=0.35):
        """parts: [n | [n, a0, a1] | [x, y] point]. A range runs from anchor a0 to a1
        of chain n (a1 < a0 runs it backwards); a bare n is the whole chain, turned
        so its nearer end follows on from what came before."""
        pts = []
        for p in parts:
            if isinstance(p, dict) and "pt" in p:
                seg = np.array([p["pt"]], float)
            else:
                n, a0, a1 = (p, None, None) if isinstance(p, int) else (p[0], p[1], p[2])
                c = self.chains[n]
                q = c["pts"]
                if a0 is not None:
                    A = c["anchors"]
                    i0 = int(np.argmin(np.hypot(*(q - A[a0]).T)))
                    i1 = int(np.argmin(np.hypot(*(q - A[a1]).T)))
                    seg = q[i0:i1 + 1] if i0 <= i1 else q[i1:i0 + 1][::-1]
                else:
                    seg = q
                    if pts:
                        last = pts[-1][-1]
                        if np.hypot(*(seg[-1] - last)) < np.hypot(*(seg[0] - last)):
                            seg = seg[::-1]
            pts.append(seg)
        allp = np.vstack(pts) * S
        fit = fit_curve(allp, error * S, closed=closed, corner_angle=60, smooth=3)
        return [[tuple(np.asarray(p) / S) for p in cu] for cu in fit]


def d_of(curves, closed=False):
    s = "M%.2f %.2f" % curves[0][0]
    for c in curves:
        s += "C%.2f %.2f %.2f %.2f %.2f %.2f" % (*c[1], *c[2], *c[3])
    return s + ("Z" if closed else "")


def d_loops(loops):
    return " ".join(d_of(l, True) for l in loops)


if __name__ == "__main__":
    d = Drawing(sys.argv[1])
    print(len(d.chains), "chains; blob px", int(d.blob.sum() / S / S))
    region = [int(v) for v in sys.argv[3].split(",")]
    d.view(region, sys.argv[2])


# ------------------------------------------------------------------ build by outline
def inside(poly, pts):
    P = np.asarray(poly, np.float32).reshape(-1, 1, 2)
    return np.array([cv2.pointPolygonTest(P, (float(x), float(y)), False) >= 0 for x, y in pts])


def build_object(d, poly, error=0.35, line_error=0.35, line_smooth=3):
    """Everything of the drawing inside a rough outline the agent gives:
    paper regions as paper fills, blobs as fills in their own colour, lines as
    chains stroked at their measured width. Returns svg elements and counts."""
    H, W = d.ink.shape
    mask = np.zeros((H, W), np.uint8)
    cv2.fillPoly(mask, [(np.asarray(poly) * S).astype(np.int32)], 1)
    els = []
    paper_col = "#%02x%02x%02x" % tuple(int(v) for v in np.median(d.src.reshape(-1, 3), axis=0)[::-1])
    # paper regions inside the outline, each reaching under its bounding lines
    pap = (1 - d.ink).astype(np.uint8)
    n, lab, st, _ = cv2.connectedComponentsWithStats(pap, connectivity=4)
    under = np.zeros((H, W), np.uint8)
    for i in range(1, n):
        reg = (lab == i).astype(np.uint8)
        a = int(reg.sum())
        if a < 8 * S * S or (reg & mask).sum() < 0.6 * a:
            continue
        under |= reg
    under = cv2.dilate(under, np.ones((5, 5), np.uint8), iterations=2) & (under | d.ink) & mask
    # also everything of the object's own ink, so the silhouette is solid
    sil = cv2.morphologyEx((under | (d.ink & mask)).astype(np.uint8), cv2.MORPH_CLOSE, np.ones((9, 9), np.uint8))
    els.append(("fill", d_loops(d._fit_region(sil, error)), paper_col))
    # blobs, split by ink colour (a blue shirt inside its black border), each
    # part filled in its own median colour, the darkest painted last
    from lineart_trace.color import separate_colors
    inside_blob = (d.blob & mask).astype(np.uint8)
    layers = separate_colors(d.up, 0, mask=inside_blob, merge=14, blend=8) if inside_blob.any() else []
    layers.sort(key=lambda l: -sum(l.color))
    nb = 0
    for l in layers:
        reg = (l.mask & inside_blob).astype(np.uint8)
        if reg.sum() < 4 * S * S:
            continue
        reg = cv2.morphologyEx(reg, cv2.MORPH_CLOSE, np.ones((3, 3), np.uint8))
        els.append(("fill", d_loops(d._fit_region(reg, error)), l.hex))
        nb += 1
    # dots: ink of the object that is neither blob nor covered by a chain (a pupil)
    covered = np.zeros_like(d.ink)
    for c in d.chains:
        q = (c["pts"] * S).astype(np.int32)
        cv2.polylines(covered, [q], False, 1, max(3, int(c["width"] * S)))
    dots = (d.half & mask & (1 - d.blob) & (1 - covered)).astype(np.uint8)
    dots = cv2.morphologyEx(dots, cv2.MORPH_OPEN, np.ones((5, 5), np.uint8))
    nd = 0
    n, lab, st, _ = cv2.connectedComponentsWithStats(dots, connectivity=8)
    for i in range(1, n):
        if st[i, cv2.CC_STAT_AREA] < 2 * S * S:
            continue
        reg = (lab == i).astype(np.uint8)
        col = np.median(d.up[reg > 0], axis=0)
        els.append(("fill", d_loops(d._fit_region(reg, error)),
                    "#%02x%02x%02x" % tuple(int(v) for v in col[::-1])))
        nd += 1
    # lines
    ns = 0
    for c in d.chains:
        if inside(poly, c["pts"]).mean() < 0.7:
            continue
        fit = fit_curve(c["pts"] * S, line_error * S, closed=False, corner_angle=60, smooth=line_smooth)
        if not fit:
            continue
        cur = [[tuple(np.asarray(p) / S) for p in cu] for cu in fit]
        col = np.median(d.src[np.clip(c["pts"][:, 1].astype(int), 0, d.h - 1),
                               np.clip(c["pts"][:, 0].astype(int), 0, d.w - 1)], axis=0)
        els.append(("stroke", d_of(cur), "#%02x%02x%02x" % tuple(int(v) for v in col[::-1]),
                    max(c["width"], 1.0)))
        ns += 1
    return els, {"blob parts": nb, "dots": nd, "strokes": ns}


def svg_of(els, w, h, bg="#F7F6F1"):
    out = [f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {w} {h}" width="{w*2}" height="{h*2}">',
           f'<rect width="{w}" height="{h}" fill="{bg}"/>']
    for e in els:
        if e[0] == "fill":
            out.append(f'<path d="{e[1]}" fill="{e[2]}" fill-rule="evenodd"/>')
        elif e[0] == "text":                     # letters as shapes, the words kept for reading
            words = e[3].replace("&", "&amp;").replace("<", "&lt;").replace('"', "&quot;")
            out.append(f'<path d="{e[1]}" fill="{e[2]}" fill-rule="evenodd" role="img" '
                       f'aria-label="{words}"><title>{words}</title></path>')
        else:
            out.append(f'<path d="{e[1]}" fill="none" stroke="{e[2]}" stroke-width="{e[3]:.2f}" '
                       f'stroke-linecap="round" stroke-linejoin="round"/>')
    out.append("</svg>")
    return "\n".join(out)
