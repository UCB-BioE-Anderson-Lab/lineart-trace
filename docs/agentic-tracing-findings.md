# Agentic tracing: findings from the experiments

**Status:** experiments, December 2026. Not a spec. These are the results the spec for an
agentic tracer should be written from.

**The question.** JCA, December 2026: *"The answer here lies somewhere in between full
autotracing and you drawing. ... there is the original lineart-trace, and now we are building
an agentic version of it. It isn't necessarily the same piece of code, but it is a better way
using an llm to achieve the same goal. ... In general, your issue is accurately producing
paths."*

**The subject.** A drawn scientist at a laptop, from one slide of a comic: a 461 by 304 pixel scene
(`experiments/agentic-trace/scene.png`). Every score is taken inside a rough outline drawn
around her (`poly` in `build_sci.py`), 39,982 scene pixels.

**Rerunning it.** `experiments/agentic-trace/run.sh` rebuilds every version compared below
into `out/` in about a minute. Then serve that folder (`python -m http.server`) and open
`measure.html` for the pixel scores. Every number in the tables marked *rerun* came from that
script, and was checked by rerunning it from the repository copy.

---

## How a version is judged

Two scores, because each misses what the other sees.

**Pixel score** (`measure.html`). Both pictures are rendered at 4 times scale and compared
pixel by pixel. A pixel counts as *ink* if any channel differs from the paper by more than
110, and as *paper* if no channel differs by more than 30.
- *Missing:* ink in the source, paper in the version.
- *Added:* the reverse.
- *Wrong colour:* ink in both, but a channel differs by more than 90.

All three are given in scene pixels.

**Edge distance** (`optim.py`, `Judge`). For one line, the edges of its rendered stroke are
compared with the edges of that line in the source, both ways. It is the mean distance from
every rendered edge pixel to the nearest source edge, plus the mean distance from every source
edge pixel of that line to the nearest rendered edge, in scene pixels.

The pixel score cannot see a rounded corner, a bulge or a line that is a little too wide: it
gave the same total to versions that looked plainly different. The edge distance can, and it
is what the optimiser minimises.

---

## Findings

### 1. Geometry must come from the drawing, structure from the agent
These comparisons were run earlier in the session, with scripts not kept here.

| Version | Missing | Added | Wrong colour |
|---|---|---|---|
| Drawn by hand, no tools | 4824 | 3620 | 387 |
| Hand drawing snapped to the nearest ridge | 3583 | 1850 | 306 |
| Chains and fills from the drawing | 579 | 59 | 370 |

Drawing by eye gets the structure right (which strokes exist, where they meet) and the
geometry wrong. Snapping a path drawn by hand to the nearest line grabs the wrong line wherever
two run close, and cannot repair a wrong structure. Taking the geometry from the drawing
itself (the ink's skeleton for lines, the ink's regions for fills) is about eight times closer.

### 2. Joining lines and drawing their ends
- **Joining:** chains that continue through a junction are joined into single paths, turning
  less than 40 degrees, within 2 scene pixels: 88 chains become 59 paths.
- **Width profiles:** measuring each line's width along its length and drawing it as a filled
  outline was wrong for this art. Its lines have an even weight and blunt ends; the measured
  width dips near ends and junctions, so the outlines tapered where the source does not. A
  constant width per line is closer.
- **Corners:** thinning rounds corners and moves them inward, and no smoothing setting fixes
  it. Fitting a straight line to the run on each side of a corner and placing the anchor where
  the two meet does fix it (`sharpen` in `join.py`). The lapel's zigzag and the nose came out
  sharp.

### 3. An optimiser that moves anchors and handles is the missing piece
`optim.py` renders a path, scores its edge distance and nudges every anchor, every handle and
the line width to lower it (pattern search: each coordinate plus and minus a step, halving the
step when nothing helps). A penalty keeps smooth anchors smooth.

*Rerun* (`run_opt.py`, `run_hand.py`, `run_grow.py`), edge distance in scene pixels:

| Starting point | Lapel | Jaw |
|---|---|---|
| The fitter's curves as they are | 0.55 (7 anchors) | 0.70 (5 anchors) |
| The fitter's curves, optimised | 0.25 | 0.42 |
| Anchors placed by eye on a gridded close-up | 1.15 (5 anchors) | 1.63 (3 anchors) |
| Anchors placed by eye, optimised | 0.32 | 0.58 |
| The same, adding an anchor where it helps most | 0.32 (none added) | 0.50 (4 anchors) |

- Whatever the start, the optimiser cuts the error to between 28 and 60 percent of where it
  started.
- It also corrects widths: the lapel went from 2.8 to 2.3 pixels.
- Anchors placed by eye, then optimised, end within 0.07 to 0.16 pixel of the fitter's best, with
  fewer anchors. So the agent can choose the structure and leave the geometry to the
  optimiser.
- Adding anchors one at a time, wherever one lowers the score by more than 0.03, stops on its
  own.

Over all 59 of her lines (`run_all.py`, *rerun*) the edge distance, weighted by line length, falls from
0.81 to 0.46 pixels, in 3.7 seconds.

### 4. The worst errors left were structure, which only the agent can fix
After optimising, the worst lines were all wrong in *what* they were, not in their geometry:
- Joining had glued the right eyelid onto the nose line.
- The left eyelid's line dipped down into the pupil.
- The right eye's ink touches the hair, so the pupil was counted as part of the hair.
- The pupils were dropped, as already covered by those lines.

Each was fixed by a decision made by looking at a close-up, not by a better algorithm:
- eyelids from anchors placed by eye;
- the nose cut where the eyelid was glued on;
- a box drawn where the hair ends, cutting the eye free.

