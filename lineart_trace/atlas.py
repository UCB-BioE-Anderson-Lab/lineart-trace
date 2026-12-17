"""Atlas sheets: cutting a sheet of crop-marked cells into a scene and its objects.

An atlas sheet is how an image model can be asked for a scene in pieces: one
sheet, a grid of cells each framed by four L shaped crop marks, cell 00 the
finished scene and every later cell one object drawn where it sits in that
scene, in the order the objects appear. The cells are numbered in reading
order (left to right, top to bottom), which is the order the marks give.

`find_marks` finds the L marks by scoring every position against four L
templates (two arms inked, the inside of the corner blank), so a mark that a
drawn line runs into is still found. `find_cells` pairs top left, top right,
bottom left and bottom right marks into rectangles. `cut` returns each cell's
picture with the marks blanked to paper.

Cells on one sheet need not be the same size, and an object is drawn only
roughly where it sits in the scene; `compose.register` places it exactly.

Failure is explicit: a sheet whose marks do not pair into rectangles raises
ValueError naming how many of each corner were found.
"""
from dataclasses import dataclass
from typing import Dict, List, Optional, Tuple

import cv2
import numpy as np

ARMS, BEYOND, INSIDE, OUTSIDE = 0.6, 0.25, 0.12, 0.3

__all__ = ["Cell", "find_marks", "find_cells", "cut", "paper_of", "mark_size"]


@dataclass
class Cell:
    n: int                     # reading order: 0 is the scene
    x0: int
    y0: int
    x1: int
    y1: int

    @property
    def box(self) -> Tuple[int, int, int, int]:
        return (self.x0, self.y0, self.x1, self.y1)

    @property
    def size(self) -> Tuple[int, int]:
        return (self.x1 - self.x0, self.y1 - self.y0)


def _ink(img, thresh=110):
    g = img if img.ndim == 2 else cv2.cvtColor(img[:, :, :3], cv2.COLOR_BGR2GRAY)
    return (g < thresh).astype(np.float32)


