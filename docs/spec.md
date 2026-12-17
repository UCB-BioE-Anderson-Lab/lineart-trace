# lineart-trace — toolkit specification

A toolkit for **making SVG vector art**, aimed first at scientific figures:
teaching and lecture graphics, publication figures, and general diagrams.
Tracing raster line art is one component of it, not the whole.

This document specifies **function and scope** — what the toolkit must be able
to do. It deliberately says nothing about how any of it is implemented, what
it is written in, or how the pieces are packaged; those are for architectural
review.

---

## 1. The problem this exists to solve

A capable model can already write SVG by hand. The output is unreliable in
specific, repeatable ways, and every one of them is a missing tool rather than
a missing skill:

| Failure | What is missing |
|---|---|
| Elements overlap, misalign, or drift apart | No way to **measure** anything before drawing it |
| Labels overflow their boxes or collide | No **text metrics** — extent is unknowable without rendering |
| "Move the arrow" means rewriting the file, and something else breaks | No **stable identity** for elements |
| Relationships are hardcoded coordinates that shatter on any edit | No **anchors**; nothing to attach to |
| A set of figures drifts out of visual agreement | No **style guide** applied by role |
| The same enzyme is redrawn differently each time it appears | No **reusable parameterised glyphs** |
| Iteration is blind — write, look, guess, rewrite | No **feedback loop** the author or the model can use |
| A figure looks fine on screen and is illegible at column width | No **verification at final physical size** |

The toolkit's job is to close each of those. The measure of success is not
"can it draw a circle" but **can a person and a model, working together,
converge on a correct figure in a few deliberate steps instead of many blind
ones.**

### Principles

1. **The scene is the source of truth; SVG is an export.** Never re-read your
   own output to make the next edit.
2. **Everything is addressable by name.** An operation targets
   `panel-b.enzyme.active-site`, never a coordinate or a path index.
3. **Anchors, not coordinates.** Relationships are declared between named
   points and resolved at layout time, so they survive edits to either side.
4. **Style is a role, not a value.** An element asks for `emphasis-stroke`;
   the active style guide decides what that means.
5. **Measurement is a first-class operation.** Anything you can draw, you can
   interrogate before and after drawing it.
6. **Every figure records how it was made.** Provenance is part of the scene,
   so a figure can be regenerated when its data or source art changes.
7. **Read by eye first, measure second.** Where the input is a picture, the
   model looks at it under a grid in the picture's own pixels and writes down
   what it sees; the toolkit fits that reading to the ink and draws it back
   for a second look. Judging what a thing is belongs to the reader; placing
   it exactly belongs to the toolkit.

---

## 2. The model

### Scene
A document. Canvas extent, physical size and units (mm/pt/px), coordinate
system and origin convention, background, named colour and type contexts,
metadata (title, caption, description, authorship), and a tree of elements.
Scenes can be nested and referenced — a figure panel is a scene.

### Element
A named node. A stable identity, a type, a transform, a style role, optional
tags, optional anchors, and provenance. Types at minimum:

- **path** — stroked centreline, open or closed
- **region** — filled area, with holes
- **group** — a container with its own frame; children addressed beneath it
- **text** — a run with typographic properties, optionally set on a path
- **image** — embedded or referenced raster
- **glyph instance** — a parameterised reusable figure (see §3.7)
- **guide** — construction geometry that never renders

### Anchor
A named point, direction, or frame carried by an element — `tip`, `inlet`,
`baseline-left`, `cleft`. Anchors may be authored, derived (centroid, bbox
corners, path midpoint), or **discovered** (the deepest concavity of a
silhouette). Other elements attach to them. This is what turns "seat the DNA
duplex in the polymerase's entry channel" into a declaration rather than a
pair of guessed numbers.

### Style guide
A named set of tokens — palettes, stroke weights, dash patterns, type scale
and families, marker shapes, spacing units, corner radii — plus rules binding
**roles** to tokens. Guides can inherit, and a scene can be re-rendered under
a different guide without touching its content.

### Frame
A coordinate space with units and a transform to its parent. Data-bearing
elements live in data frames (with scales); page furniture lives in page
frames. Nesting is explicit so that "2 pt" means 2 pt on paper regardless of
how deeply nested the element is.

