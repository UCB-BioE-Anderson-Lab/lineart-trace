"""The grid view: a picture under a see-through grid in its own pixels (spec section 3.16).

A model cannot measure a picture, but it can read a number off a ruler. So the
toolkit draws the source, or a region of it enlarged, under a faint grid whose
lines sit at round values of the SOURCE's pixel coordinates, with the numbers in
the margins and never over the art. A reader who sees a thing reads its
position off the lines and writes it down as a reading (see `reading.py`).

Three views, all returning a BGR image plus the `View` that maps source pixels
to the drawn picture, so overlays (a reading drawn back, numbered pieces) land
on the right spot:

- `grid_view` the whole picture or a region, grid every `step` source pixels,
  every fifth line stronger. With ``ruler=True`` the margins carry a tick per
  pixel (or every 2 or 5 when the region is large), a longer tick every 5 and a
  number every 10, and the grid over the art thins to every 10 pixels, so the
  art stays clear and a position is read off the ruler.
- `tiles_view` one enlarged, ruled tile per position, a thin cross where the
  reading puts it, so each can be corrected on its own.

Failure is explicit: a region outside the picture, or one with no area, raises
ValueError rather than drawing an empty frame.
"""
from dataclasses import dataclass
from typing import List, Optional, Sequence, Tuple

import cv2
import numpy as np

__all__ = ["View", "grid_view", "tiles_view", "stretch", "nice_step",
           "parse_region"]

SIDE = 1100          # the region's long side, drawn
MARGIN = 46          # room for the numbers
X_COL = (255, 255, 0)      # BGR cyan: vertical lines and their x numbers
Y_COL = (255, 0, 255)      # magenta: horizontal lines and their y numbers
FONT = cv2.FONT_HERSHEY_SIMPLEX


@dataclass
class View:
    """Where a source region landed in a drawn picture."""
    x0: float
    y0: float
    x1: float
    y1: float
    scale: float              # drawn pixels per source pixel
    ox: float = MARGIN        # drawn position of the region's top left corner
    oy: float = MARGIN

    def to_canvas(self, x: float, y: float) -> Tuple[int, int]:
        """A source pixel coordinate as a drawn pixel, rounded."""
        return (int(round(self.ox + (x - self.x0) * self.scale)),
                int(round(self.oy + (y - self.y0) * self.scale)))

    def contains(self, x: float, y: float) -> bool:
        return self.x0 <= x <= self.x1 and self.y0 <= y <= self.y1


def parse_region(text: Optional[str]) -> Optional[Tuple[int, int, int, int]]:
    """'X0,Y0,X1,Y1' as four ints, or None."""
    if not text:
        return None
    parts = [int(round(float(v))) for v in text.replace(" ", "").split(",")]
    if len(parts) != 4:
        raise ValueError(f"a region is X0,Y0,X1,Y1, not {text!r}")
    return tuple(parts)


def _as_bgr(img: np.ndarray) -> np.ndarray:
    if img.ndim == 2:
        return cv2.cvtColor(img, cv2.COLOR_GRAY2BGR)
    if img.shape[2] == 4:
        a = img[:, :, 3:4].astype(float) / 255.0
        return (img[:, :, :3] * a + 255 * (1 - a)).astype(np.uint8)
    return img.copy()


def stretch(img: np.ndarray, cutoff: float = 1.0) -> np.ndarray:
    """Spread the brightness, `cutoff` percent clipped at each end, for faint art."""
    out = img.astype(float)
    lo, hi = np.percentile(out, [cutoff, 100 - cutoff])
    if hi <= lo:
        return img.copy()
    return np.clip((out - lo) * 255.0 / (hi - lo), 0, 255).astype(np.uint8)


def nice_step(extent: float, target_lines: int = 12) -> int:
    """A round grid step giving about `target_lines` lines across `extent` pixels."""
    raw = max(1.0, extent / target_lines)
    for s in (1, 2, 5, 10, 20, 25, 50, 100, 200, 250, 500, 1000, 2000, 5000):
        if s >= raw:
            return s
    return 10000


