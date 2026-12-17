"""The comparison: lineart-trace's own outline trace of the whole scene."""
import os, sys
sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", ".."))
import cv2, numpy as np
from lineart_trace.compose import trace_patch
from lineart_trace import trace
img = cv2.imread("scene.png")
paper = tuple(int(v) for v in np.median(img.reshape(-1, 3), axis=0))
res = trace_patch(img, paper)
s = res.to_svg() if hasattr(res, "to_svg") else trace.to_svg(res)
open("out/outline-scene.svg", "w").write(s)