def mark_size(img) -> int:
    """The side of a crop mark, from the clean L shaped blobs on the sheet (default 16)."""
    ink = _ink(img).astype(np.uint8)
    n, lab, st, _ = cv2.connectedComponentsWithStats(ink, 8)
    sides = []
    for i in range(1, n):
        x, y, w, h, a = st[i]
        if 8 <= w <= 60 and abs(w - h) <= max(3, w // 6) and a < 0.45 * w * h:
            m = lab[y:y + h, x:x + w] == i
            q = max(2, w // 5)
            edges = [m[:q].mean(), m[-q:].mean(), m[:, :q].mean(), m[:, -q:].mean()]
            if sum(e > 0.8 for e in edges) == 2 and sum(e < 0.35 for e in edges) == 2:
                sides.append((w + h) / 2)
    return int(round(np.median(sides))) if sides else 16


def _zones(s, t, m):
    """Masks, in a TL oriented window of side 2s + m with the mark's corner at (m, m)."""
    S = 2 * s + m
    z = {k: np.zeros((S, S), bool) for k in ("arms", "beyond", "inside", "outside")}
    z["arms"][m:m + t, m:m + s] = True
    z["arms"][m:m + s, m:m + t] = True
    z["beyond"][m:m + t, m + s + 2:S] = True          # where each arm would run on
    z["beyond"][m + s + 2:S, m:m + t] = True
    z["inside"][m + t + 2:m + s + 2, m + t + 2:m + s + 2] = True
    z["outside"][0:max(1, m - 1), m:m + s] = True
    z["outside"][m:m + s, 0:max(1, m - 1)] = True
    return z


def find_marks(img, side: Optional[int] = None) -> Dict[str, List[Tuple[int, int]]]:
    """The crop marks' OUTER corner points, by corner kind: tl, tr, bl, br.

    A mark is two inked arms meeting at a corner, with blank paper where the
    arms would run on, inside the corner, and just outside it. The corner of
    a drawn box fails the first of those, a line crossing fails the others.
    """
    s = side or mark_size(img)
    t = max(2, int(round(s * 0.18)))
    m = 3
    ink = _ink(img)
    zones = _zones(s, t, m)
    flips = {"tl": lambda a: a, "tr": lambda a: a[:, ::-1],
             "bl": lambda a: a[::-1, :], "br": lambda a: a[::-1, ::-1]}
    out: Dict[str, List[Tuple[int, int]]] = {}
    S = 2 * s + m
    for corner, flip in flips.items():
        means = {}
        for name, z in zones.items():
            k = np.ascontiguousarray(flip(z).astype(np.float32) / max(1, z.sum()))
            means[name] = cv2.filter2D(ink, -1, k, anchor=(0, 0), borderType=cv2.BORDER_CONSTANT)
        ok = ((means["arms"] > ARMS) & (means["beyond"] < BEYOND) & (means["inside"] < INSIDE)
              & (means["outside"] < OUTSIDE))
        score = np.where(ok, means["arms"], 0).astype(np.float32)
        pts = []
        while True:
            _, mx, _, (x, y) = cv2.minMaxLoc(score)
            if mx <= 0:
                break
            # the window's top left is (x, y); the mark's outer corner, unflipped
            px = x + m if corner in ("tl", "bl") else x + S - 1 - m
            py = y + m if corner in ("tl", "tr") else y + S - 1 - m
            pts.append((int(px), int(py)))
            score[max(0, y - s):y + s, max(0, x - s):x + s] = 0
        out[corner] = pts
    return out


def find_cells(img, side: Optional[int] = None) -> List[Cell]:
    """Every crop-marked cell, numbered in reading order."""
    s = side or mark_size(img)
    marks = find_marks(img, s)
    tol = max(6, s // 2)
    # Crop marks sit on a grid: a real top left mark has a top right mark level
    # with it and a bottom left mark straight below it, and so on round. A
    # drawn corner that happens to look like a mark seldom lines up with two.
    a = max(3, s // 5)

    def lined(p, across, down):
        return (any(abs(q[1] - p[1]) <= a and abs(q[0] - p[0]) > 2 * s for q in marks[across])
                and any(abs(q[0] - p[0]) <= a and abs(q[1] - p[1]) > 2 * s for q in marks[down]))

    keep = {"tl": [p for p in marks["tl"] if lined(p, "tr", "bl")],
            "tr": [p for p in marks["tr"] if lined(p, "tl", "br")],
            "bl": [p for p in marks["bl"] if lined(p, "br", "tl")],
            "br": [p for p in marks["br"] if lined(p, "bl", "tr")]}
    cells = []
    for (x0, y0) in keep["tl"]:
        trs = [p for p in keep["tr"] if abs(p[1] - y0) <= a and p[0] > x0 + 4 * s]
        bls = [p for p in keep["bl"] if abs(p[0] - x0) <= a and p[1] > y0 + 4 * s]
        for x1 in sorted(p[0] for p in trs):
            done = False
            for y1 in sorted(p[1] for p in bls):
                if any(abs(p[0] - x1) <= a and abs(p[1] - y1) <= a for p in keep["br"]):
                    cells.append((x0, y0, x1, y1))
                    done = True
                    break
            if done:
                break
    # nested or overlapping candidates: keep the smaller (a real cell, not a span of two)
    cells.sort(key=lambda c: (c[2] - c[0]) * (c[3] - c[1]))
    taken = []
    for c in cells:
        if all(c[2] <= d[0] or d[2] <= c[0] or c[3] <= d[1] or d[3] <= c[1] for d in taken):
            taken.append(c)
    cells = taken
    if not cells:
        counts = ", ".join(f"{len(v)} {k}" for k, v in marks.items())
        raise ValueError(f"no crop-marked cells: found {counts} marks, which pair into no rectangle")
    # reading order: rows by top edge (within a mark's size), then left to right
    cells.sort(key=lambda c: c[1])
    rows: List[List[Tuple[int, int, int, int]]] = []
    for c in cells:
        if rows and abs(rows[-1][0][1] - c[1]) <= 2 * s:
            rows[-1].append(c)
        else:
            rows.append([c])
    ordered = [c for r in rows for c in sorted(r, key=lambda c: c[0])]
    return [Cell(i, *c) for i, c in enumerate(ordered)]


def paper_of(img) -> Tuple[int, int, int]:
    """The sheet's paper colour (BGR): the commonest light colour."""
    px = img[:, :, :3].reshape(-1, 3)
    light = px[px.mean(axis=1) > 200]
    if not len(light):
        return (255, 255, 255)
    q = (light // 4).astype(np.int32)
    keys, counts = np.unique(q[:, 0] * 65536 + q[:, 1] * 256 + q[:, 2], return_counts=True)
    k = int(keys[np.argmax(counts)])
    return (int((k >> 16) * 4 + 2), int(((k >> 8) & 255) * 4 + 2), int((k & 255) * 4 + 2))


def cut(img, cells: List[Cell], side: Optional[int] = None) -> List[np.ndarray]:
    """Each cell's picture, the four marks painted over in the paper colour."""
    s = side or mark_size(img)
    paper = paper_of(img)
    out = []
    for c in cells:
        pic = img[c.y0:c.y1 + 1, c.x0:c.x1 + 1, :3].copy()
        h, w = pic.shape[:2]
        pad = s + 2
        for (yy, xx) in ((0, 0), (0, w - pad), (h - pad, 0), (h - pad, w - pad)):
            blk = pic[max(0, yy):yy + pad, max(0, xx):xx + pad]
            # blank only the mark: dark pixels within the corner square that lie on its arms
            g = cv2.cvtColor(blk, cv2.COLOR_BGR2GRAY)
            m = np.zeros(g.shape, bool)
            t = max(2, int(round(s * 0.18))) + 2
            if yy == 0:
                m[:t, :] = True
            else:
                m[-t:, :] = True
            if xx == 0:
                m[:, :t] = True
            else:
                m[:, -t:] = True
            blk[m & (g < 200)] = paper
        out.append(pic)
    return out