def _clip_region(region, W, H):
    x0, y0, x1, y1 = region if region else (0, 0, W, H)
    if x1 < x0:
        x0, x1 = x1, x0
    if y1 < y0:
        y0, y1 = y1, y0
    x0, y0 = max(0, x0), max(0, y0)
    x1, y1 = min(W, x1), min(H, y1)
    if x1 - x0 < 1 or y1 - y0 < 1:
        raise ValueError(f"region {region} has no area inside the {W}x{H} picture")
    return x0, y0, x1, y1


def _blend_lines(canvas, lines, color, alpha):
    if not lines:
        return
    ov = canvas.copy()
    for a, b in lines:
        cv2.line(ov, a, b, color, 1, cv2.LINE_AA)
    cv2.addWeighted(ov, alpha, canvas, 1 - alpha, 0, canvas)


def _text(canvas, s, org, color, size=0.38):
    cv2.putText(canvas, s, org, FONT, size, color, 1, cv2.LINE_AA)


def _label_every(scale: float, minimum_gap: float = 34.0) -> int:
    """The smallest round number of source pixels whose labels stay apart when drawn."""
    for s in (10, 20, 50, 100, 200, 500, 1000, 2000, 5000):
        if s * scale >= minimum_gap:
            return s
    return 10000


def _rulers(canvas, v: View, rw, rh):
    """Ticks in all four margins: every pixel when room allows, longer every 5, numbered."""
    tick = 1 if v.scale >= 3 else (2 if v.scale >= 1.2 else 5)
    every = max(10, _label_every(v.scale))
    for axis in (0, 1):
        lo, hi = (v.x0, v.x1) if axis == 0 else (v.y0, v.y1)
        col = X_COL if axis == 0 else Y_COL
        start = int(np.ceil(lo / tick) * tick)
        for p in range(start, int(hi) + 1, tick):
            L = 12 if p % every == 0 else (8 if p % 5 == 0 else 4)
            if axis == 0:
                cx, _ = v.to_canvas(p, v.y0)
                cv2.line(canvas, (cx, int(v.oy) - L), (cx, int(v.oy) - 1), col, 1)
                cv2.line(canvas, (cx, int(v.oy + rh)), (cx, int(v.oy + rh) + L), col, 1)
                if p % every == 0:
                    _text(canvas, str(p), (cx - 12, int(v.oy) - 16), col)
                    _text(canvas, str(p), (cx - 12, int(v.oy + rh) + 28), col)
            else:
                _, cy = v.to_canvas(v.x0, p)
                cv2.line(canvas, (int(v.ox) - L, cy), (int(v.ox) - 1, cy), col, 1)
                cv2.line(canvas, (int(v.ox + rw), cy), (int(v.ox + rw) + L, cy), col, 1)
                if p % every == 0:
                    _text(canvas, str(p), (2, cy + 4), col, 0.34)
                    _text(canvas, str(p), (int(v.ox + rw) + 14, cy + 4), col, 0.34)


