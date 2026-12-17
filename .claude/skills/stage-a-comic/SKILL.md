---
name: stage-a-comic
description: Turn atlas sheets from an image model (one sheet per slide, crop-marked cells, cell 00 the finished scene and each later cell one object) into one looping animated SVG in which each slide's objects appear in sequence, the scene holds, then clears. Use for comic-style staged builds, homepage explainers, or any "objects appear one after another" animation made from drawn pieces.
---

# Stage a comic from atlas sheets

A staged comic is slides whose objects appear one by one, hold, then clear.
The pictures come as atlas sheets; the toolkit cuts them, places each object
in its scene, reads depth from the scene, traces every object, and times it
all on one clock (docs/spec.md, section 3.12.1). Your part is the storyboard,
and checking every measurement by eye before trusting it.

Run commands from the repository root as `bin/lineart-trace ...`.

## Ask for the sheets this way

One sheet per slide. Cell 00 is the finished scene; cells 01, 02, ... are
the objects in the order they should appear, each drawn at roughly the scene's
size and where it sits in the scene. Every cell framed by four L shaped crop
marks. Ask for clean flat line art, not shading: it traces cleanly.

## The procedure

1. **Cut each sheet and count its cells.**

       bin/lineart-trace atlas SHEET.png -o cells/ --view cells.png

   Look at `cells.png`. Count the cells on the sheet yourself; the marks an
   image model draws are uneven and a sheet can cut into fewer cells than it
   has (two rows merged into one tall cell). If the count is wrong, read the
   cell boxes off the grid (`bin/lineart-trace grid SHEET.png --ruler`, see
   the read-by-eye skill) and put them in the storyboard as `cells`.

2. **Write the storyboard.** One slide per sheet, objects in cell order, each
   with a dotted name of what it is (`scientist`, `speech`, `tube-rack`):

       {"schema": "lineart.storyboard/1", "title": "...", "frame": [960, 600],
        "slides": [
          {"name": "request", "sheet": "sheets/1-request.png", "expect": 8,
           "objects": [{"name": "scientist"}, {"name": "chair"}, ...,
                       {"name": "speech", "after": "medium"}]}]}

   Always give `expect` (the number of cells, scene included): a sheet that
   cuts differently then fails instead of animating the wrong pieces.

3. **Time it in words.** `after` is the wait before an object appears,
   `hold` the wait once the slide is built:

   - `high` 250 ms: the default gap between objects while a scene builds.
   - `medium` 750 ms: before an object the eye should go to, usually the
     last one, the anomaly that pulls the eye.
   - `low` 5000 ms: the default hold on a built scene before it clears.
   - or milliseconds (`400`). `"with": true` appears with the one before.
     A storyboard's `tempo` block may redefine the three words.

4. **Build, with the check pictures.**

       bin/lineart-trace animate storyboard.json -o comic.svg --checks checks/ --stills stills/

   The report gives, per slide, scene coverage, spill, unaccounted ink, how
   many pixels the traces are off by and which object most, the depth order,
   and each placement's scale and match score. A match score under about 0.5
   is a placement to look at.

5. **Look at every check picture.** Each is the scene beside the placed
   objects. Things to look for, and their correction on the object:

   | You see | Correct with |
   |---|---|
   | an object in the wrong place or size | `"box": [x0, y0, x1, y1]`, its ink's box in the scene read off the grid |
   | still wrong after `box` | `"place": [x, y, scale]` |
   | the sheet drew the object's parts in another arrangement (a tick and a cross further apart) | `"from_scene": [[x0, y0, x1, y1], ...]`, taken from the scene itself |
   | an object behind something it should be in front of (a pipette in a hand) | `"front": true` or `"back": true` |
   | a grid or open line work hides what it is drawn over | `"backing": false` |
   | an object drawn with parts the scene does not show | `"clip": true` |

   Draw the scene under a 20 px grid (`bin/lineart-trace grid scene.png
   --step 20`) to read boxes. Rebuild and look again until every slide
   matches. Never edit the SVG.

6. **Correct the traces that are off.** For an object the report names,
   write its picture and pieces out and look at where the trace differs:

       bin/lineart-trace animate storyboard.json --export SLIDE.OBJECT -o work/
       bin/lineart-trace diff work/SLIDE.OBJECT.png work/SLIDE.OBJECT.pieces.json -o diff.png

   Red is ink the trace misses, magenta ink it adds, orange the wrong colour,
   yellow an edge 1 to 3 px off. Enlarge the worst zone (`--region`), and
   `paths` to see the curves and their anchors. Then, in order of preference:
   give the object other tracing settings (`"trace": {...}` on the object),
   or write a correction by piece number (`correct ... --template`, then
   edits such as `{"op": "recolor", "pieces": [3], "color": "source"}` for a
   grey patch the tracer left as a hole), check it with `correct ... --view`,
   and name it on the object as `"correction": "corrections/x.json"`. A
   correction is refused once the trace it was written against changes;
   export again and rewrite it.

   When an object must look right up close, not only right from a distance
   (a character the slide is about), trace its cell with the `trace-by-agent`
   skill instead: it returns that object's SVG with each part a proper path.
   Its cell is `cells/cell-NN.png` from step 1. Name the SVG on the object as
   `"svg": "traced/scientist.svg"`: the animator puts it where the object's
   ink sits and clips it to the object's outline. Leave the animator's own
   trace for text, for a cell holding several separate pieces, and for flat
   solid marks; the tracing skill does not suit those yet.

7. **Watch it play.** Open the SVG in a browser and let it run through one
   whole cycle. Seeking paused CSS animations in a browser can leave ghosts of
   an earlier slide on screen; judge by playing, not by seeking.

## What goes wrong

- **A sheet cuts into the wrong number of cells.** Give `cells` read by eye.
- **Sparse objects (a shelf, an arrow, a grid) place badly alone.** The
  sheet's common mapping usually fixes them; when it does not, `box`.
- **Text or hair looks rough.** Objects are traced in outline mode at twice
  size; if a specific object is still rough, the sheet's drawing is too
  small: ask for that object larger.
- **White lines in hair, halos round fills.** These were seams between
  abutting shapes; outline mode and merged inks remove them. If one shows,
  the diff view finds it as red along an edge.
- **A solid shape comes out as an outline.** Object tracing does not flatten
  lighting; if you trace by hand, pass `flatten=False`.
- **The file size.** Seven slides come to about 380 KB.
