---
name: read-by-eye
description: Place things in a picture by reading them off a pixel grid and letting the toolkit fit them to the ink. Use when a model has to say WHERE something is in a raster image (wells in a gel, colonies on a plate, the corners of a frame, a point on a drawing, the sides of a shape, a circle, a row of evenly spaced items) and the answer must be exact pixel coordinates, not a description.
---

# Read by eye on a grid

You cannot measure a picture, but you can read a number off a ruler. The
toolkit draws; you look and write down what you see; the toolkit fits what
you wrote to the ink and draws it back so you can check it. Judging what a
thing is belongs to you. Placing it exactly belongs to the toolkit.
(docs/spec.md, principle 7 and section 3.16.)

Run commands from the repository root as `bin/lineart-trace ...` (or
`lineart-trace ...` where the package is installed). Every position you write is
in the SOURCE picture's pixels, read off the grid's margin numbers.

## The procedure

1. **Look at the whole picture first.**

       bin/lineart-trace grid PHOTO -o whole.png

   Open `whole.png`. Find where the things are, and what will mislead:
   glare, labels, reflections, the edge of the frame, faint areas. Do NOT
   write positions from this view. Measured on a 1254 px drawing, points read
   from the whole picture were more than 8 px out; the same points read from
   an enlarged region landed within 1 px.

2. **Enlarge each region until one grid step is about the size of the thing.**

       bin/lineart-trace grid PHOTO -o zoom.png --region X0,Y0,X1,Y1 --ruler

   `--ruler` puts a tick at every pixel in the margins; read a position off the
   ruler, not by guessing between lines. `--stretch` spreads the brightness
   for faint art. Repeat for every region with things in it.

3. **Write a reading** (JSON). Shapes, each with a `name`, a `type`, a
   `confidence` (high, medium, low) and a `note` when something is unusual:

   | type | fields |
   |---|---|
   | point | `at: [x, y]` |
   | row | `points: [[x, y], ...]` in order along the row, evenly spaced items |
   | polyline | `points` |
   | arc | `points`: start, a point on it, end |
   | box | `box: [x0, y0, x1, y1]` |
   | quad | `corners` (four, in order round it) or `edges` (four numbers from an edges file) |
   | circle | `center`, `r` |
   | ellipse | `center`, `rx`, `ry`, `angle` |

   Also write what you saw and judged NOT to be the thing: `exclude`
   (`at`, `r`, `why`: a reflection, a glint), `ignore` (`box`, `why`: ink on a
   lid, a label), and `conditions` (`kind`, `zone` or `"whole"`, `note`:
   blur, glare, fog). Set `"on": "edge"` for photographs, where things have
   boundaries rather than drawn outlines. The full format is in
   `lineart_trace/reading.py`.

4. **Fit it.**

       bin/lineart-trace fit PHOTO reading.json -o fitted.json --view fitted.png

   Each shape is moved onto the ink it describes, never farther than
   `--max-move` (8 px by default). The report says per shape: `fit`, `part`
   or `unfit`, and how far it moved. A shape that moved more than a couple of
   pixels was misread: go back to step 2 for it.

5. **Take the second look.**

       bin/lineart-trace grid PHOTO -o check.png --read fitted.json --region ...

   Fitted shapes are green (fit), amber (part) or red (unfit), with a grey copy
   where you read them. For a row there are also hollow rings one step past
   each end and small marks for the row moved half a step. If a real item sits
   under a ring, you missed one. If the half-step marks sit on the items better
   than the row does, you read the gaps between them.

   For single positions, `--tiles` gives one ruled tile per position with a
   cross where the reading puts it: correct each one off its own ruler.

## Choosing among candidates instead of describing

When the toolkit can find candidates by measurement, choose them by number:

    bin/lineart-trace edges PHOTO -o edges.json --view edges.png

numbers the long straight edges. A gel's four sides then become
`{"type": "quad", "edges": [2, 0, 5, 1]}` with `"edges": "edges.json"` at the
top of the reading; the first corner is where the last edge meets the first.

## What goes wrong

- An `unfit` shape is a report, not an error: there was no ink within reach.
  Reread it, enlarge more, or widen `--max-move` only if you are sure.
- A row is fitted in the order you listed it. Skip an item and every later
  one lands wrong; the second look is how that shows.
- A dark mark on light paper is the default. Light marks on dark (a gel under
  UV) need `--invert` on `fit`.