def grid_view(img: np.ndarray, region: Optional[Sequence[int]] = None,
              step: Optional[int] = None, stretch_brightness: bool = False,
              ruler: bool = False, side: int = SIDE) -> Tuple[np.ndarray, View]:
    """Draw `img` (or `region` = x0, y0, x1, y1 of it) enlarged under a grid.

    Returns the picture and its View. `step` is in source pixels and defaults to
    a round number giving about a dozen lines; with `ruler` the over-art grid is
    every 10 source pixels (or the step, if larger) and the margins are rulers.
    """
    src = _as_bgr(img)
    H, W = src.shape[:2]
    x0, y0, x1, y1 = _clip_region(region, W, H)
    reg = src[y0:y1, x0:x1]
    if stretch_brightness:
        reg = stretch(reg)
    s = side / max(reg.shape[1], reg.shape[0])
    rw, rh = int(round(reg.shape[1] * s)), int(round(reg.shape[0] * s))
    interp = cv2.INTER_NEAREST if s >= 4 else (cv2.INTER_CUBIC if s > 1 else cv2.INTER_AREA)
    reg = cv2.resize(reg, (rw, rh), interpolation=interp)
    canvas = np.zeros((rh + 2 * MARGIN, rw + 2 * MARGIN, 3), np.uint8)
    canvas[MARGIN:MARGIN + rh, MARGIN:MARGIN + rw] = reg
    v = View(x0, y0, x1, y1, s)

    if step is None:
        step = nice_step(max(x1 - x0, y1 - y0))
    if ruler:
        step = max(step, 10)
    minor_x, major_x, minor_y, major_y = [], [], [], []
    for X in range((x0 // step + 1) * step, x1, step):
        cx, _ = v.to_canvas(X, y0)
        seg = ((cx, MARGIN), (cx, MARGIN + rh))
        (major_x if X % (step * 5) == 0 else minor_x).append(seg)
        if not ruler:
            _text(canvas, str(X), (cx - 12, 16), X_COL)
            _text(canvas, str(X), (cx - 12, MARGIN + rh + 32), X_COL)
    for Y in range((y0 // step + 1) * step, y1, step):
        _, cy = v.to_canvas(x0, Y)
        seg = ((MARGIN, cy), (MARGIN + rw, cy))
        (major_y if Y % (step * 5) == 0 else minor_y).append(seg)
        if not ruler:
            _text(canvas, str(Y), (2, cy + 4), Y_COL, 0.34)
            _text(canvas, str(Y), (MARGIN + rw + 4, cy + 4), Y_COL, 0.34)
    _blend_lines(canvas, minor_x, X_COL, 0.22)
    _blend_lines(canvas, minor_y, Y_COL, 0.22)
    _blend_lines(canvas, major_x, X_COL, 0.45)
    _blend_lines(canvas, major_y, Y_COL, 0.45)
    if ruler:
        _rulers(canvas, v, rw, rh)
    return canvas, v


def tiles_view(img: np.ndarray, centres: List[Tuple[float, float]],
               labels: Optional[List[str]] = None, half: int = 20,
               tile: int = 360, per_row: int = 3,
               stretch_brightness: bool = False) -> np.ndarray:
    """One enlarged, ruled tile per centre, a thin cross where the centre is read.

    `half` is the tile's half width in source pixels. Three tiles a row stays
    readable; more shrink below reading (measured on gel wells, 2026-12-11).
    """
    if not centres:
        raise ValueError("tiles need at least one position to draw")
    labels = labels or [str(i) for i in range(len(centres))]
    src = _as_bgr(img)
    H, W = src.shape[:2]
    cells = []
    for (cx, cy), lab in zip(centres, labels):
        region = (int(np.floor(cx - half)), int(np.floor(cy - half)),
                  int(np.ceil(cx + half)), int(np.ceil(cy + half)))
        pic, v = grid_view(src, region, stretch_brightness=stretch_brightness,
                           ruler=True, side=tile)
        p = v.to_canvas(cx, cy)
        arm = max(6, int(v.scale * 2))
        cv2.line(pic, (p[0] - arm, p[1]), (p[0] + arm, p[1]), (0, 0, 255), 1, cv2.LINE_AA)
        cv2.line(pic, (p[0], p[1] - arm), (p[0], p[1] + arm), (0, 0, 255), 1, cv2.LINE_AA)
        _text(pic, f"{lab}  ({cx:.1f}, {cy:.1f})", (MARGIN, pic.shape[0] - 4),
              (0, 255, 255), 0.42)
        cells.append(pic)
    ch = max(c.shape[0] for c in cells)
    cw = max(c.shape[1] for c in cells)
    rows = (len(cells) + per_row - 1) // per_row
    sheet = np.zeros((rows * ch, min(per_row, len(cells)) * cw, 3), np.uint8)
    for i, c in enumerate(cells):
        r, k = divmod(i, per_row)
        sheet[r * ch:r * ch + c.shape[0], k * cw:k * cw + c.shape[1]] = c
    return sheet