### Reading
A written account, by a model or a person, of what is in a source picture:
named shapes (point, polyline, box, circle or ellipse, four-sided shape, arc)
in the picture's pixel frame, each with a confidence and a note; things seen
and judged *not* to be the thing sought, each with why; areas to ignore; and
conditions of the picture (blur, glare, faintness) with where they apply. A
reading is data the toolkit can check, fit and draw back. It is the input
format for everything a reader places by eye (§3.16).

### Naming
The binding of a trace's numbered pieces to named elements. A naming groups
pieces into parts with dotted names (`person.hand.left`) and records which
trace it was written against, by content hash and piece count. A naming is
refused against any other trace, so a scene is never assembled from numbers
that have moved underneath it (§3.10).

### Correction
An ordered list of edits to a trace's pieces (merge two inks, unite, subtract,
trap, absorb, convert, delete, retrace a zone with other settings), written by
a reader against the numbered pieces and bound to the trace by content hash as
a naming is. The trace a correction produces is the one that gets named; a
correction written against another trace is refused, never replayed onto
numbers that have moved (§3.17).

---

## 3. Tool families

### 3.1 Scene management
Create, open, save, and version scenes. Inspect: list and tree the elements,
filter by type/tag/style/geometry, resolve a name to an element. Mutate: add,
remove, rename, duplicate, reparent, reorder (z), group and ungroup, lock.
Merge one scene into another as a group. Snapshot and restore. Diff two
scenes structurally (what was added, removed, moved, restyled).

**Done when** a figure can be built and revised over many sessions without any
step needing to regenerate the whole document.

### 3.2 Measurement and inspection
The family that most directly closes the gap with free-handed SVG.

Bounding box and tight ink extent of any element or selection. Text metrics
for a given string, family, size and weight — advance width, ascent, descent,
line height — **without drawing it**. Path length, area, centroid, principal
axis. Distance and clearance between elements. Overlap and collision queries.
Point-in-element and "what is at this coordinate". Nearest anchor to a point.
Extremal and concavity analysis of a silhouette (anchor discovery). Ink
coverage and density in a region. Colour inventory of a scene.

**Done when** a model never has to guess a coordinate or a size.

### 3.3 Primitives and construction
Lines, polylines, arcs, elliptical and circular segments, rectangles with
optional radii, ellipses, regular polygons, stars. Bézier and B-spline paths;
interpolation through points; smoothing and simplification with a stated
tolerance. Parametric and function-defined curves. Boolean operations (union,
difference, intersection, exclusion). Offset and inset. Stroke-to-outline.
Corner rounding and chamfering. Path splitting, joining, trimming, reversing.
Dashing as geometry. Markers and arrowheads as a catalogue. Brackets, braces,
callout leaders, hatching and stipple fills.

### 3.4 Text and typography
Place text with full control of alignment and baseline. Fit text to a box by
wrapping, by size, or by reporting failure rather than overflowing. Text on a
path. Multi-line blocks with leading and paragraph controls. Mathematical
notation. Subscript/superscript and small caps as first-class (chemistry and
biology need them constantly). Font embedding or outlining decisions at
export. Label placement helpers that avoid collisions.

**Done when** no label ever overflows, overlaps, or silently changes metrics
between preview and export.

### 3.5 Anchors and relations
Declare, derive, and discover anchors. Attach an element to an anchor with an
alignment rule and offset. Constrain: align edges or centres, maintain a
distance or angle, keep clear by a margin, keep inside a region, distribute
evenly. Pin an element so layout will not move it. Re-solve relations after
any edit and report what moved and what could not be satisfied.

**Done when** editing one element updates everything attached to it, and an
unsatisfiable layout is an explicit error rather than a silent overlap.

### 3.6 Layout and composition
Multi-panel figures with consistent panel sizing, gutters, and automatic panel
lettering. Grids and guides with snapping. Align, distribute, pack, and
tile. Connector routing between elements with obstacle avoidance, with
orthogonal, curved, and straight styles. Automatic label leader placement.
Reflow a figure to a different aspect ratio or column width. Insets and
zoom-boxes with a linking frame back to the source region.

### 3.7 Reusable glyphs and libraries
Parameterised figures instantiated by name with arguments, carrying their own
anchors. The lecture/teaching case needs a real library, not a demo:

- Molecular biology: DNA duplex (linear and circular, with strand polarity,
  nicks, gaps, mismatches), plasmid maps with features and cut sites, gel
  lanes and ladders, protein silhouettes, membranes, cells and organelles,
  reaction arrows with conditions