One general tool also earned its place: *ink that nothing covers becomes a filled shape*.
That step found both pupils with no help (`fix.py`).

### 5. Junctions as shared points: small, real gains
`junction.py` finds where lines meet, both where ends meet ends and where an end meets the
middle of another line (that line is split there). It then makes each junction one point
that all its lines end on, and optimises them together against the edges of their union, so
lines stop competing for the same ink.
- 28 junctions, 30 splits.
- Edge distance improved at every junction (the worst from 1.35 to 0.59 pixels).
- Short spurs that do not help their junction are removed: 10 of them.
- Visually it is a small cleanup, and the pixel score barely moves (*rerun*, table below).

### 6. Shared boundaries come from dividing, not from tracing each colour alone
JCA, December 2026: *"If I were doing this with illustrator, and I wanted to get that blue right,
I would first make the white coat, then put a blue background around it, and use pathfinder to
divide it. ... You seem to be tracing both as separate shapes."*

Tracing the paper of the coat, the blue of the shirt and its dark border from three separate
masks gave three outlines that never quite agree, with pale slivers between them. Dividing
her silhouette by her own lines into faces, each coloured from the source, made the blue run
exactly to its border.

The divide also exposed thick ink that is not a line: the shirt's border, hair curls, the
laptop's edge. These came out as muddy grey faces, until they were recognised as ink.

### 7. Decide, per element, whether it is a line, a shape or an area
JCA, December 2026: *"you need to look at the image as a series of elements and decide how to draw
each one. Sometimes things truly are lines, sometimes they are filled."*

The size rule the tracer uses (ink that holds a 5 pixel disc is a shape, anything thinner is a
line) gets both directions wrong here. It makes the shirt's border a shape and the eyelid a
line. Built by element (`elements.py`):
- The eyes, lashes and brows are traced as filled shapes from the source's ink. The brow now
  tapers, and each eyelid and its pupil are one shape, as in the source.
- The coat's lines are optimised lines.
- Thick ink areas are drawn in the ink colour.

### 8. Nested dolls, drawn from the outside in
JCA, December 2026: *"You can think of vector graphic as a series of nested dolls. The outer doll
is the scene itself ... Then there are shapes within those shapes (secondaries) and shapes
within those (tertiaries) etc. When drawing vector art, you would draw them from the outside
in."*

`nested.py` builds her as a tree and draws it from the outside in, each child clipped to its
parent's outline:

```
scene (paper)
  her silhouette (ink)
    14 areas her lines divide her into: coat panels, shirt, hands, hair highlights
    skin of the face (found from one point picked on her cheek)
      eyes and brows (shapes)
      10 lines: nose, mouth, jaw
    64 lines: coat, hair, body
```

Her silhouette is the dark parent. Every area cut out of it stops where the source's colour
turns nearer the ink than its own. So the black left between areas *is* the lines, and solid
ink needs no shapes of its own. Neighbouring areas share their boundaries by construction.

- **Two things that failed.** Areas that reach under the lines (as in finding 6) covered the
  solid ink beside them: 2546 missing. Areas cut at a fixed colour distance made the lines too
  wide.
- **A fault the rerun found.** Children must be clipped to the parent's *outline* (holes
  filled), not to its exact pixels. Otherwise the eyes are clipped away, and only seem present
  because the dark silhouette shows through holes in the skin.

---

## Scores of the whole figure

*Rerun*, inside her outline, in scene pixels:

| Version | Script | Missing | Added | Wrong colour |
|---|---|---|---|---|
| All lines optimised | `run_all.py` | 769 | 11 | 249 |
| Eyes, stubs and ends fixed | `fix.py` | 643 | 12 | 245 |
| Junctions as shared points | `junction.py` | 650 | 10 | 229 |
| By element | `elements.py` | 506 | 10 | 228 |
| **Nested, outside in** | `nested.py exact` | **76** | **4** | 409 |
| lineart-trace's outline trace | `make_outline.py` | 797 | 78 | 127 |

The nested version's wrong colour is not in any area. The error map shows it as a fringe one
pixel wide along one side of most lines: edges sitting about half a pixel off, not areas in the
wrong colour. Why it falls on one side has not been checked.

---

## What the spec should say

1. **The agent decides the structure:**
   - a tree of nested elements, from the scene inward;
   - for each element, whether it is an area, a shape or a line;
   - for lines, where the corners are.

   It decides from labelled close-ups of the drawing, not from a rule.
2. **Areas are cut from their parent** and stop where the source's colour changes. This gives
   shared boundaries and no missing ink.
3. **Lines start from the drawing's own geometry** (skeleton chains, joined, with corners
   rebuilt from straight runs) or from anchors the agent places. They are then refined by the
   optimiser against the edge distance, with shared junction points.
4. **Shapes** (eyes, brows, anything filled and small) are traced from the source's ink inside
   their parent.
5. **Two scores:** edge distance judges paths, and the pixel score judges coverage. A version
   is not done while either shows a region off.

## Open

- The fringe on one side of the lines behind the remaining wrong colour.
- The optimiser thins eyelids below the source's weight, probably pulled by the pupil's edges;
  not confirmed.
- How much of the tree the agent must state for each figure, and how fast that is to do. Here
  it was one point for the skin, two boxes for the eyes, and the eyelids' anchors.
- Whether working from the larger sheet cells, not the scene, removes the need for some of
  this. The comic still traced from the sheets had cleaner edges than any trace of the scene.
- None of this is in the `lineart-trace` command line yet. The scripts are experiments, with
  this one figure's decisions written into them.
