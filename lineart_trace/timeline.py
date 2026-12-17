"""Timing for staged builds: a small vocabulary of tempo, and a timeline built from it (spec 3.12).

A staged build shows a scene's objects one after another, holds the finished
scene, then clears for the next. Timings are written as words or as numbers:

    high    250 ms   the default gap between objects while a scene builds
    medium  750 ms   a longer gap before an object, to make the eye go to it
                     (typically the last one: the anomaly pulls the eye)
    low    5000 ms   the default hold once a scene is built, before it clears

or a number of milliseconds (``400`` or ``"400ms"``). A storyboard may
redefine the three words in its ``tempo`` block; the defaults are J.
Christopher Anderson's, 2026-12-16 ("high, like .25 sec ... low like 5 sec ...
medium would be like 0.5 to 1 sec").

`build` turns a storyboard's slides into absolute times:

- an object appears ``after`` (default ``high``) the one before it, the first
  one ``after`` the slide starts; ``"with": true`` makes it appear with the one
  before it;
- every object fades in over ``appear`` ms (default 180);
- the slide holds ``hold`` (default ``low``) after its last object has appeared,
  then everything fades out over ``clear`` ms (default 500) and the next slide
  begins; after the last slide the whole cycle repeats.
"""
from typing import Dict, List, Union

__all__ = ["TEMPO", "ms", "build", "keyframes"]

TEMPO = {"high": 250, "medium": 750, "low": 5000}
APPEAR = 180
CLEAR = 500


def ms(value: Union[str, int, float, None], tempo: Dict[str, int], default: str) -> int:
    """A timing word or number as milliseconds; ValueError for anything else."""
    if value is None:
        value = default
    if isinstance(value, bool):
        raise ValueError(f"{value!r} is not a timing")
    if isinstance(value, (int, float)):
        if value < 0:
            raise ValueError(f"a timing cannot be negative ({value})")
        return int(round(value))
    v = str(value).strip().lower()
    if v in tempo:
        return int(tempo[v])
    if v.endswith("ms") and v[:-2].strip().replace(".", "", 1).isdigit():
        return int(round(float(v[:-2])))
    if v.replace(".", "", 1).isdigit():
        return int(round(float(v)))
    raise ValueError(f"{value!r} is not a timing: use high, medium, low or milliseconds "
                     f"(high {tempo['high']}, medium {tempo['medium']}, low {tempo['low']})")


def build(board: Dict) -> Dict:
    """Absolute times for every object of every slide, and the cycle length.

    Returns {"cycle": ms, "appear": ms, "clear": ms, "slides": [{"name", "start",
    "built", "end", "objects": [{"name", "at"}]}]}; `end` is when the slide has
    finished clearing.
    """
    tempo = dict(TEMPO, **{k: int(v) for k, v in board.get("tempo", {}).items()})
    appear = ms(board.get("appear"), tempo, str(APPEAR))
    clear = ms(board.get("clear"), tempo, str(CLEAR))
    t = 0
    slides = []
    for s in board["slides"]:
        start = t
        objs = []
        for o in s["objects"]:
            if o.get("with") and objs:
                at = objs[-1]["at"]
            else:
                at = t + ms(o.get("after"), tempo, "high")
            objs.append({"name": o["name"], "at": at})
            t = at
        built = t + appear
        end = built + ms(s.get("hold"), tempo, "low") + clear
        slides.append({"name": s["name"], "start": start, "built": built,
                       "end": end, "objects": objs})
        t = end
    return {"cycle": t, "appear": appear, "clear": clear, "tempo": tempo, "slides": slides}


def keyframes(name: str, at: int, until: int, cycle: int, appear: int, clear: int) -> str:
    """CSS keyframes: hidden, fade in at `at`, shown, fade out ending at `until`."""
    def pct(v):
        return f"{100.0 * max(0, min(cycle, v)) / cycle:.4f}%"
    steps = [(0, 0), (at, 0), (at + appear, 1), (until - clear, 1), (until, 0), (cycle, 0)]
    body = " ".join(f"{pct(t)}{{opacity:{o}}}" for t, o in steps)
    return f"@keyframes {name}{{{body}}}"