- Laboratory: tubes, plates, gradients, pipettes, instruments
- Generic: annotated axes of time or process, stepped sequences

Libraries are versioned, extensible, and styleable — a glyph is drawn with
style *roles*, so it obeys the active guide. Users can promote any scene
subtree into a glyph.

### 3.8 Data to graphics
Scales (linear, log, categorical, time) with explicit domains and ranges.
Axes, ticks, minor ticks, gridlines, axis breaks. Plot marks: point, line,
area, bar, box, violin, histogram, heatmap, contour. Error representations:
bars, bands, distributions. Legends and colour bars. Statistical annotation:
significance brackets, fitted lines with confidence bands, reference lines.
Faceting. Binding a plot to a data source so the figure regenerates when the
data changes.

**Done when** a publication panel can be produced from a data file and remain
correct, and restyleable, after the data is revised.

### 3.9 Diagram constructs
Nodes with automatic sizing to their contents. Edges with routing, labels,
and arrow semantics. Flowcharts, state machines, process and pathway
diagrams, swimlanes, trees, and simple network layouts. Container/grouping
boxes that resize with their contents. Cross-references between diagram nodes
and other figure elements.

### 3.10 Ingest
Trace raster line art to centrelines and filled regions — the current
capability — emitting **named scene elements**, not a flat SVG. Import SVG
and adopt its geometry into the scene model. Import data. Import and place
raster images with resolution and colour management. Anchor discovery on
imported art, so traced silhouettes become usable glyphs.

**Objectifying a trace.** A trace knows colours and strokes, not objects: one
filled path can hold a chair, a desk and a person's hair, with the face
punched out of it as a hole. Turning a trace into named elements is done by
**naming** (§2):

- Every piece of a trace is numbered: each stroke, each filled region, and
  each hole in a region separately.
