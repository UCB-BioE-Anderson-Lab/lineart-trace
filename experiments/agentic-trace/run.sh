#!/bin/sh
# Rebuild every version of the scientist the findings compare, in order.
# Run from this folder with the lineart-trace environment's python on PATH.
# The scene itself is not in the repository: put the picture to test here as scene.png.
# Then serve this folder (python -m http.server) and open measure.html for the pixel scores.
set -e
cd "$(dirname "$0")"
mkdir -p out
python make_outline.py
python run_opt.py          # optimiser on the lapel and jaw, from the fitter's curves
python run_hand.py         # the same from anchors placed by eye
python run_grow.py         # adding anchors where they help most
python run_all.py          # optimiser over all her lines   -> out/whole-opt.svg
python fix.py              # eyes, stubs, ends, leftover ink -> out/whole-fixed.svg
python junction.py         # junctions as shared points     -> out/whole-junction-pruned.svg
python elements.py         # eyes as shapes, divided areas  -> out/whole-elements.svg
python nested.py exact     # nested dolls, outside in       -> out/whole-nested-exact.svg
