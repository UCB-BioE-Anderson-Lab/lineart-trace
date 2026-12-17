"""A toolkit for making SVG vector art.

Today: centreline vectorisation of line art into SVG cubic Beziers, and
reading by eye and naming (the grid view, numbered pieces and edges, readings
and their fit, namings bound to their trace), and staged comics from atlas
sheets (atlas, compose, timeline, animate).
See docs/spec.md for the toolkit these are the first components of.
"""
from .binarize import (binarize, despeckle, flatten_background, has_chroma,
                       to_gray)
from .color import (Layer, ink_distance, ink_mask, paper_color,
                    separate_colors, to_hex)
from .fitting import corner_indices, fit_curve, smooth_chain
from .graph import Chain, build_graph, chain_length, prune_and_merge, skeleton_chains
from .metrics import compare, coverage, distance_stats
from .raster import flatten_cubic, flatten_path, rasterize, render
from .regions import region_contours, split_fills, stroke_width_of, thinness
from .thinning import crossing_number, neighbour_count, skeletonize, thin_redundant
from . import animate, atlas, compose, draw, edges, grid, naming, pieces, reading, timeline
from .trace import (FillPath, StrokePath, TraceResult, trace_file, trace_image,
                    trace_mask)

__all__ = [
    "grid", "draw", "edges", "naming", "pieces", "reading",
    "atlas", "compose", "timeline", "animate",
    "TraceResult", "StrokePath", "FillPath",
    "trace_file", "trace_image", "trace_mask",
    "binarize", "despeckle", "flatten_background", "to_gray", "has_chroma",
    "Layer", "paper_color", "ink_mask", "ink_distance", "separate_colors",
    "to_hex",
    "skeletonize", "thin_redundant", "crossing_number", "neighbour_count",
    "build_graph", "skeleton_chains", "prune_and_merge", "chain_length", "Chain",
    "split_fills", "region_contours", "stroke_width_of", "thinness",
    "fit_curve", "corner_indices", "smooth_chain",
    "rasterize", "render", "flatten_path", "flatten_cubic",
    "compare", "coverage", "distance_stats",
]
__version__ = "0.5.0"