- Each piece has a paint role: *solid*, *hole* (painted back in the
  background colour, so a hole can be timed or styled on its own instead of
  only carved by the fill rule), or *mark* (ink painted after all solids and
  holes, so it shows over them: every stroke, and any region lying inside
  another region's hole). A region painted as its solid and its holes in that
  order is the same picture as the carved region wherever nothing painted
  earlier lies under the hole; the toolkit measures, by rendering both, how
  many pixels the exploded painting differs from the carved one.
- The toolkit draws every piece in a distinguishable colour with its number,
  over the grid view (§3.16), so the reader names pieces by number rather than
  by describing their geometry. A reader may also give a part an area read
  off the grid; it takes every piece lying wholly inside, the smaller area
  winning where two hold the same piece, and the naming stores the resulting
  numbers.
- A naming must account for every piece exactly once, either in a part or as
  explicitly unnamed. A piece named twice, a piece left out, or a naming
  written against a different trace is an error.
- Parts nest by dotted name and are carried in the scene as groups marked
  with those names, every piece marked with its part. Because SVG paints in
  document order, a group is also a place in the paint order: a part with
  pieces in several paint layers is a group in each, and the toolkit reports
  how many pixels any grouping changes the picture by. Parts may carry data
  for later families, such as the order in which they arrive (§3.12).

**Done when** a traced picture can be turned into a scene of named parts by a
reader working only from the toolkit's pictures, and re-tracing the source
says plainly that its naming must be redone.

### 3.11 Style
Define, inherit, and switch style guides. Apply a guide to a scene or
subtree. Bind roles to tokens. Palette tools: generate, extend, check for
colourblind safety and for contrast against the intended background. Convert
a scene's literal values into roles (adopt an existing figure into a guide).
Theme variants: light/dark, screen/print, per-journal presets. Style linting:
off-palette colours, inconsistent stroke weights, type sizes outside the
scale, non-standard markers.

**Done when** a set of figures can be made visually consistent, and re-themed
for a different venue, without editing any figure's content.

### 3.12 Animation and staged reveal
Timelines with named keyframes. Property animation (transform, colour, path
length for draw-on, opacity). Staged builds for lecture slides — reveal
order, per-step hold, and the ability to export any step as a still. Easing.
Morphing between compatible paths. Camera moves (pan/zoom over a scene).
Coordination of multiple elements on one clock. A traced picture builds as
its named parts (§3.10) in the order its parts declare, so it appears as a
drawing of objects rather than as one colour after another.

**Done when** a lecture build and a looping explainer are both first-class,
and any frame of either can be exported as a static figure.

#### 3.12.1 Staged comics from an atlas

A staged comic is a run of slides, each a scene whose objects appear one
after another, hold once the scene is built, then clear for the next. The
pictures come from an image model as *atlas sheets*: one sheet per slide, a
grid of cells framed by L shaped crop marks, cell 00 the finished scene and
each later cell one object, drawn roughly where it sits, in the order the
objects appear.

- **Cutting.** The marks are found by measurement and paired into cells,
  numbered in reading order. A sheet whose marks pair into nothing is refused.
  Image models draw marks unevenly, so the storyboard says how many cells a
  sheet has (`expect`); a sheet cut into another number fails, and its cell
  boxes are then read by eye off the grid (§3.16) and given as `cells`.
- **Placing.** Each object is matched against the scene for position and
  scale; the sheet's common mapping, taken from the objects that matched
  surely, places the sparse ones. Arrival order is not depth: which object is
  in front is read from the scene, pair by pair. Every object gets an opaque
  backing in the paper colour, its outline filled, so what is behind it does
  not show through; an outline the cell cut through is closed along the cut.
- **Measured, then checked by eye.** Placements, depth and the assembly's
  agreement with the scene (coverage, spill, ink no object accounts for) are
  reported, and each slide's check picture shows the scene beside the placed
  objects. A wrong measurement is corrected in the storyboard, never by
  editing output: `box` (the object's box in the scene, read off the grid),
  `place`, `from_scene` (the object taken from the scene itself, where the
  sheet drew its parts in another arrangement), `front`/`back`, `clip`,
  `backing: false` (open line work drawn over something).
- **Tracing.** Each object is traced in colour from its cell, enlarged three
  times first, with short dead ends kept and lighting left unflattened: at
  atlas scale the tracer's defaults turn hair to blobs, cut the tail off a p,
  and hollow a solid shape. Each trace is scored against its object's ink as
  an SVG viewer paints it.
- **Traced elsewhere.** An object that must look right up close may name an
  SVG of its own cell (`svg`), traced by the trace-by-agent skill or by hand.
  It replaces the object's trace: drawn in the cell's coordinates, it is
  shifted by where the object's ink sits in the cell, its paper background
  is dropped, and it is clipped to the object's outline, so it hides nothing
  but what its backing hides. It is
  scored by whatever made it, not here.
- **Timing.** Times are words or milliseconds. *high* (250 ms) is the gap
  between objects while a scene builds and the default; *medium* (750 ms) is
  a longer gap before an object the eye should go to, typically the last, the
  anomaly that pulls the eye; *low* (5000 ms) is the hold on a built scene
  and the default hold. A storyboard may redefine the three words. Objects
  fade in over 180 ms and a slide fades out over 500 ms, all on one clock, and
  the cycle repeats.
- **Output.** One SVG: every object a group named `<slide>.<object>`, CSS
  keyframes on one cycle, each slide clipped to its scene; under
  `prefers-reduced-motion` nothing moves and the first slide shows finished.
  Each slide's finished scene is also a still.

*Enforced by* tests/test_animation.py (a drawn fixture sheet whose positions
are known: cells, placement within 4 px and 0.02 of scale, depth measured
against arrival, the assembly against the scene, a solid shape tracing solid,
a cut outline closing, the tempo words and the timeline, the SVG's names and
clock). *Breaks:* each seen red under a deliberate break (depth reversed,
high set to 300, flattening on, edge closing off, registration off),
2026-12-16. *Not enforced:* that a real atlas assembles without corrections;
on the seven sheets of the C6 homepage comic, 12 of 49 objects needed one.

### 3.13 Output
SVG: full document, or bare fragment for embedding, with control over
background, precision, and id namespacing to avoid collisions when inlined.
Raster at any resolution or physical size, with correct anti-aliasing.
PDF and EPS at exact physical dimensions with embedded or outlined fonts.
Export a subtree. Sprite sheets and frame sequences. Video and animated
formats. Resizing that is *reflow* where asked and *scale* where asked — a
figure retargeted from a slide to a column should be able to re-layout, not
merely shrink. Deterministic output, so a regenerated figure diffs cleanly.

### 3.14 Verification
The quality-measurement work already in the repository generalises here.

Legibility at final physical size: minimum type size, minimum stroke weight,
minimum feature separation. Contrast ratios against the actual background.
Colourblind simulation. Overlap and clipping detection. Off-canvas elements.
Unsatisfied layout constraints. Round-trip fidelity for traced art (existing).
Visual regression against a stored reference, with a diff image. Accessibility
metadata completeness.

**Done when** "is this figure correct" has an answer that is not "look at it".

### 3.15 Human-in-the-loop
The interactivity requirement: the author must be able to see what the design
process is doing, and steer it.

Live preview that updates as the scene changes. Annotated overlays: element
names, bounding boxes, anchors, constraints, z-order, style roles, the grid.
Pick an element visually and learn its name. Side-by-side and onion-skin
comparison of two versions or two style guides. A scene inventory in plain
language — what is in this figure, what styles it uses, what is wrong with it.
Contact sheets of variants. A preview at true physical size for legibility
judgement. Export of the annotated overlay so it can be discussed
asynchronously.

**Done when** a person can look at any intermediate state, name what they want
changed, and have that be a single instruction.

The grid view, the numbered candidates and the drawn back readings of §3.16
are the same pictures for a person as for a model: what one reads and writes
down, the other can check.

### 3.16 Reading by eye on a grid
How a model (or a person) places things in a source picture: the toolkit
draws, the reader looks and writes a reading (§2), the toolkit fits and draws
it back.

- **Grid view.** The source, or a region of it enlarged, under a see-through
  grid in the source's own pixel coordinates. The grid's numbers sit in the
  margins and never over the art. The step is chosen by the reader, every
  fifth line drawn stronger; brightness can be stretched for faint art.
  **Rulers** put a tick at every pixel in the margins, with the grid over the
  art kept sparse, so a position is read off the ruler rather than estimated
  between lines. **Tiles** draw one enlarged, ruled tile per item of a
  reading, with a thin cross where the reading puts it, so each position can
  be corrected on its own.
- **The reading procedure.** Look at the whole picture first, to find where
  things are and what will mislead (glare, labels, reflections, the edge of
  the frame), then at regions enlarged until one grid step is about the size
  of the thing being placed.
- **Numbered candidates.** What the toolkit can find by measurement (traced
  strokes and regions, long straight edges, closed contours) drawn each in a
  distinguishable colour with its number, so the reader chooses among them by
  number. Finding is the toolkit's; choosing is the reader's.
- **Fit.** Each shape in a reading is moved onto the ink it describes: a
  point to the centre of the mark it sits in or the nearest centreline, a
  polyline onto the traced path it follows, the sides of a four-sided shape
  onto fitted straight edges, a row of points declared regular onto an evenly
  spaced straight row. The fit reports how far each shape moved. A shape with
  no ink within a stated distance is reported as unfit, never moved to the
  nearest thing.
- **Draw back and second look.** A reading, or its fit, drawn over the source
  with every item numbered. For a regular row, the second look also draws a
  mark one step past each end of the row and the row moved half a step, so a
  reading that is off by one item, or placed on the gaps between the items,
  is visible.

**Done when** a model that has not seen the picture before places every named
shape and can show its placement drawn back for checking, and its distance
from a person's placement of the same shapes is measured against that
person's own repeatability on a stored set of reference pictures.

### 3.17 Correcting a trace by eye
A trace is judged the way a reading is (§3.16): the toolkit draws what it
made against what it was given, the reader looks, and says by number what to
change. The tracer's settings are a starting point, not a verdict, and the
same picture may need different settings in different places.

What goes wrong is mostly not the shapes but how they meet. Measured on the
scientist of the C6 comic (2026-12-16), traced in colour: the hair, one black
in the drawing, was split into two near-identical inks (#1e2326 and #0b0d0f)
and came out as 36 regions under 472 strokes; 350 pixels showed paper where
the drawing has ink, 99% of them within 2 px of an edge in the drawing and
1 px deep (the seams between abutting regions, which a viewer antialiases
separately: white lines in hair, white halos round coloured fills); 486
pixels showed ink where the drawing has paper; and the pupil was missing.

- **Diff view.** The trace, painted as an SVG viewer paints it, over the
  source on the grid view, coloured by what is wrong: paper where the source
  has ink (seams, dropped pieces), ink where the source has paper (bulges),
  and a band where a traced edge lies near the source's edge but not on it
  (by default between 1 and 3 px off). Every piece is numbered. The view
  reports a score per zone of a stated grid and per piece, so a change of
  settings or an edit is judged by numbers as well as by eye.
- **Path view.** Only the traced paths, each anchor point numbered and its
  handles drawn, over the source's measured edges (§3.16's numbered edges) in
  a second colour, so a curve that cuts a corner, overshoots, or carries more
  anchors than its shape needs is seen and addressed by number.
- **Settings by zone and by piece.** Every tracing setting (number of inks
  and which inks, how far a curve may stray, corner angle, enlargement, gap
  closing, pruning, lighting flattening) may be given for a zone read off the
  grid, for a part, or for one object of a storyboard (§3.12.1), overriding
  the picture's settings there. A zone is retraced on its own and its pieces
  replace the ones inside it.
- **Pathfinder.** Edits on numbered pieces, written as a correction (§2):
  - *merge inks*: two inks become one, and the regions of the two that touch
    become one region (one black, not a patchwork);
  - *unite*: pieces become one region;
  - *subtract*: one piece cut out of another, as a hole (a highlight punched
    through hair);
  - *trap*: where a region meets one painted above it, it runs under that
    region's edge by a stated width, so no seam can show between them;
  - *absorb*: a sliver joins the neighbour it shares the longest edge with;
  - *convert*: a stroke becomes the region it covers, or a thin region its
    centreline stroke;
  - *delete*.
  Each edit names the pieces it acts on and reports how many pixels it
  changed the diff view by.
- **Defaults that remove the commonest faults.** Inks closer than a stated
  colour distance are merged before tracing, and trapping is on when a
  coloured trace is written, so most seams and halos never reach the reader.
  Both are reported and can be turned off.
- **The procedure.** Trace with the defaults; look at the diff view whole,
  then zone by zone enlarged; fix what the defaults left, first by settings
  for a zone, then by pathfinder edits; look again. Stop when the diff view
  shows no seam and no dropped piece the reader can see at the picture's
  intended size, and say what remains.

**Built (2026-12-16).** What the measurements led to, beyond the list above:

- **Outline tracing.** The largest gain was not an edit but a way of tracing:
  `mode: "outline"` traces every ink as filled shapes on its true edge, the
  way an illustration program traces, instead of line work as stroked
  centrelines. Coloured inks are grown `under` pixels (default 2) beneath the
  darkest ink and painted first, the darkest on top, so a coloured fill can
  never show a seam against its outline; an edge pixel belongs to an ink only
  where it is at least half that ink along the paper to ink line, so text is
  not made bold. Object tracing for a storyboard uses it by default, at twice
  size. Over the 49 objects of the C6 comic, against the centreline trace at
  three times size, measured by the diff view: missing ink 2,056 to 124,
  added ink 535 to 0, wrong colour 678 to 2, near edges 3,601 to 918; the
  SVG 1 MB to 319 KB, tracing 53 s to 7 s. Outline traces carry a trap of
  half a pixel, not one.
- **Inks.** Merging is measured in true Lab (OpenCV's 8 bit Lab stretches
  lightness by 255/100, which put the scientist's two blacks 30 apart instead
  of 11.6). A pixel deep inside a shape is given to the nearest ink by
  colour; only the antialiased fringe is given by its distance to each paper
  to ink line. Otherwise a flat grey, which lies on the paper to black line,
  was split between grey and black by the picture's grain and came out
  riddled with holes.
- **The diff view's counts** leave out the source's own antialiased edges,
  which are blends in the source too, of ink with paper or of one ink with
  another: a fault is counted at least a pixel inside, and colour is judged
  a pixel away from any edge. Before this, the 1 px blend where orange meets
  its outline counted as 1,239 pixels of wrong colour.
- **Commands.** `diff IMAGE PIECES` draws the diff view and prints the counts,
  the worst pieces and the worst zones; `paths IMAGE PIECES` the path view;
  `correct IMAGE PIECES CORRECTION` applies a correction
  (`lineart.correction/1`) and prints each edit's change in the counts;
  `correct --template` prints an empty one bound to the pieces; `animate
  --export SLIDE.OBJECT` writes one storyboard object's picture and pieces to
  correct. In a storyboard an object's `trace` gives its settings and its
  `correction` names a correction file, applied when the comic is built.
- **Edits added to the list:** *recolor*, with `"source"` taking the
  picture's own colour inside the piece, which on a hole fills it (a grey
  patch the tracer took for paper); and *retrace*, a zone traced again with
  other settings, in which pieces wholly inside the zone are swapped whole
  and only a piece across its edge is cut there and refitted.

**Done when** the C6 comic's objects trace with no paper showing through ink
except along the outer edge of the drawing (the scientist's: from 350 pixels
to under 20), the scientist's hair is one region with its two highlights as
holes, a correction written against one trace is refused against another,
and every edit's effect is a number in the diff view. *Enforced by* tests on a
drawn fixture with abutting regions of near-identical inks, a highlight and a
small dot, each test seen red under a deliberate break before it is relied on.

**Met (2026-12-16)**, measured by the diff view: the bench scientist (the
one measured above) traces with 9 pixels missing, all along the bottom edge
where her picture is cut off, none added, and two inks; the plates
scientist's hair is one region whose holes include its two highlights (the
region is all her connected black, so it has 14 holes in all), and the grey
patch at her elbow that the tracer left as a hole is filled by a one edit
correction (missing 51 to 12); that correction was refused once the tracer
changed and was rewritten against the new pieces. The comic's seven slides
are off by 87 pixels in all. `tests/test_correction.py` (20 tests) runs on a
drawn fixture with grain; each of 14 deliberate breaks (merging off, interior
pixels by line, the hash unchecked, no trap, outline mode ignored, the wrong
colour threshold out of reach, each edit disabled in turn, the diff blind to
missing ink) turned at least one test red.

