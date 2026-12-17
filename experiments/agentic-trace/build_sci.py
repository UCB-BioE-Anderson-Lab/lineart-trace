import sys; sys.path.insert(0, ".")
from agent import Drawing, build_object, svg_of
# her rough outline, read off the grid by eye; the right side runs down the laptop's edge
poly = [(48, 292), (44, 250), (50, 205), (62, 170), (78, 132), (100, 96), (120, 62), (156, 44),
        (200, 54), (222, 96), (230, 150), (236, 168), (258, 198), (268, 196), (250, 283),
        (176, 283), (172, 292)]
if __name__ == "__main__":
    d = Drawing("scene.png")
    els, n = build_object(d, poly)
    open("out/agentic-sci.svg", "w").write(svg_of(els, d.w, d.h))
    print(n, len(els), "elements")
