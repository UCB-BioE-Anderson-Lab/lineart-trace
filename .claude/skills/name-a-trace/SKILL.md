---
name: name-a-trace
description: Turn traced line art into named objects. Use when a bitmap drawing (a comic panel, a diagram, a coloured scene) has been or will be traced to vectors and its strokes and filled regions must become named parts such as person.hand.left, for animating, restyling or editing one object at a time.
---

# Name a trace's pieces into objects

A trace knows strokes and colours, not objects: one filled path can hold a
chair, a desk and a person's hair, with the face punched out of it as a hole.
Naming is how the pieces become objects. (docs/spec.md, sections 2 and 3.10.)

Run commands from the repository root as `bin/lineart-trace ...`.

## The procedure

1. **Number the pieces.**

       bin/lineart-trace pieces PICTURE -o pieces.json --view pieces.png

   Add the trace options you want (`--colors 0` for a coloured picture). Every
   stroke, every filled region and every hole in a region gets its own number;
   the file records its sha256. The report also says how many pixels painting
   the pieces separately differs from the trace; near zero is expected.

2. **Look at the pieces.** `pieces.png` draws every piece in its own colour
   with its number over the grid. A crowded picture needs regions:

       bin/lineart-trace grid PICTURE --pieces pieces.json --region X0,Y0,X1,Y1 -o zoom.png

   `--only 3,7,12` draws just those pieces, to check what one number is.

3. **Write the naming.** Start from the template, which has the hash, the
   count and every piece unnamed:

       bin/lineart-trace name pieces.json --template > naming.json

   Then add parts. Each part has a dotted lower case `name` and either
   `pieces` (numbers) or `inside` (an area read off the grid: `[x0, y0, x1, y1]`
   or a polygon `[[x, y], ...]`, taking every piece lying WHOLLY inside it).
   Where two areas both hold a piece the smaller wins, so a box round a face
   inside a box round the person gives the face its own part. Anything else on
   a part (for example `"arrive": 3`, the beat it appears on) is carried into
   the SVG as a `data-` attribute. List leftover pieces in `unnamed`, or write
   `"unnamed": "rest"` to say deliberately that everything else is unnamed.
   Write a `note`: what the picture is, in a sentence.

4. **Check and write the scene.**

       bin/lineart-trace name pieces.json naming.json -o scene.svg --resolved naming.resolved.json

   Every problem is listed and nothing is written if any exist: a piece named
   twice or left out, a bad name, an area holding no whole piece, or a naming
   written against a different trace. Keep `naming.resolved.json`: it holds
   the numbers, which is what a naming is.

5. **Check the picture did not change.** The report gives how many pixels the
   named SVG differs from the trace. The default layout, `layered`, puts part
   groups inside four paint layers (solids, holes, marks, strokes), so a part
   with pieces in several layers is a group in each. `--layout grouped` gives
   one group per part but can reorder painting (9568 pixels on the beach
   fixture against 450 layered); `--layout flat` keeps exact paint order with
   no groups. Select a part in the SVG as `[data-part="person.hand"]`, a
   subtree as `[data-part^="person."]`.

## What goes wrong

- Re-tracing with different options, or a newer tracer, renumbers the pieces.
  The naming is then refused with "redo the naming". That is deliberate: a
  scene is never assembled from numbers that moved underneath it.
- An area box read from the whole picture is usually a few pixels short and
  takes nothing; on the beach fixture three of sixteen did. Read areas from an
  enlarged view and leave a margin.
- A hole is a piece of its own and is painted in the background colour, so a
  face punched out of hair can be named and timed on its own.
