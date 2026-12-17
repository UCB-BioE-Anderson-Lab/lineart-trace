---
name: trace-by-agent
description: Trace a drawn figure (line art with flat colour) into clean, structured SVG by deciding its structure yourself and letting the toolkit fit the geometry. Use when an automatic trace is not good enough and the result must look like the drawing up close, with every element a proper path: lines as strokes, filled marks as shapes, colour areas sharing their borders.
---

# Trace a figure by agent

The toolkit fits geometry; you decide structure. You cannot draw a path that
lands on the ink to a tenth of a pixel, and the toolkit cannot tell an eyebrow
from a line or know that an eye sits inside a face. So the toolkit finds every
line in the drawing and optimises it against the ink's edges; you look at the
drawing and say what each thing *is*, and then you review every element until
each one is right.

This skill takes one picture of one object and returns its SVG. It suits
drawings in ink with coloured areas between their lines (a person, a plant,
an instrument, a diagram) and their lettering (give every word a `text`
block). A cell may hold several separate pieces (a label, an arrow, an icon):
every piece is traced. It does not suit these yet, so leave them to the
animator's own trace: a figure cut open by the cell's edge (its open parts
get no areas); coloured line art and flat solid marks (their strokes are set
aside as the edge of a mass, always drawn near black). Getting the
picture is not its job: a storyboard or atlas sheet is cut into cells by the
`stage-a-comic` skill, which hands each object's cell here when the object
must be traced well.

Experimental: the tool is `experiments/agentic-trace/agentic.py` and the
findings behind it are in `docs/agentic-tracing-findings.md`. Run it with the
lineart-trace environment's python, from `experiments/agentic-trace/`.

## Think of the drawing as nested dolls