---

## 4. Cross-cutting requirements

- **Determinism.** The same inputs produce byte-identical output.
- **Provenance.** Each element records its origin — traced from a file,
  generated from data, instantiated from a glyph, hand-placed.
- **Composability.** Every operation is usable on its own and in sequence;
  nothing requires a session or hidden state.
- **Introspection.** The toolkit can describe its own capabilities, a glyph
  library's contents, and a style guide's tokens.
- **Failure is explicit.** A constraint that cannot be met, a label that will
  not fit, a colour outside the palette — reported, never silently absorbed.
- **Units are never ambiguous.** Every length carries a frame and a unit.
- **Scale independence.** A figure is authored once and correct at slide,
  column, and poster size, with the differences declared rather than redone.

---

## 5. Suggested build order

Sequenced so that each phase is independently useful.

1. **Scene, elements, naming, output.** The spine: a scene you can build,
   address, and export. Retarget the existing tracer to emit named elements:
   the grid view and numbered candidates of §3.16 first, then naming (§3.10).
2. **Measurement and inspection.** The single largest gain over free-handed
   SVG, and a prerequisite for everything that places things well. Includes
   readings, their fit and the second look (§3.16), and correcting a trace by
   eye: the diff and path views, settings by zone, the pathfinder (§3.17).