Draw from the outside in. The scene holds the figure; the figure's dark
silhouette holds the areas its lines divide it into (coat panels, shirt,
skin, hair highlights); an area holds the shapes and lines inside it (the
face's skin holds eyes, brows, nose, mouth); a shape can hold more. Every
element is one of three kinds:

- **line**: a stroke of even weight, drawn as a centre path with a width
  (the edges of a coat, a sleeve fold, a jaw).
- **shape**: a filled mark that is not a line, even if it looks thin: an
  eyebrow that tapers, an eye with its pupil, lashes, a nostril.
- **area**: a region of colour bounded by lines (a coat panel, the shirt,
  the skin). Areas are cut from the figure by its lines, so neighbours share
  their borders exactly.

Solid ink that is neither (a mass of hair) is the dark silhouette showing
through; it needs nothing of its own.

## The procedure

1. **Trace the figure alone, from its own picture.** If the figure comes from
   a storyboard or atlas sheet, use its own cell, never a composite scene
   where other objects overlap it. Cut sheets with
   `bin/lineart-trace atlas SHEET -o CELLS`.

2. **Prepare.**

       python agentic.py prepare IMAGE WORK

   This finds every line, joins lines that run on through a junction,
   rebuilds corners, optimises each line's anchors, handles and width against
   the ink's edges, and makes each junction one shared point. It takes about a
   minute. Lines that only follow the soft edge of a solid mass (the blur
   round the hair or a filled shirt) are set aside, and it says how many. It
   writes `WORK/labels.png` (every line `L#`, area `Ax_y` and leftover ink
   shape `Xx_y`, numbered over the faded drawing, at 3 times the source's size, with
   a ruler in source pixels along the top and left), `WORK/decisions.json`
   (empty), a first `WORK/out.svg`, and `WORK/elements.json` (every element
   with its kind, parent and box). Line ids are fixed once `prepare` has run.
   Area, shape and leftover ids are named by a point inside them
   (`A166_130`, `S182_105`), so they stay the same from build to build
   unless the element itself changes; `solo` lists the current ids if you
   give it one that is gone. Each line's fitted width (`w`) and colour are in
   `elements.json`.

3. **Look before deciding.** Open `labels.png`. Then look at every part with
   detail in it, enlarged, beside the current trace:

       python agentic.py look WORK X0,Y0,X1,Y1

   `look-X0_Y0_X1_Y1.png` shows the source and the trace side by side on the same grid.
   Read coordinates off the grid's numbers, never by guessing from the whole
   picture. Faces, hands and anything small need this; do not decide them
   from `labels.png`.

4. **Write the structure in `WORK/decisions.json`.**

       {
         "outline": "auto",
         "areas":  {"skin": [x, y]},
         "shapes": [{"name": "eyes and brows", "parent": "skin",
                     "boxes": [[x0, y0, x1, y1], [x0, y0, x1, y1]]}],
         "cut":    [[x0, y0, x1, y1]],
         "drop":   ["L12", "X3"],
         "walls":  [[[x, y], [x, y]]],
         "line_parent": {"L7": "skin"},
         "line_style": {"L32": {"width": 1.8, "colour": "#1d2022"}},
         "keep_areas": [[x, y]],
         "keep_lines": ["L12"],
         "text":   [{"text": "Digest", "boxes": [[x0, y0, x1, y1]]}],
         "paths":  [{"name": "tube 1", "anchors": [[340.5, 172.5], [343.3, 196.5],
                     [348.3, 202.2], [353.3, 196.5], [356.1, 172.5]],
                     "stroke": 2.3, "fill": "auto", "symmetric": true,
                     "replaces": ["*"]}]
       }

   - `paths`: connect the dots. A drawn object (a tube, a rack, a bottle, a
     rim, a box, an arrow, a bubble) is a few anchors placed where its
     contour turns, its curves tuned to the pixels by `refine`. Use it
     wherever the trace comes out wobblier or more detailed than the drawing:
     a drawing's curves are few and smooth, a pixel chain's are many.
     - **Choose where by eye; take the numbers from `measure`.** Reading
       coordinates off a `look` grid is 1 to 3 px off, and `refine` moves an
       anchor only 1.5 px. `python agentic.py measure WORK x0,y0,x1,y1` on a
       thin strip across the lines gives each line's centre and width there.
       A pixel at column i spans x = i to i + 1, so a line whose darkest
       pixel is column 120 is centred near 120.5. Take stroke widths from
       `measure` too: blurred ink looks wider than it is.
     - **How many.** One anchor where each curve begins and ends, one at
       each end of an open line. A circle: 4; a large circle or a flat
       ellipse: 8. A round end (the base of a tube): 3. A long arc between
       two corners needs one in its middle. Put an anchor where the curve
       changes, not where another line crosses it (an anchor on a rack's edge
       bends the tube's wall there).
     - **Corners and straight edges.** A third value marks an anchor:
       `[x, y, 1]` a corner, where the path may turn sharply; `[x, y, 2]` a
       corner whose segment to the next anchor is straight. Anything made of
       straight edges (a box, a tab, an arrowhead, a frame, a bracket) is
       `"straight": true`: its anchors are the polygon's corners, every edge
       stays straight, and `"radius": 2.5` rounds every corner by that much
       (tuned by `refine`). A rounded rectangle is 4 anchors, straight, with
       a radius.
     - **Symmetry.** `"symmetric": true` makes the path its own mirror image
       about an upright line: give the anchors in mirror pairs (in an open
       path the first pairs with the last); one on the axis comes out level.
       Do not use it where the drawing tilts.
     - **Style.** `"closed": true` joins the last anchor to the first.
       `"stroke"` is the outline's width (0 for none); `"colour"` its colour
       (the darkest ink round it if not given: give it when a coloured area
       lies beside the line); `"fill"` a colour, `"auto"` for the commonest
       colour inside, or left out for none. A colour you give is kept; `fix`
       keeps others as given: `"fix": ["width"]`, `["anchors"]`,
       `["radius"]`. `"slack": 3` lets the anchors move that far, when you
       know your placing is rough.
     - **Order and replacing.** Paths are drawn in the order given, over the
       trace and under the text, so list what is behind first (the rack,
       then each tube's body, its rim, its lip). `"replaces"` takes elements
       out of the trace by id, or `"*"` for all of it. The trace's
       silhouette, `her`, also draws every dark line's ink: replacing a line
       but not `her` leaves the old line drawn under the new one, so redraw
       the whole cell with `"*"` where you can.
     - **What paths do badly.** One width per path: a brush stroke whose width
       changes along it (a leaf) is better left as the trace's filled shape.
       Small notches and textures likewise.
     - Judge a path only after `refine`: straight from `build` its curves are
       a first guess.

   - `text`: every word or run of lettering, as one block per label with a
     box per line of it, and the words it says. Its letters are traced as
     shapes, holes and dots kept, in the text's colour, over a patch of the
     colour behind them that fills the box wherever the drawing is; light text on a coloured box
     works the same as dark text on paper. Lines inside the box are taken out.
     Keep each box round whole letters (descenders and dots too) and clear of
     any line or outline that is not lettering (a speech bubble's edge, a
     box's frame), or the patch hides it; `build` warns when letters run
     across a box's edge. Text on a small coloured shape (a numeral on a
     disc) needs its box inside the shape, so the shape's colour is the
     commonest one in it. Several lines of one label are one block, a box per
     line, the words with `\n` between lines; a line may take two boxes to
     step round something beside it. Look for a seam where the patch meets
     the colour round it; `"ground"` sets the patch's colour and `"colour"`
     the letters', where the tool picks them wrong. Never trace lettering as
     lines or shapes. For a cell that is only text, skip the review of areas:
     check each block's letters in `look`, a narrow region at a time.

   - `areas`: name the areas that hold other elements, by a point well inside
     each (on the skin, not on a line). Unnamed areas are still drawn. When a
     line divides what is really one area (the nose line cuts the far cheek
     off the face), give several points: `"skin": [[x, y], [x, y]]` makes the
     areas under them one.
   - `shapes`: every filled mark that is not a line, with a box round each
     part of it (one box per eye with its brow is usual) and the area it
     sits in (`"parent": null` hangs it from the figure itself). A shape
     keeps its own outline even where it reaches past its parent (an eye on
     the edge of the hair is still the face's). The ink
     inside the boxes, faint grey ink too, becomes the shape; lines mostly
     inside a box are removed, so do not let a box swallow a line that is a
     line (keep the nose out of an eye's box). "Mostly inside" means 60% of
     its length, so moving a box edge by 1 px can let a line back out (a lid
     drawn as a grey line over the eye): after changing a box, check the tree.
     A shape takes the colour of its darkest ink; give `"colour": "#7c7876"`
     to set it (a grey lip). A mark of even weight, even a short one, is a
     line: leave it as a line. If a shape comes out empty,
     `build` warns and keeps its lines.
   - `cut`: boxes where a shape touches a solid mass and must be freed from
     it (an eye that touches the hair). Everything in a cut box stops being
     part of the mass, so a cut box that reaches into the hair hands that hair
     to the shape: keep it tight round the shape. The shape still takes its
     ink from its own boxes; the cut only decides which ink is not hair.
   - `drop`: any element that is not real: a line on a soft edge that
     `prepare` did not set aside, a spur, a fragment, a leftover shape that
     duplicates an area.
   - `walls`: lines of your own, in source pixels, that split an area the
     drawing's lines leave merged. Areas are divided by the lines' centre
     paths, not by their ink, so two areas leak into each other wherever two
     line ends stop short of meeting, even when the ink looks closed (the end
     of the mouth line and the hair, with the hand under the chin beyond).
     Walls are not drawn; they only divide. `build` warns about every area
     that looks like several regions joined through narrow necks, gives each
     neck's place, and writes `merged-ID.png`: the area's parts in colour and
     the paths that join them in red, with a ruler. The red path is the leak;
     it often runs along a line rather than across a gap, so the given place
     is only one point on it. If the regions are separate things in the
     drawing, put a wall along or across the red path, from the ink of one
     line to the ink of the other, so that it cuts the whole path. When the
     red path runs the length of a line, put a straight wall along that
     line's centre. A wall may be a polyline, but a straight one is usually
     better. The leak is where the red path is narrowest between two parts;
     where it only follows the edge of one part, it is not the leak. If a
     named area's points do not cover all its parts, it still warns. If they are one thing, give the area a
     name with a point in each part and the warning stops. `build` also warns
     when a wall splits nothing (it did not reach from line to line) and when
     it cuts a small piece off one side (it cut the tip off an area: move it).
   - `line_parent`: a line that borders two named areas goes to one of them;
     move it if the tool chose wrong (the jaw belongs to the skin, not the
     neck).
   - `line_style`: a line whose fitted width or colour is wrong (a black
     finger line fitted thin and grey). Measure the width in `look`.
   - `keep_areas`: points in a small region that must stay paper, where the
     tool has drawn it as ink (a thin gap between fingers). Regions smaller
     than about 1.5 square source pixels cannot be kept, and `build` says
     when a point keeps nothing; note those in the review.

   Two names whose points fall in one area get a warning: that area is
   merged, so wall it before naming its parts. A shape far from its parent
   gets a warning; one that only reaches past its parent's edge does not.
   Lines that run on top of each other get a warning too: drop the fragment,
   unless it carries the other line into a junction. When you have checked a
   flagged line and it is real, list it in `keep_lines` and its warning
   stops.

   Leftover shapes (`X`) are ink no line or shape covers, usually where three
   or more lines meet. Keep them when they are real ink; drop one that
   duplicates an area or a shape.

   Then build:

       python agentic.py build WORK

   It prints the tree: what is in the scene, in the figure, and in each named
   area, then any WARNING. Read every warning and act on it; check that each
   thing is where you meant.

5. **Review every element.** This is the main part of the work, not a final
   check. A trace that scores well can still be wrong in what its paths *are*:
   an eyelid glued onto the nose line, a pupil counted as part of the hair, a
   brow that is really the edge of a hole. No score sees those; only looking
   does. Start from the elements with the most errors:

       python agentic.py score WORK

   `score.json` lists, for each element, the pixel errors inside its box,
   worst first for its size (a big area or a long outer line collects the
   fringe along all its edges, so its raw count says little); `errors.png`
   (3 times size, like `labels.png`) marks missing ink red, added ink magenta and wrong
   colour orange. Then look at each element alone:

       python agentic.py solo WORK L7 S0 A3

   `solo-ID.png` shows the source, the element over the source, and the
   element alone on grey, with a ruler in source pixels. Solo **every area**:
   an area that holds two things of the drawing (the face and the hand under
   the chin) is the most common fault, and it is only plain in the solo
   view. `look` writes `look-X0_Y0_X1_Y1.png`, so earlier views are kept. For each element, answer four questions:

   - **Is it one thing?** Not merged with a neighbour, not split in two.
   - **Is it the right kind?** Line, shape or area, as the drawing draws it.
   - **Is it in the right parent?** Inside the area it belongs to.
   - **Do its edges match?** In the solo view and in `errors.png`.

   Write one line per element in `WORK/review.md`: its id, its name or what
   it is, `pass` or what is wrong, and the change you made. Fix by changing
   `decisions.json` (a shape box, a cut, a dropped line, a named area) and
   rebuilding, then look at that element again.

   Review every named element and every element in the top of the score list,
   and look over every part of the figure with `look`. Each region with detail
   (face, hands) gets its own close look.

6. **Fit to the pixels.** When the structure is right, run

       python agentic.py refine WORK
       python agentic.py diff WORK [x0,y0,x1,y1]

   `refine` moves every anchor point, each line's width and each element's
   colour until the trace, drawn as a browser draws it, differs as little as
   it can from the source, pixel by pixel; a path's anchors move only a
   little, and its directions and handle lengths take the rest. It prints the mean colour
   difference before and after. It only moves what is there: a missing line,
   a line drawn twice or a wrong area is still yours to fix in
   `decisions.json`, and a rebuild discards the fitting, so refine last.
   `diff` shows source, trace, the two laid over each other, and their
   difference (red where the trace is darker, blue where it is lighter) and
   lists the elements along the most difference. A red or blue band that runs
   the length of a line is a structural fault: look at it, fix it, rebuild,
   refine again. Both measure the source's edges as they are, soft: they
   blur the trace to the same softness first (`softness.json` in the work
   folder holds how much), so a clean line where the drawing has one scores
   as well as it should. A faint even fringe along every edge, both sides,
   is the source's sharpening halo, not a fault.
   When the number and your eye disagree (the trace follows the pixels'
   bumps more closely; the paths are cleaner and true to the drawing), the
   drawing wins: deliver the cleaner one and say so in the review.

7. **Done** when every element you reviewed passes or has a written reason
   why it cannot (say what tool is missing), the final `diff` shows no band of
   red or blue along a line, only a faint fringe at edges. Report:
   `WORK/out.svg`, `WORK/review.md`, the mean colour difference before and
   after `refine`, and what you could not fix.

## Notes

- The score's renderer is simple (no antialiasing), so wrong colour counts a
  thin fringe along most lines. Judge it by where it is, not by its total.
- Coordinates everywhere are source pixels.
- Lines are found and fitted for you; you never type a path. If a line is
  wrong, it is usually wrong in structure (merged, spur, really a shape):
  fix that. Only its width and colour can be set by hand (`line_style`).
- A short grey line inside a face (a far lid, a lower lip) is often really a
  shape: solo it, and if its weight changes along it, make it one.
- A mark is a line when most of its length is one weight, even if its ends
  taper (a fold in the coat). It is a shape when its weight changes along
  it (a brow thick at one end), or it is a filled form (a pupil, a lip).
- `outline: auto` takes every piece of ink in the cell, each with its own
  outer edge (crop marks at the cell's edge are left out); paper outside
  them is not traced. The score counts the whole picture, so a piece left
  out shows as missing ink.