3. **Primitives, text, and typography.** Enough to draw a figure deliberately.
4. **Anchors and relations.** Where iterative editing stops being destructive.
5. **Human-in-the-loop preview and overlays.** Feedback loop; makes every
   later phase faster to develop and to use.
6. **Style guides and linting.** Consistency across a set of figures.
7. **Layout and composition.** Multi-panel figures and connector routing.
8. **Glyph libraries.** Starting with the molecular-biology set.
9. **Data to graphics.** Publication panels from data.
10. **Diagram constructs.**
11. **Animation and staged reveal.**
12. **Verification suite.** Grown throughout; consolidated here.

Phases 1–5 are the minimum at which the toolkit is better than writing SVG by
hand. Everything after that is reach.

---

## 6. What this replaces

The package began as phase 0: a high-quality tracer with round-trip
measurement, a labelled corpus, and a style-free SVG emitter. Since then the
grid view, numbered candidates (pieces and edges), naming, readings, their
fit and the second look of §3.10 and §3.16 have been built, and the staged
comic of §3.12.1 (atlas sheets to one animated SVG), and correcting a trace by
eye (§3.17). The scene model of phase 1 is not built. Phase 0 survives as
§3.10 (ingest) and §3.14 (verification), and its measurement discipline —
every claim backed by a number, every rejected approach recorded — is the
standard the rest of the toolkit should be held to. See
[design-log.md](design-log.md).
