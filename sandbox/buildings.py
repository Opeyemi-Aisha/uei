"""Ready-made engine for reinforced concrete buildings on a grid, to Eurocode 2: the loads, the whole frame in 3D, slabs, beams, columns, stairs and foundation,
with open spaces that have no columns. Lengths in m, forces in kN, moments in kNm, pressures in kPa. Sizes of sections in mm."""
import itertools
import math
import re

import numpy as np
from scipy.ndimage import uniform_filter
from scipy.sparse import coo_matrix, diags
from scipy.sparse.linalg import splu

import uei
from concrete import BARS, Concrete, area, mesh as choose_mesh

CUTS = 6  # Pieces in which every beam is cut between two grid lines.
AUTO = "Automatic"
# Fire resistance in minutes: least slab, beam width, column in mm, and the distance from the face to the middle of the bar (EN 1992-1-2, tables 5.2a, 5.5 and 5.8).
FIRE = {30: (60, 80, 200, 25), 60: (80, 120, 250, 40), 90: (100, 150, 350, 45), 120: (120, 200, 350, 50), 180: (150, 240, 450, 65), 240: (175, 280, 450, 75)}
# Two-way slabs (coefficients of w lx²): for each set of edges that the slab does not run over, the moment over the supports and in the middle for ly/lx = 1 to 2, then both along ly.
RATIO = (1, 1.1, 1.2, 1.3, 1.4, 1.5, 1.75, 2)
PANELS = {
    (0, 0): ((.031, .037, .042, .046, .050, .053, .059, .063), (.024, .028, .032, .035, .037, .040, .044, .048), .032, .024),
    (1, 0): ((.039, .044, .048, .052, .055, .058, .063, .067), (.029, .033, .036, .039, .041, .043, .047, .050), .037, .028),
    (0, 1): ((.039, .049, .056, .062, .068, .073, .082, .089), (.030, .036, .042, .047, .051, .055, .062, .067), .037, .028),
    (1, 1): ((.047, .056, .063, .069, .074, .078, .087, .093), (.036, .042, .047, .051, .055, .059, .065, .070), .045, .034),
    (2, 0): ((.046, .050, .054, .057, .060, .062, .067, .070), (.034, .038, .040, .043, .045, .047, .050, .053), 0, .034),
    (0, 2): ((0,) * 8, (.034, .046, .056, .065, .072, .078, .091, .100), .045, .034),
    (2, 1): ((.057, .065, .071, .076, .081, .084, .092, .098), (.043, .048, .053, .057, .060, .063, .069, .074), 0, .044),
    (1, 2): ((0,) * 8, (.042, .054, .063, .071, .078, .084, .096, .105), .058, .044),
    (2, 2): ((0,) * 8, (.055, .065, .074, .081, .087, .092, .103, .111), 0, .056),
}


_mine = []  # Values that the script itself made inputs of, before the building was made.


def key(name):
    return re.sub(r"\W+", "_", name.lower()).strip("_")


def _given(name, value, unit, low, high, group):
    """A value that the person can change. If the script already made an input of it, that one is used."""
    for i in _mine:
        if i[0] == value and i[1].split(" ")[0].replace("kN/m²", "kPa").replace("kN/m2", "kPa") == unit.split(" ")[0]:
            _mine.remove(i)
            KEYS[name] = i[2]
            return value
    if any(i["key"] == key(name) for i in uei._inputs):
        return value
    KEYS[name] = key(name)
    return uei.input(name, value, unit, low, high, group=group)


KEYS = {}  # The input behind each value, so that it can be changed on the drawings.


def _size(name, value, choices):
    """A size that is searched for, unless the person or the script chose it."""
    KEYS[name] = key(name)
    if any(i["key"] == key(name) for i in uei._inputs):  # The script, or another building in it, already has this input.
        return None if value in (None, AUTO) else float(value)
    first = AUTO if value in (None, AUTO) else value
    got = uei.input(name, first, "mm", group="Sizes", choices=[AUTO, *([value] if first != AUTO and value not in choices else []), *choices])
    return None if got == AUTO else float(got)


def _choice(name, value, choices):
    return value if any(i["key"] == key(name) for i in uei._inputs) else uei.input(name, value, group="Sizes", choices=choices)


def _bars(As, b, cover, link, layers=3, least=2):
    """Bars in a beam b wide: (number, diameter, layers, area, distance from the face to the middle of the steel)."""
    best = None
    for d in (12, 16, 20, 25, 32):
        gap = max(d, 25)
        most = int((b - 2 * (cover + link) + gap) // (d + gap))
        n = max(least, math.ceil(As / area(d) - 1e-9))
        n += most >= 2 and n > most and n % most == 1  # Never one bar alone in a row.
        if most < 2 or n > most * layers:
            continue
        rows = math.ceil(n / most)
        full, rest = divmod(n, most)
        deep = [cover + link + d / 2 + k * (d + gap) for k in range(rows)]
        at = (sum(deep[:full]) * most + (deep[full] * rest if rest else 0)) / n
        score = n * area(d) * (1 + .06 * (rows - 1)) + 4 * n
        if best is None or score < best[0]:
            best = (score, n, d, rows, n * area(d), at)
    return best and best[1:]


class Building:
    """A building on a grid. x and y are the distances between the grid lines, heights the storey heights from the ground up.
    open_spaces: [{"storey": 1, "x": (from, to), "y": (from, to)}] have no columns inside. Storey 1 is at the ground.
    corridor: {"x" or "y": (from, to)} carries corridor_load. stairs: {"x": (from, to), "y": (from, to)}. Sizes that are not given are searched for.
    rooms: [{"storey": 1, "name": "Library", "x": (from, to), "y": (from, to)}] are drawn with walls and doors. Without them, rooms with the name `use` are set out along the corridor."""

    def __init__(self, x, y, heights, open_spaces=(), floor=3.0, roof=1.5, corridor=None, corridor_load=None, finishes=1.5, partitions=1.0, facade=3.0, wind=0.0, wind_is="basic", soil=None, water=None,
                 fck=30, fyk=500, cover=None, fire=60, sag=250, sway=500, headroom=2.4, open_headroom=2.7, stairs=None, slab=None, beam_width=None, beam_depth=None, long_beam_depth=None, column=None, foundation=None,
                 foundation_thickness=None, over_open=None, rooms=None, use="Room", title="Reinforced concrete building"):
        uei._need(len(x) >= 1 and len(y) >= 1 and len(heights) >= 1, "give the distances between grid lines along x and y, and the storey heights")
        uei._need((len(x) + 1) * (len(y) + 1) * len(heights) <= 700, "this building has too many columns for this engine. Model one part between two joints")
        uei._need(fire in FIRE, f"fire must be one of {', '.join(map(str, FIRE))} minutes")
        uei._need(wind_is in ("basic", "gust"), 'wind_is must be "basic" (the 10 minute mean in open country, as in Eurocode 1) or "gust" (the highest speed that hits the building)')
        self.title, self.rooms, self.use, self.hall_names = title, rooms, use, [str(z.get("name", "Hall")) for z in open_spaces]
        KEYS.clear()
        _mine[:] = [(i["value"], str(i["unit"]), i["key"]) for i in uei._inputs]
        old = [np.concatenate([[0], np.cumsum(v)]) for v in (x, y)]
        snap = lambda axis, v: int(np.argmin(np.abs(old[axis] - v)))
        zones = []
        for s in open_spaces:
            a, b, c, d = snap(0, s["x"][0]), snap(0, s["x"][1]), snap(1, s["y"][0]), snap(1, s["y"][1])
            for axis, got, said in ((0, (a, b), s["x"]), (1, (c, d), s["y"])):
                uei._need(all(abs(old[axis][g] - w) < .05 for g, w in zip(got, said)), f"the edges of an open space must lie on grid lines. {'xy'[axis]} = {said} does not fit the lines at {', '.join(f'{v:g}' for v in old[axis])}")
            uei._need(1 <= s.get("storey", 1) <= len(heights), "an open space is on a storey that does not exist")
            zones.append((int(s.get("storey", 1)) - 1, a, b, c, d))
        lane = None
        if corridor:
            axis = 0 if "x" in corridor else 1
            lane = (axis, snap(axis, corridor["xy"[axis]][0]), snap(axis, corridor["xy"[axis]][1]))
        well = (snap(0, stairs["x"][0]), snap(0, stairs["x"][1]), snap(1, stairs["y"][0]), snap(1, stairs["y"][1])) if stairs else None

        self.names = {}

        def spans(values, name):
            if len({round(float(v), 4) for v in values}) == 1:
                v = _given(name, float(values[0]), "m", 2, 15, "Layout")
                return np.full(len(values), v)
            kept = {}
            for v in values:  # Equal distances stay equal when one of them is changed.
                if round(float(v), 4) not in kept:
                    kept[round(float(v), 4)] = _given(f"{name}, {['first', 'second', 'third', 'fourth', 'fifth', 'sixth'][min(len(kept), 5)]} size" if len(kept) < 6 else f"{name}, size {len(kept) + 1}", float(v), "m", 1, 15, "Layout")
            self.names[name] = [list(kept).index(round(float(v), 4)) for v in values]
            return np.array([kept[round(float(v), 4)] for v in values])
        self.xs = np.concatenate([[0], np.cumsum(spans(x, "Column spacing along the length"))])
        self.ys = np.concatenate([[0], np.cumsum(spans(y, "Column spacing across"))])
        self.hs = spans(heights, "Storey height")
        self.zs = np.concatenate([[0], np.cumsum(self.hs)])
        self.zones, self.lane, self.well = zones, lane, well
        self.floor = _given("Imposed load on the floors", float(floor), "kPa", .5, 20, "Loads")
        self.corridor_load = _given("Imposed load in corridors and stairs", float(corridor_load if corridor_load is not None else max(floor, 4 if corridor or stairs else floor)), "kPa", .5, 20, "Loads")
        self.roof = _given("Imposed load on the roof", float(roof), "kPa", .2, 10, "Loads")
        self.finishes = _given("Finishes and services", float(finishes), "kPa", 0, 6, "Loads")
        self.partitions = _given("Inside walls, spread out", float(partitions), "kPa", 0, 6, "Loads")
        self.facade = _given("Weight of the outside walls", float(facade), "kPa of wall", 0, 8, "Loads")
        self.wind = _given("Wind speed", float(wind), "m/s", 0, 90, "Loads") if wind else 0.0
        self.soil = _given("Safe pressure on the soil", float(soil), "kPa", 20, 2000, "Ground") if soil else None
        self.water = _given("Depth of the groundwater", float(water), "m", 0, 30, "Ground") if water is not None else None
        self.wind_is, self.fire, self.sag_limit, self.sway_limit = wind_is, fire, sag, sway
        self.headroom, self.open_headroom = headroom, _given("Least clear height in the open space", float(open_headroom), "m", 2, 10, "Layout") if zones else open_headroom
        self.m, self.fck, self.fyk = Concrete(fck, fyk), fck, fyk
        self.E = self.m.Ecm * 1e3
        self.link = 10
        self.cover = cover or max(30, FIRE[fire][3] - self.link - 8)
        self.say = {
            "slab": _size("Slab thickness", slab, [125, 150, 175, 200, 225, 250, 300]),
            "width": _size("Beam width", beam_width, [250, 300, 350, 400, 450]),
            "beam": _size("Beam depth", beam_depth, [400, 450, 500, 550, 600, 700, 800]),
            "long": _size("Depth of the beams over the open space", long_beam_depth, [600, 700, 750, 800, 900, 1000, 1200, 1400]) if zones else None,
            "column": _size("Column size", column, [300, 350, 400, 450, 500, 600, 700]),
            "raft": _size("Foundation thickness", foundation_thickness, [400, 500, 600, 700, 800, 900, 1000]) if soil else None,
        }
        kinds = ["pads", "raft"]
        uei._need(foundation in (None, AUTO, *kinds), 'foundation must be "pads" or "raft"')
        self.base_wish = _choice("Type of foundation", foundation or AUTO, [AUTO, *kinds]) if soil else None
        ways = ["long beams on every floor", "strong beams at the first floor above it"]
        over_open = {"clear": ways[0], "transfer": ways[1]}.get(over_open, over_open)
        uei._need(over_open in (None, AUTO, *ways), 'over_open must be "clear" (long beams on every floor) or "transfer" (columns above stand on strong beams)')
        wish = _choice("How the floors above the open space are carried", over_open or AUTO, [AUTO, *ways]) if zones else AUTO
        tries = [w for w in (("clear", ways[0]), ("transfer", ways[1])) if wish in (AUTO, w[1])] if zones else [("clear", "")]
        found, self.compared = [], []
        for way, words in tries:
            try:
                s = _Scheme(self, way)
                found.append((bool(s.failed()), s.cost(), len(found), s))
                self.compared.append([words, s.long_depth(), s.clear_open(), s.concrete(), s.steel_mass(), "; ".join(s.failed()) or "passes every check"])
            except ValueError as error:
                trouble = error
                self.compared.append([words, None, None, None, None, str(error)])
        uei._need(found, f"no layout works: {trouble}" if not found else "")
        self.best = min(found)[-1]
        self.best._base()

    def __getattr__(self, name):
        if name.startswith("_") or "best" not in self.__dict__:
            raise AttributeError(name)
        return getattr(self.best, name)

    def report(self):
        from building_views import report
        report(self, self.best)

    def drawing(self):
        from building_drawings import drawing
        drawing(self, self.best)

    def show(self):
        from building_views import show
        show(self, self.best)


class _Scheme:
    """One way to carry the floors over the open spaces, with its sizes."""

    def __init__(self, b, way):
        self.b, self.way, self.more = b, way, {}
        nx, ny, n = len(b.xs), len(b.ys), len(b.hs)
        self.nx, self.ny, self.n = nx, ny, n
        self.col = np.ones((nx, ny, n), bool)
        for s, i0, i1, j0, j1 in b.zones:
            self.col[i0 + 1:i1, j0 + 1:j1, s if way == "transfer" else slice(s, None)] = False
        self.slab = b.say["slab"] or 150.0
        self._runs()
        self._slabs()
        self._first_sizes()
        for turn in range(16):
            self._analyse()
            self._beams()
            self._columns()
            if not self._grow():
                break
        self._serviceability()
        for turn in range(14):  # Sag and sway need stiffness, not strength.
            if not self._stiffen():
                break
            self._analyse()
            self._beams()
            self._columns()
            while self._grow():
                self._analyse()
                self._beams()
                self._columns()
            self._serviceability()
        self._stairs()
        self.found = None

    # ---------- Layout ----------

    def held(self, i, j, k):
        """Is there a column below this crossing at level k (1 is the first floor)?"""
        return bool(self.col[i, j, k - 1])

    def _runs(self):
        """Beams between the columns that carry them. A beam goes on over a crossing that has no column below."""
        self.runs = []
        for k in range(1, self.n + 1):
            for axis, lines, across in ((0, self.nx, self.ny), (1, self.ny, self.nx)):
                for c in range(across):
                    start = 0
                    for e in range(1, lines):
                        i, j = (e, c) if axis == 0 else (c, e)
                        if self.held(i, j, k) or e == lines - 1:
                            at = self.b.xs if axis == 0 else self.b.ys
                            on = any(self.col[(q, c, k) if axis == 0 else (c, q, k)] for q in range(start + 1, e)) if k < self.n and e - start > 1 else False
                            self.runs.append({"k": k, "axis": axis, "c": c, "from": start, "to": e, "L": float(at[e] - at[start]), "long": e - start > 1, "carries": on})
                            start = e
        longs = {a: [r["L"] for r in self.runs if r["long"] and r["axis"] == a] for a in (0, 1)}
        main = min((a for a in (0, 1) if longs[a]), key=lambda a: max(longs[a]), default=None)  # The shorter way over the open space does most of the work.
        for r in self.runs:
            r["group"] = ("main" if r["axis"] == main else "cross") + ("-strong" if self.way == "transfer" and r["carries"] else "") if r["long"] else "xy"[r["axis"]]
        self.main = main
        self.groups = sorted({r["group"] for r in self.runs}, key=lambda g: ("x", "y", "main", "main-strong", "cross", "cross-strong").index(g))

    NAMES = {"x": "Beams along the length", "y": "Beams across", "main": "Long beams over the open space", "main-strong": "Strong beams that carry columns", "cross": "Cross beams over the open space", "cross-strong": "Cross beams that carry columns"}
    TAGS = {"x": "B1", "y": "B2", "main": "B3", "main-strong": "B3", "cross": "B4", "cross-strong": "B4"}

    def panels(self):
        for i, j in itertools.product(range(self.nx - 1), range(self.ny - 1)):
            yield i, j, float(self.b.xs[i + 1] - self.b.xs[i]), float(self.b.ys[j + 1] - self.b.ys[j])

    def imposed(self, i, j, k):
        b = self.b
        if k == self.n:
            return b.roof
        busy = (b.lane and b.lane[1] <= (i, j)[b.lane[0]] < b.lane[2]) or (b.well and b.well[0] <= i < b.well[1] and b.well[2] <= j < b.well[3])
        return b.corridor_load if busy else b.floor

    def dead(self, k):
        return self.slab / 1000 * 25 + self.b.finishes + (self.b.partitions if k < self.n else 0)

    # ---------- Slabs ----------

    def _slabs(self):
        b, m = self.b, self.b.m
        while True:
            h, worst = self.slab, None
            d = h - max(25, FIRE[b.fire][3] - 20) - 6
            rows = []
            for k in {1, self.n}:
                for i, j, lx, ly in self.panels():
                    w = 1.35 * self.dead(k) + 1.5 * self.imposed(i, j, k)
                    ends = {0: (i == 0) + (i == self.nx - 2), 1: (j == 0) + (j == self.ny - 2)}  # Edges without a neighbour, met when going along x or y.
                    short, long = (lx, ly) if lx <= ly else (ly, lx)
                    s = 0 if lx <= ly else 1
                    ratio = long / short
                    if ratio <= 2:
                        # Going along the short span one meets the long edges.
                        neg, pos, neg2, pos2 = PANELS[ends[1 - s], ends[s]]
                        top = max(np.interp(ratio, RATIO, neg), neg2) * w * short ** 2
                        low = np.interp(ratio, RATIO, pos) * w * short ** 2
                        other = pos2 * w * short ** 2
                    else:
                        top, low, other = (0 if ends[s] == 2 else w * short ** 2 / (10 if ends[s] else 12)), w * short ** 2 / {0: 16, 1: 11, 2: 8}[ends[s]], .2 * w * short ** 2 / 11
                    rows.append({"k": k, "i": i, "j": j, "w": w, "short": short, "long": long, "ends": ends[s], "top": float(top), "low": float(low), "other": float(other), "V": w * short / 2 * (1 if ratio > 1.6 else .8)})
            top, low = max(rows, key=lambda r: r["top"]), max(rows, key=lambda r: r["low"])
            if max(top["top"], low["low"]) * 1e6 / 1000 / d ** 2 / b.fck > .12:
                ok = False
            else:
                need = {"top": m.bending(top["top"], 1000, d)["As"] if top["top"] else m.least(1000, d), "low": m.bending(low["low"], 1000, d)["As"], "other": m.bending(max(r["other"] for r in rows), 1000, d - 10)["As"]}
                got = {a: choose_mesh(v, (100, 125, 150, 175, 200, 250)) for a, v in need.items()}
                # Span to depth (7.4.2), with the steel that is really there.
                def allowed(r):
                    K = {0: 1.5, 1: 1.3, 2: 1.0}[r["ends"]]
                    steel = m.bending(r["low"], 1000, d)["calculated"]
                    rho, rho0 = max(steel / 1000 / d, .0015), math.sqrt(b.fck) * 1e-3
                    base = 11 + 1.5 * math.sqrt(b.fck) * rho0 / rho + 3.2 * math.sqrt(b.fck) * (rho0 / rho - 1) ** 1.5 if rho <= rho0 else 11 + 1.5 * math.sqrt(b.fck) * rho0 / rho
                    return min(K * base * min(1.5, got["low"][2] / steel), 40 * K) * min(1, 7 / r["short"]) * 250 / max(250, b.sag_limit)
                worst = max(rows, key=lambda r: r["short"] * 1000 / d / allowed(r))
                slim, limit = worst["short"] * 1000 / d, allowed(worst)
                V = max(r["V"] for r in rows)
                VR = m.shear(V, 1000, d, got["top"][2])["VRdc"]
                ok = slim <= limit and V <= VR and h >= FIRE[b.fire][0]
            if ok or b.say["slab"]:
                uei._need(worst or b.say["slab"] is None, f"a slab of {h:.0f} mm is far too thin for these spans. Make it thicker")
                MR = {a: m.section([(d, got[a][2])], h, 1000)["M"] for a in ("top", "low")}
                self.slabs = {"h": h, "d": d, "top": got["top"], "low": got["low"], "other": got["other"], "Mtop": top["top"], "Mlow": low["low"], "MRtop": MR["top"], "MRlow": MR["low"], "slim": slim, "limit": limit, "V": V, "VR": VR, "span": worst["short"], "w": max(r["w"] for r in rows)}
                return
            self.slab += 25
            uei._need(self.slab <= 350, "the slabs need more than 350 mm. Put the grid lines closer together")

    # ---------- Sizes ----------

    def room(self, group):
        """The deepest beam that leaves enough clear height, in mm."""
        b, out = self.b, 1e9
        for r in self.runs:
            if r["group"] == group:
                s = r["k"] - 1
                under = any(z[0] == s and self._over(r, z) for z in b.zones)
                out = min(out, (b.hs[s] - (b.open_headroom if under else b.headroom)) * 1000)
        return out

    def _over(self, r, z):
        _, i0, i1, j0, j1 = z
        lo, hi = (i0, i1) if r["axis"] == 0 else (j0, j1)
        a, c = (j0, j1) if r["axis"] == 0 else (i0, i1)
        return a < r["c"] < c and r["from"] < hi and r["to"] > lo

    def _first_sizes(self):
        b = self.b
        self.h, self.w = {}, {}
        ordinary = max((r["L"] for r in self.runs if not r["long"]), default=6)
        for g in self.groups:
            L = max(r["L"] for r in self.runs if r["group"] == g)
            wide = 400.0 if g.startswith("main") else b.say["width"] or 300.0
            first = {"x": L / 13, "y": L / 13, "main": L / 13, "main-strong": L / 9, "cross": ordinary / 11, "cross-strong": ordinary / 9}[g] * 1000
            said = b.say["long"] if g.startswith("main") else b.say["beam"] if g in "xy" else None
            self.h[g] = said or max(400.0, min(round(first / 50) * 50.0, self.room(g) // 50 * 50))
            self.w[g] = wide
        if not b.say["beam"] and "x" in self.h and "y" in self.h:
            self.h["x"] = self.h["y"] = max(self.h["x"], self.h["y"])
        least = FIRE[b.fire][2]
        self.c = {False: b.say["column"] or max(300.0, least), True: b.say["column"] or max(400.0, least)}
        self.near = np.zeros((self.nx, self.ny), bool)  # Columns that carry long beams.
        for r in self.runs:
            if r["long"]:
                for e in (r["from"], r["to"]):
                    self.near[(e, r["c"]) if r["axis"] == 0 else (r["c"], e)] = True
        self.near &= self.col.any(axis=2)

    def size_of(self, i, j):
        return self.c[bool(self.near[i, j])]

    # ---------- The frame ----------

    def _model(self, tie=True, twist=.05, cracked=True):
        """Nodes, pieces and the stiffness of the whole frame. tie: each floor moves as one stiff plate."""
        b = self.b
        nodes, self.grid = [], {}
        def node(x, y, z):
            nodes.append((x, y, z))
            return len(nodes) - 1
        for k in range(self.n + 1):
            for i, j in itertools.product(range(self.nx), range(self.ny)):
                if k or self.col[i, j, 0]:
                    self.grid[i, j, k] = node(b.xs[i], b.ys[j], b.zs[k])
        rods = []  # a, b, width, depth (m), kind, where
        for r in self.runs:
            at = b.xs if r["axis"] == 0 else b.ys
            r["rods"] = []
            for e in range(r["from"], r["to"]):
                ends = [self.grid[(q, r["c"], r["k"]) if r["axis"] == 0 else (r["c"], q, r["k"])] for q in (e, e + 1)]
                inner = [node(*((at[e] + (at[e + 1] - at[e]) * t / CUTS, b.ys[r["c"]]) if r["axis"] == 0 else (b.xs[r["c"]], at[e] + (at[e + 1] - at[e]) * t / CUTS)), b.zs[r["k"]]) for t in range(1, CUTS)]
                line = [ends[0], *inner, ends[1]]
                for p, q in zip(line, line[1:]):
                    r["rods"].append(len(rods))
                    rods.append((p, q, self.w[r["group"]] / 1000, self.h[r["group"]] / 1000, "beam"))
        self.posts = {}
        for (i, j, s) in zip(*np.nonzero(self.col)):
            self.posts[int(i), int(j), int(s)] = len(rods)
            c = self.size_of(i, j) / 1000
            rods.append((self.grid[i, j, s], self.grid[i, j, s + 1], c, c, "column"))
        self.nodes, self.rods = np.array(nodes), rods
        P = self.nodes
        a, e = np.array([r[0] for r in rods]), np.array([r[1] for r in rods])
        w, h = np.array([r[2] for r in rods]), np.array([r[3] for r in rods])
        post = np.array([r[4] == "column" for r in rods])
        L = np.linalg.norm(P[e] - P[a], axis=1)
        ex = (P[e] - P[a]) / L[:, None]
        up = np.where(post[:, None], [[1.0, 0, 0]], [[0, 0, 1.0]])
        ey = np.cross(up, ex)
        ez = np.cross(ex, ey)
        R = np.stack([ex, ey, ez], axis=1)
        T = np.zeros((len(rods), 12, 12))
        for q in range(4):
            T[:, 3 * q:3 * q + 3, 3 * q:3 * q + 3] = R
        soft = np.where(post, .7, .5) if cracked else np.ones(len(rods))
        E, A, Iy, Iz = self.b.E, w * h, w * h ** 3 / 12 * soft, h * w ** 3 / 12 * soft
        lo, hi = np.minimum(w, h), np.maximum(w, h)
        J = lo ** 3 * hi * (1 / 3 - .21 * lo / hi * (1 - lo ** 4 / 12 / hi ** 4)) * twist if twist else Iy + Iz
        k = np.zeros((len(rods), 12, 12))
        for (p, q), s in zip(((0, 0), (6, 6), (0, 6), (6, 0)), (1, 1, -1, -1)):
            k[:, p, q] += s * E * A / L
            k[:, p + 3, q + 3] += s * E / 2.4 * J / L
        for I, d, sign in ((Iy, (2, 4, 8, 10), -1), (Iz, (1, 5, 7, 11), 1)):
            g = sign * L
            M = np.array([[12 + 0 * L, 6 * g, -12 + 0 * L, 6 * g], [6 * g, 4 * L * L, -6 * g, 2 * L * L], [-12 + 0 * L, -6 * g, 12 + 0 * L, -6 * g], [6 * g, 2 * L * L, -6 * g, 4 * L * L]]) * E * I / L ** 3
            for p, q in itertools.product(range(4), range(4)):
                k[:, d[p], d[q]] += M[p, q]
        dof = np.concatenate([6 * a[:, None] + np.arange(6), 6 * e[:, None] + np.arange(6)], axis=1)
        K = np.einsum("nji,njk,nkl->nil", T, k, T)
        size = 6 * len(P)
        whole = coo_matrix((K.ravel(), (np.repeat(dof, 12, axis=1).ravel(), np.tile(dof, (1, 12)).ravel())), (size, size)).tocsr()
        self.parts = {"T": T, "k": k, "dof": dof, "L": L, "A": A, "Iy": Iy, "Iz": Iz, "J": J, "post": post, "ez": ez, "R": R}
        ground = P[:, 2] < 1e-9
        rows, cols, vals, masters = [], [], [], 0
        centre = np.array([b.xs[-1] / 2, b.ys[-1] / 2])
        for n_, p in enumerate(P):
            if ground[n_]:
                continue
            level = int(np.argmin(np.abs(b.zs - p[2]))) - 1
            free = (2, 3, 4) if tie else range(6)
            for f in free:
                rows.append(6 * n_ + f), cols.append(masters + 3 * self.n * tie), vals.append(1.0)
                masters += 1
            if tie:
                dx, dy = p[:2] - centre
                rows += [6 * n_, 6 * n_, 6 * n_ + 1, 6 * n_ + 1, 6 * n_ + 5]
                cols += [3 * level, 3 * level + 2, 3 * level + 1, 3 * level + 2, 3 * level + 2]
                vals += [1, -dy, 1, dx, 1]
        self.link_ = coo_matrix((vals, (rows, cols)), (size, masters + 3 * self.n * tie)).tocsr()
        small = (self.link_.T @ whole @ self.link_).tocsc()
        scale = 1 / np.sqrt(small.diagonal())
        self.solver = splu((diags(scale) @ small @ diags(scale)).tocsc())
        self.solve = lambda F: self.link_ @ (scale[:, None] * self.solver.solve(scale[:, None] * (self.link_.T @ F)))
        self.whole, self.ground = whole, ground

    CASES = ("G", "Q1", "Q2", "Wx", "Wy", "Hx", "Hy")

    def _loads(self):
        """Forces at the nodes and along the pieces for each load case. Floors give their load to the beams round them along lines at 45°."""
        b, P = self.b, self.nodes
        N, self.q = len(P), np.zeros((7, len(self.rods)))  # q: kN/m downwards on each piece.
        F = np.zeros((6 * N, 7))
        held = np.zeros((3, len(self.rods), 4))  # Force and moment at both ends of each piece that hold the load of the slabs.
        t = np.linspace(0, 1, 9)
        shape = np.stack([1 - 3 * t ** 2 + 2 * t ** 3, t - 2 * t ** 2 + t ** 3, 3 * t ** 2 - 2 * t ** 3, t ** 3 - t ** 2])
        shape = shape * np.array([1, 4, 2, 4, 2, 4, 2, 4, 1]) / 24
        where = {}
        for r in self.runs:
            for t, rod in enumerate(r["rods"]):
                e = r["from"] + t // CUTS
                where[r["axis"], e, r["c"], r["k"], t % CUTS] = rod
        for k in range(1, self.n + 1):
            for i, j, lx, ly in self.panels():
                for axis, L, B, e, cs in ((0, lx, ly, i, (j, j + 1)), (1, ly, lx, j, (i, i + 1))):
                    s = np.linspace(0, L, 8 * CUTS + 1)
                    share = np.minimum(np.minimum(s, L - s), B / 2)
                    for t in range(CUTS):
                        ends = shape @ share[8 * t:8 * t + 9] * (L / CUTS) * np.array([1, L / CUTS, 1, L / CUTS])
                        part = (ends[0] + ends[2]) / (L / CUTS)
                        for c in cs:
                            rod = where[axis, e, c, k, t]
                            for case, load in ((0, self.dead(k)), (1 + (i + j + k) % 2, self.imposed(i, j, k))):
                                self.q[case, rod] += load * part
                                held[case, rod] += load * ends
        for r in self.runs:
            h, w = self.h[r["group"]] / 1000, self.w[r["group"]] / 1000
            edge = r["c"] in (0, (self.ny if r["axis"] == 0 else self.nx) - 1)
            wall = 0
            if edge:
                wall = b.facade * (max(b.hs[r["k"]] - h, 0) if r["k"] < self.n else 1.0)  # A parapet of 1 m on the roof.
            even = 25 * w * max(h - self.slab / 1000, 0) + wall
            self.q[0, r["rods"]] += even
            span = self.parts["L"][r["rods"]]
            held[0, r["rods"]] += even * np.stack([span / 2, span ** 2 / 12, span / 2, -span ** 2 / 12], axis=1)
        for (i, j, s), rod in self.posts.items():
            c = self.size_of(i, j) / 1000
            weight = 25 * c * c * b.hs[s]
            for z in (s, s + 1):
                F[6 * self.grid[i, j, z] + 2, 0] -= weight / 2
        # Wind (EN 1991-1-4): the whole face at the pressure of its top.
        top = b.zs[-1]
        if b.wind:
            if b.wind_is == "basic":
                z = max(top, 2)
                cr, turb = .19 * math.log(z / .05), 1 / math.log(z / .05)
                self.qp = (1 + 7 * turb) * .625 * (cr * b.wind) ** 2 / 1000
            else:
                self.qp = .613 * b.wind ** 2 / 1000
        else:
            self.qp = 0.0
        level = lambda k: (b.hs[k - 1] + (b.hs[k] if k < self.n else 2.0)) / 2  # With the parapet.
        down = np.zeros(self.n + 1)
        for r in self.runs:
            down[r["k"]] += (self.q[:3, r["rods"]] * self.parts["L"][r["rods"]]).sum()
        for (i, j, s) in self.posts:
            down[s + 1] += 25 * (self.size_of(i, j) / 1000) ** 2 * b.hs[s]
        self.level_weight = down
        columns = max(1, int(self.col[:, :, 0].sum()))
        lean = max(2 / 3, min(1, 2 / math.sqrt(top))) * math.sqrt(.5 * (1 + 1 / columns)) / 200
        self.wind_force = np.zeros((2, self.n + 1))
        for k in range(1, self.n + 1):
            for axis, at, line in ((0, b.ys, lambda q: (0, q, k)), (1, b.xs, lambda q: (q, 0, k))):
                share = np.array([(at[min(q + 1, len(at) - 1)] - at[max(q - 1, 0)]) / 2 for q in range(len(at))])
                push = self.qp * 1.3 * level(k)
                self.wind_force[axis, k] = push * at[-1]
                for q in range(len(at)):
                    F[6 * self.grid[line(q)] + axis, 3 + axis] += push * share[q]
                    F[6 * self.grid[line(q)] + axis, 5 + axis] += lean * down[k] * share[q] / at[-1]
        # Loads along the pieces, as the forces that hold their ends.
        p = self.parts
        self.ends = np.zeros((7, len(self.rods), 12))
        for c in range(3):
            self.ends[c, :, 2], self.ends[c, :, 8] = -held[c, :, 0], -held[c, :, 2]
            self.ends[c, :, 4], self.ends[c, :, 10] = held[c, :, 1], held[c, :, 3]
            glob = np.einsum("nji,nj->ni", p["T"], self.ends[c])
            np.add.at(F[:, c], p["dof"].ravel(), glob.ravel())
        self.F = F

    def _analyse(self):
        self._model()
        self._loads()
        self.u = self.solve(self.F)
        p = self.parts
        local = np.einsum("nij,njc->cni", p["T"], self.u[p["dof"]])
        self.forces = np.einsum("nij,cnj->cni", p["k"], local) - self.ends
        self.react = self.whole @ self.u - self.F
        # Extra effect of the movement (5.8.7): the sway part grows by 1 / (1 - N d / V h).
        self.drift = np.zeros((2, self.n + 1))
        theta = 0.0
        for axis in (0, 1):
            for k in range(1, self.n + 1):
                self.drift[axis, k] = max(abs(self.u[6 * self.grid[i, j, k] + axis, 3 + axis]) for i in (0, self.nx - 1) for j in (0, self.ny - 1))
                push = abs(self.u[6 * self.grid[0, 0, k] + axis, 5 + axis] - (self.u[6 * self.grid[0, 0, k - 1] + axis, 5 + axis] if k > 1 else 0))
                shear = self.F[axis::6, 5 + axis][self.nodes[:, 2] > self.b.zs[k] - .01].sum()
                theta = max(theta, 1.4 * self.level_weight[k:].sum() * push / max(shear, 1e-9) / self.b.hs[k - 1])
        self.theta = theta
        grow = 1 / (1 - min(theta, .6))
        combos = []
        for sx, sy in ((1, 0), (-1, 0), (0, 1), (0, -1)):
            combos.append((1.35, 1.5, 1.5, 0, 0, sx, sy))
            if self.b.wind:
                combos += [(1.35, 1.05, 1.05, 1.5 * sx, 1.5 * sy, sx, sy), (1.35, 1.5, 1.5, .75 * sx, .75 * sy, sx, sy), (1, 0, 0, 1.5 * sx, 1.5 * sy, sx, sy)]
        combos += [(1.35, 1.5, 0, 0, 0, 0, 0), (1.35, 0, 1.5, 0, 0, 0, 0)]
        self.combos = np.array(combos, float) * np.array([1, 1, 1, grow, grow, grow, grow])
        self.design = np.einsum("lc,cni->lni", self.combos, self.forces)

    # ---------- Beams ----------

    def _beams(self):
        b, m = self.b, self.b.m
        self.beams = {}
        for g in self.groups:
            hog = sag = V = 0.0
            for r in (r for r in self.runs if r["group"] == g):
                f = self.design[:, r["rods"]]
                a, e = f[:, :, 4], -f[:, :, 10]  # Moment about the level axis at both ends of each piece. Sagging is positive.
                left, right = a, e
                va, ve = np.abs(f[:, :, 2]), np.abs(f[:, :, 8])
                face = lambda q: (self.size_of(*((q, r["c"]) if r["axis"] == 0 else (r["c"], q))) / 2000)
                first = -left[:, 0] - va[:, 0] * face(r["from"]) * .8
                last = -right[:, -1] - ve[:, -1] * face(r["to"]) * .8
                inside_hog = -np.minimum(left[:, 1:], 0).min() if left.shape[1] > 1 else 0
                hog = max(hog, first.max(), last.max(), min(inside_hog, max(first.max(), last.max(), 0)))
                sag = max(sag, left.max(), right.max())
                V = max(V, va.max(), ve.max())
            self.beams[g] = self._beam(g, hog, sag, V)

    def _beam(self, g, hog, sag, V):
        b, m, w, h = self.b, self.b.m, self.w[g], self.h[g]
        out = {"hog": float(hog), "sag": float(sag), "V": float(V), "w": w, "h": h, "L": max(r["L"] for r in self.runs if r["group"] == g), "why": ""}
        for side, M in (("bottom", sag), ("top", hog)):
            deep = b.cover + b.link + 12.5
            for _ in range(6):
                d = h - deep
                need = m.bending(max(M, 1e-3), w, d, d2=b.cover + b.link + 12)
                need["As"] *= self.more.get(g, 1)
                other = need["As2"]
                got = _bars(need["As"], w, b.cover, b.link)
                if got is None or got[3] > .04 * w * h:
                    out["why"] = "the steel does not fit"
                    got = got or (0, 32, 3, 1.0, deep)
                    break
                if abs(got[4] - deep) < 1:
                    break
                deep = got[4]
            out[side] = {"M": float(M), "d": d, "bars": got[:3], "As": got[3], "need": need["As"], "other": other, "deep": got[4]}
        for side, mate in (("bottom", "top"), ("top", "bottom")):  # Steel in the squeezed side, where it is needed.
            if out[mate]["other"] > out[side]["As"]:
                more = _bars(out[mate]["other"], w, b.cover, b.link)
                if more is None:
                    out["why"] = "the steel does not fit"
                else:
                    out[side].update(bars=more[:3], As=more[3], deep=more[4], d=h - more[4])
        for side, mate in (("bottom", "top"), ("top", "bottom")):
            s, t = out[side], out[mate]
            s["MR"] = m.section([(s["d"], s["As"]), (t["deep"], t["As"])], h, w)["M"]
        d = min(out["bottom"]["d"], out["top"]["d"])
        shear = m.shear(V, w, d, min(out["bottom"]["As"], out["top"]["As"]))
        need = max(shear["Asw/s"], shear["least"])
        links = [(n * area(k) * 1000 / s, k, n, s) for k in (8, 10, 12) for n in ((2, 4) if w < 600 else (4, 6)) for s in (100, 125, 150, 175, 200, 250, 300) if s <= .75 * d and n * area(k) * 1000 / s >= need]
        if shear["crushes"] or not links:
            out["why"] = out["why"] or "the shear is too large"
            out["links"] = (12, 4, 100)
        else:
            out["links"] = min(links)[1:]
        have = out["links"][1] * area(out["links"][0]) * 1000 / out["links"][2]
        out["VR"] = min(shear["VRdmax"], max(shear["VRdc"], have * .9 * d * m.fyk / 1.15 * 2.5 / 1e6))
        out["use"] = max(sag / out["bottom"]["MR"], hog / out["top"]["MR"], V / out["VR"])
        out["deep"] = max(x["need"] / w / x["d"] for x in (out["bottom"], out["top"]))
        return out

    # ---------- Columns ----------

    def _columns(self):
        b, m = self.b, self.b.m
        self.pillars = {}
        for kind in (False, True):
            here = [(key, rod) for key, rod in self.posts.items() if bool(self.near[key[0], key[1]]) == kind]
            if not here:
                continue
            c = self.c[kind]
            f = self.design[:, [rod for _, rod in here]]
            N = -np.stack([-f[:, :, 0], f[:, :, 6]], axis=2)  # Compression positive at both ends.
            My, Mz = np.abs(f[:, :, [4, 10]]), np.abs(f[:, :, [5, 11]])
            clear = np.array([b.hs[k[2]] for k, _ in here]) * 1000 - min(self.h.values())
            l0 = clear[None, :, None]
            slender = l0 / (c / math.sqrt(12))
            n = np.maximum(N, 1) * 1e3 / (c * c * m.fcd)
            limit = 20 * .7 * 1.1 * .7 / np.sqrt(np.maximum(n, .01))
            d = c - b.cover - b.link - 12
            e2 = np.where(slender > limit, 1.3 * m.fyd / 200e3 / (.45 * d) * l0 ** 2 / 10, 0)
            lean = l0 / 400
            least = np.maximum(N, 0) * max(c / 30, 20) / 1000
            extra = np.maximum(N, 0) * (e2 + lean) / 1000
            best = None
            for bar, count in sorted(((k, q) for k in (16, 20, 25, 32) for q in (4, 8, 12, 16)), key=lambda t: t[1] * area(t[0])):
                As = count * area(bar)
                side = count // 4 + 1
                if not .01 * c * c <= As <= .04 * c * c or (c - 2 * (b.cover + b.link) - bar) / (side - 1) < bar + 25 or (c - 2 * (b.cover + b.link) - bar) / (side - 1) > 250:
                    continue
                at = np.linspace(b.cover + b.link + bar / 2, c - b.cover - b.link - bar / 2, side)
                layers = [(float(z), area(bar) * (side if q in (0, side - 1) else 2)) for q, z in enumerate(at)]
                curve = m.interaction(layers, c, c, 30)
                NR = (c * c * m.fcd + As * m.fyd) / 1e3
                MR = np.interp(N, curve[0], curve[1], left=1e-3, right=1e-3)
                wide = np.interp(np.maximum(N, 0) / NR, (.1, .7, 1), (1, 1.5, 2))
                uses = [(np.maximum(My + extra * p, least) / MR) ** wide + (np.maximum(Mz + extra * q, least * q) / MR) ** wide for p, q in ((1, 0), (0, 1))]
                use = np.maximum(*uses) ** (1 / wide)
                use = np.maximum(use, N / NR)
                worst = np.unravel_index(np.argmax(use), use.shape)
                best = {"c": c, "bar": bar, "count": count, "As": As, "use": float(use[worst]), "N": float(N[worst]), "My": float(My[worst]), "Mz": float(Mz[worst]), "MR": float(MR[worst]), "extra": float((extra if np.ndim(extra) else 0)[worst[0], worst[1], worst[2]]),
                        "at": here[worst[1]][0], "most": float(N.max()), "slender": float(np.max(slender)), "limit": float(np.broadcast_to(limit, N.shape)[worst]), "NR": NR, "layers": layers, "curve": curve, "number": len(here)}
                if best["use"] <= .98:
                    break
            if best is None:
                best = {"c": c, "bar": 16, "count": 8, "As": 8 * area(16), "use": 9.0, "N": 0, "My": 0, "Mz": 0, "MR": 1, "extra": 0, "at": here[0][0], "most": float(N.max()), "slender": 0, "limit": 1, "NR": 1, "layers": [], "curve": None, "number": len(here)}
            best["ties"] = (max(8, 10 if best["bar"] > 25 else 8), int(min(20 * best["bar"], c, 400) // 25 * 25))
            self.pillars[kind] = best

    # ---------- Improving the sizes ----------

    def _grow(self):
        b, changed = self.b, False
        for g, r in self.beams.items():
            if r["use"] <= 1 and not r["why"] and r["deep"] <= .028:
                continue
            fixed = b.say["long"] if g.startswith("main") else b.say["beam"] if g in "xy" else None
            most = min(2000, self.room(g))
            widest = 1000 if g.startswith("main") or g.startswith("cross") else 500
            if not fixed and self.h[g] + 50 <= most and self.h[g] < 2.6 * self.w[g]:
                self.h[g] += 50
            elif self.w[g] + 50 <= widest and not (b.say["width"] and g in "xy"):
                self.w[g] += 50
            elif not fixed and self.h[g] + 50 <= most:
                self.h[g] += 50
            else:
                continue
            changed = True
        for kind, r in self.pillars.items():
            need = max((self.w[q["group"]] for q in self.runs if q["long"] == kind), default=0) if kind else 0
            if (r["use"] > 1 or r["c"] < min(need, 800)) and not b.say["column"] and self.c[kind] < 1200:
                self.c[kind] += 50
                changed = True
        return changed

    def _serviceability(self):
        """Sag after years (7.4.3, with cracks and creep) between the columns, and the movement in the wind."""
        b, m = self.b, self.b.m
        down = -self.u[2::6, :3] @ np.array([1, .6, .6])
        E = m.Ecm / 3.0  # Creep of 2.
        for g in self.groups:
            r = self.beams[g]
            w, h, hs = r["w"], r["h"], self.slab
            worst = (0.0, 1.0)
            for q in (q for q in self.runs if q["group"] == g):
                nodes = [self.rods[t][0] for t in q["rods"]] + [self.rods[q["rods"][-1]][1]]
                v = down[nodes]
                s = np.linspace(0, 1, len(nodes)) if not q["long"] else np.concatenate([[0], np.cumsum(self.parts["L"][q["rods"]])]) / q["L"]
                sag = float((v - v[0] - (v[-1] - v[0]) * s).max())
                if sag / q["L"] > worst[0] / worst[1]:
                    worst = (sag, q["L"])
            sag, L = worst
            wide = min(w + .2 * .7 * L * 1000, 3000)
            n, As, As2, d, d2 = 200e3 / E, r["bottom"]["As"], r["top"]["As"], r["bottom"]["d"], r["top"]["deep"]
            y, dy = (np.arange(800) + .5) * h / 800, h / 800
            width = np.where(y < hs, wide, w)
            x0 = (np.sum(width * y) * dy + n * (As * d + As2 * d2)) / (np.sum(width) * dy + n * (As + As2))
            Iu = np.sum(width * (y - x0) ** 2) * dy + n * (As * (d - x0) ** 2 + As2 * (d2 - x0) ** 2)
            first = np.cumsum(width) * dy * y - np.cumsum(width * y) * dy + n * As2 * np.maximum(y - d2, 0) - n * As * (d - y)
            x = float(np.interp(0, first, y))
            Ic = np.sum(np.where(y < x, width * (y - x) ** 2, 0)) * dy + n * (As * (d - x) ** 2 + As2 * (d2 - x) ** 2)
            M = max(r["sag"] * .62, 1e-6)
            crack = m.fctm * Iu / (h - x0) / 1e6
            part = max(0, 1 - .5 * (crack / M) ** 2)
            EI = 1 / (part / (E * Ic) + (1 - part) / (E * Iu))
            used = .5 * m.Ecm * w * h ** 3 / 12
            M = r["sag"] * .65, r["hog"] * .65  # Under the load that is usually there.
            wide = [m.crack(max(v, 1e-3), w, h, x["d"], x["As"], x["bars"][1], b.cover + b.link)["width"] for v, x in zip(M, (r["bottom"], r["top"]))]
            r["crack"] = float(max(wide))
            if r["crack"] > .3:
                self.more[g] = self.more.get(g, 1) * 1.15
            r.update(span=L, elastic=sag * 1000, sagging=sag * 1000 * used / EI, sag_limit=L * 1000 / b.sag_limit)
        self.top_move = float(self.drift[:, -1].max() * 1000)
        self.top_limit = b.zs[-1] * 1000 / b.sway_limit
        self.storey_move = float(max((self.drift[a, k] - self.drift[a, k - 1]) / b.hs[k - 1] for a in (0, 1) for k in range(1, self.n + 1)))

    def _stiffen(self):
        b, changed = self.b, any(self.beams[g]["crack"] > .3 for g in self.groups)
        for g in self.groups:
            r = self.beams[g]
            if r["sagging"] > r["sag_limit"]:
                # A cross beam goes down with the long beams that carry it, so those are made stiffer first.
                target = g
                if g.startswith("cross"):
                    mains = [q for q in self.groups if q.startswith("main")]
                    target = max(mains, key=lambda q: self.beams[q]["sagging"] / self.beams[q]["sag_limit"]) if mains else g
                fixed = b.say["long"] if target.startswith("main") else b.say["beam"] if target in "xy" else None
                if not fixed and self.h[target] + 50 <= min(2000, self.room(target)):
                    self.h[target] += 50
                    changed = True
                elif self.w[target] + 50 <= 1000 and not (b.say["width"] and target in "xy"):
                    self.w[target] += 50
                    changed = True
        if max(self.top_move / self.top_limit, self.storey_move * b.sway_limit, self.theta / .25) > 1 and not b.say["column"]:
            self.c = {k: v + 50 for k, v in self.c.items()}
            changed = max(self.c.values()) <= 1200
        return changed

    # ---------- Stairs ----------

    def _stairs(self):
        b, m = self.b, self.b.m
        self.stair = None
        if not b.well:
            return
        i0, i1, j0, j1 = b.well
        lx, ly = float(b.xs[i1] - b.xs[i0]), float(b.ys[j1] - b.ys[j0])
        long, wide = max(lx, ly), min(lx, ly)
        H = float(max(b.hs))
        flight = (wide - .2) / 2
        for most, going in ((.175, .28), (.18, .26), (.19, .25)):  # The easiest stairs that fit.
            steps = 2 * math.ceil(H / most / 2)
            rise = H / steps
            rest = (long - (steps / 2 - 1) * going) / 2
            if rest >= min(flight, 1.0):
                break
        slope = math.hypot(rise, going) / going
        for t in range(125, 401, 25):
            d = t - max(25, FIRE[b.fire][3] - 20) - 6
            G = 25 * (t / 1000 * slope + rise / 2) + b.finishes
            w = 1.35 * G + 1.5 * b.corridor_load
            M = w * long ** 2 / 8
            if M * 1e6 / 1000 / d ** 2 / b.fck > .12:
                continue
            steel = m.bending(M, 1000, d)
            bars = choose_mesh(steel["As"], (100, 125, 150, 175, 200))
            rho, rho0 = steel["calculated"] / 1000 / d, math.sqrt(b.fck) * 1e-3
            base = 11 + 1.5 * math.sqrt(b.fck) * rho0 / rho + (3.2 * math.sqrt(b.fck) * (rho0 / rho - 1) ** 1.5 if rho < rho0 else 0)
            limit = base * min(1.5, bars[2] / steel["calculated"]) * 1.15 * 250 / max(250, b.sag_limit)  # 15% more for the flight.
            if long * 1000 / d <= limit:
                break
        MR = m.section([(d, bars[2])], t, 1000)["M"]
        self.stair = {"t": t, "d": d, "M": M, "MR": MR, "bars": bars, "span": long, "slim": long * 1000 / d, "limit": limit, "steps": steps, "rise": rise * 1000, "going": going * 1000, "width": flight, "landing": rest, "fits": rest >= min(flight, 1.0) - .01 and flight >= .9, "w": w, "V": w * long / 2, "VR": m.shear(1, 1000, d, bars[2])["VRdc"]}

    # ---------- Foundation ----------

    def _base(self):
        b = self.b
        self.feet = {(i, j): self.grid[i, j, 0] for i in range(self.nx) for j in range(self.ny) if self.col[i, j, 0]}
        where = np.array([self.feet[k] for k in self.feet])
        R = self.react.reshape(-1, 6, 7)[where]
        self.base = {k: R[q] for q, k in enumerate(self.feet)}  # Up, and the moments, for each case.
        self.wall_line = b.facade * b.hs[0]
        if not b.soil:
            return
        tries = [b.base_wish] if b.base_wish in ("pads", "raft") else ["pads", "raft"]
        trouble = ""
        for kind in tries:
            try:
                self.found = self._pads() if kind == "pads" else self._raft()
                break
            except ValueError as error:
                trouble = str(error)
                self.no_pads = trouble if kind == "pads" else ""
        uei._need(self.found, f"the foundation does not work: {trouble}")

    def _sls(self):
        """Service cases: permanent and imposed, and with the wind."""
        out = [(1, 1, 1, 0, 0, 0, 0)]
        if self.b.wind:
            out += [(1, .7, .7, sx, sy, 0, 0) for sx, sy in ((1, 0), (-1, 0), (0, 1), (0, -1))]
        return np.array(out, float)

    def _wall(self, i, j):
        """Ground storey wall that reaches the foundation near a column, kN."""
        b = self.b
        half = lambda at, q: (at[min(q + 1, len(at) - 1)] - at[max(q - 1, 0)]) / 2
        return self.wall_line * ((half(b.xs, i) if j in (0, self.ny - 1) else 0) + (half(b.ys, j) if i in (0, self.nx - 1) else 0))

    def _pads(self):
        b, m = self.b, self.b.m
        service, out = self._sls(), {}
        cover = 50
        for key, R in self.base.items():
            wall = self._wall(*key)
            c = self.size_of(*key)
            N, Mx, My = service @ R[2] + wall, np.abs(service @ R[3]), np.abs(service @ R[4])
            NU, MU = self.combos @ R[2] + 1.35 * wall, np.maximum(np.abs(self.combos @ R[3]), np.abs(self.combos @ R[4]))
            B, t = 1.0, b.say["raft"] or 400.0
            while True:
                while ((N + B * B * t / 1000 * 25) / B ** 2 + 6 * (Mx + My) / B ** 3).max() > b.soil:
                    B = round(B + .1, 1)
                    uei._need(B < 12, "the soil is too weak for separate footings")
                d = t - cover - 20
                q = (NU / B ** 2 + 6 * MU / B ** 3).max()
                arm = (B - c / 1000) / 2
                M = q * arm ** 2 / 2
                ok = M * 1e6 / 1000 / d ** 2 / b.fck < .1
                if ok:
                    bars = choose_mesh(m.bending(M, 1000, d)["As"], (100, 125, 150, 175, 200))
                    use = 0
                    for a in (.5, 1, 1.5, 2):  # Punching inside 2d, where the strength is larger (6.4.4).
                        r = a * d / 1000
                        if c / 2000 + r > B / 2:
                            break
                        inside = (c / 1000) ** 2 + 4 * c / 1000 * r + math.pi * r * r
                        u = 4 * c + 2 * math.pi * a * d
                        v = (NU.max() - NU.max() / B ** 2 * inside) * 1.15 * 1e3 / u / d
                        use = max(use, v / (m.punching(1, d, c, rho=bars[2] / 1000 / d)["limit"] * 2 / a))
                    V = q * max(arm - d / 1000, 0)
                    shear = V / m.shear(1, 1000, d, bars[2])["VRdc"]
                    ok = use <= 1 and shear <= 1
                if ok or b.say["raft"]:
                    uei._need(ok or M * 1e6 / 1000 / d ** 2 / b.fck < .16, "the footings are too thin")
                    break
                t += 50
                uei._need(t <= 1500, "the footings become too thick")
            full = N + B * B * t / 1000 * 25
            out[key] = {"B": B, "t": t, "d": d, "press": float((full / B ** 2 + 6 * (Mx + My) / B ** 3).max()), "M": M, "MR": m.section([(d, bars[2])], t, 1000)["M"], "bars": bars, "punch": use, "shear": shear, "N": float(N.max())}
        for (k, p), (l, q) in itertools.combinations(out.items(), 2):
            gap = max(abs(b.xs[k[0]] - b.xs[l[0]]), abs(b.ys[k[1]] - b.ys[l[1]])) - (p["B"] + q["B"]) / 2
            uei._need(gap > .3, f"separate footings would touch each other: {p['B']:.1f} m wide and only {max(abs(b.xs[k[0]] - b.xs[l[0]]), abs(b.ys[k[1]] - b.ys[l[1]])):.1f} m apart")
        t = max(p["t"] for p in out.values())
        return {"kind": "pads", "pads": out, "t": t, "press": max(p["press"] for p in out.values()), "punch": max(p["punch"] for p in out.values()), "bend": max(p["M"] / p["MR"] for p in out.values()), "shear": max(p["shear"] for p in out.values()),
                "volume": sum(p["B"] ** 2 * p["t"] / 1000 for p in out.values()), "steel": sum(2 * p["B"] ** 2 * p["bars"][2] * 7.85e-6 * 1000 * 1.1 for p in out.values()), "deep": 1.0 + t / 1000 - .4}

    def _plate(self, X, Y, t, ks):
        """A plate on springs: rectangular bending elements with 12 degrees of freedom. Returns a solver and the moments at the middle of each element."""
        D = self.b.E * (t / 1000) ** 3 / 12 / (1 - .04)
        Dm = D * np.array([[1, .2, 0], [.2, 1, 0], [0, 0, .4]])
        nx, ny = len(X), len(Y)
        number = lambda i, j: i * ny + j
        rows, cols, vals, made, mid = [], [], [], {}, []
        poly = lambda x, y: np.array([1, x, y, x * x, x * y, y * y, x ** 3, x * x * y, x * y * y, y ** 3, x ** 3 * y, x * y ** 3])
        dx = lambda x, y: np.array([0, 1, 0, 2 * x, y, 0, 3 * x * x, 2 * x * y, y * y, 0, 3 * x * x * y, y ** 3])
        dy = lambda x, y: np.array([0, 0, 1, 0, x, 2 * y, 0, x * x, 2 * x * y, 3 * y * y, x ** 3, 3 * x * y * y])
        curve = lambda x, y: -np.array([[0, 0, 0, 2, 0, 0, 6 * x, 2 * y, 0, 0, 6 * x * y, 0], [0, 0, 0, 0, 0, 2, 0, 0, 2 * x, 6 * y, 0, 6 * x * y], [0, 0, 0, 0, 2, 0, 0, 4 * x, 4 * y, 0, 6 * x * x, 6 * y * y]])
        for i, j in itertools.product(range(nx - 1), range(ny - 1)):
            a, c = X[i + 1] - X[i], Y[j + 1] - Y[j]
            size = (round(a, 6), round(c, 6))
            if size not in made:
                corner = [(-a / 2, -c / 2), (a / 2, -c / 2), (a / 2, c / 2), (-a / 2, c / 2)]
                C = np.linalg.inv(np.array([f(*p) for p in corner for f in (poly, dx, dy)]))
                K = np.zeros((12, 12))
                for (gx, wx), (gy, wy) in itertools.product(zip(*np.polynomial.legendre.leggauss(4)), repeat=2):
                    Bm, Nm = curve(gx * a / 2, gy * c / 2) @ C, poly(gx * a / 2, gy * c / 2) @ C
                    K += (Bm.T @ Dm @ Bm + ks * np.outer(Nm, Nm)) * wx * wy * a * c / 4
                made[size] = (K, Dm @ curve(0, 0) @ C)
            d = [3 * number(*p) + f for p in ((i, j), (i + 1, j), (i + 1, j + 1), (i, j + 1)) for f in range(3)]
            K, S = made[size]
            rows += [p for p in d for _ in d]
            cols += d * 12
            vals += K.ravel().tolist()
            mid.append((d, S))
        size = 3 * nx * ny
        lu = splu(coo_matrix((vals, (rows, cols)), (size, size)).tocsc())
        idx, mats = np.array([d for d, _ in mid]), np.array([S for _, S in mid])
        return lu, lambda u: np.einsum("eij,ejc->cei", mats, u[idx]).reshape(u.shape[1], nx - 1, ny - 1, 3)

    def _raft(self):
        b, m = self.b, self.b.m
        cover, first = 50, b.say["raft"] or max(400.0, math.ceil(max(np.diff(b.xs).max(), np.diff(b.ys).max()) * 1000 / 12 / 50) * 50)
        t, out, reason, best, spare, tried = first, .5, "", None, None, 0

        def price():
            """Concrete, with the digging and the layer below it."""
            return (b.xs[-1] + 2 * out) * (b.ys[-1] + 2 * out) * (t / 1000 + .25)

        def go_on():
            """The next size to try: thicker, and then wider and thin again, as long as it can still save concrete."""
            nonlocal t, out
            t += 100
            if b.say["raft"] or t > 1600 or (best and price() >= best["price"]):
                t, out = first, out + .5
                if out > (1.5 if best else 3) or best and price() >= best["price"]:
                    return False
            return True
        while True:
            tried += 1
            if tried > 1 and not go_on() or tried > 40:
                break
            lines = []
            for at in (b.xs, b.ys):
                marks = [-out, *at, at[-1] + out]
                v = [marks[0]]
                for p, q in zip(marks, marks[1:]):
                    v += list(np.linspace(p, q, max(1, math.ceil((q - p) / .8)) + 1)[1:])
                lines.append(np.array(v))
            X, Y = lines
            A = (X[-1] - X[0]) * (Y[-1] - Y[0])
            F = np.zeros((3 * len(X) * len(Y), 7))
            at = {}
            for (i, j), R in self.base.items():
                p = 3 * (int(np.argmin(np.abs(X - b.xs[i]))) * len(Y) + int(np.argmin(np.abs(Y - b.ys[j]))))
                at[i, j] = p
                F[p] += R[2]  # Down on the raft, which is positive w here.
                F[p, 0] += self._wall(i, j)
                F[p + 2] -= R[3]
                F[p + 1] += R[4]
            own = t / 1000 * 25 + (b.floor + b.finishes + b.partitions) * b.xs[-1] * b.ys[-1] / A  # The ground floor stands on the raft.
            bend, press, moves = [], [], []
            for ks in (b.soil / .025, b.soil / .025 * 3):  # The stiffness of soil is never known well, so both ends of the usual range are used.
                lu, moments = self._plate(X, Y, t, ks)
                u = lu.solve(F)
                w = u[::3].reshape(len(X), len(Y), 7)
                press.append(ks * np.einsum("ijc,lc->lij", w, self._sls()) + own)
                moves.append(np.einsum("ijc,c->ij", w, self._sls()[0]))
                bend.append(np.einsum("cijk,lc->lijk", moments(u), self.combos))
            high = max(float((p * 1).max()) for p in press)
            low = min(float(p.min()) for p in press)
            mean = float((np.einsum("lc,c->l", self._sls()[:1], F[::3].sum(axis=0))[0]) / A + own)
            if high > b.soil:
                reason = f"{high:.0f} kPa at the worst point against {b.soil:g} kPa"
                if not b.say["raft"]:
                    continue
            M = np.concatenate(bend)
            box = (1, max(1, round(1.2 / np.diff(X).mean())), max(1, round(1.2 / np.diff(Y).mean())))  # A bar row works together over about 1.2 m.
            wood = {("x", "bottom"): M[..., 0] + np.abs(M[..., 2]), ("x", "top"): -M[..., 0] + np.abs(M[..., 2]), ("y", "bottom"): M[..., 1] + np.abs(M[..., 2]), ("y", "top"): -M[..., 1] + np.abs(M[..., 2])}
            need, d = {}, t - cover - 25
            over = False
            for key, v in wood.items():
                v = uniform_filter(v, box, mode="nearest").max(axis=0).clip(0)
                if v.max() * 1e6 / 1000 / d ** 2 / b.fck > .1:
                    over = True
                need[key] = v
            steel = {}
            if not over:
                for key, v in need.items():
                    As = np.array([[m.bending(max(float(q), 1e-3), 1000, d)["As"] for q in row] for row in v])
                    basic = choose_mesh(max(float(np.quantile(As, .7)), m.least(1000, d)), (125, 150, 175, 200))
                    more = float(As.max()) - basic[2]
                    extra = min(((area(k) * 1000 / basic[1], k) for k in BARS[2:] if area(k) * 1000 / basic[1] >= more), default=None) if more > 0 else (0, 0)
                    if extra is None:
                        over = True
                        break
                    total = basic[2] + extra[0]
                    steel[key] = {"M": float(v.max()), "basic": basic, "extra": extra[1], "As": total, "MR": m.section([(d, total)], t, 1000)["M"], "zone": float((As > basic[2]).mean()), "where": As > basic[2]}
            punch, worst = 0.0, None
            if not over:
                for (i, j), R in self.base.items():
                    c = self.size_of(i, j)
                    N = float((self.combos @ R[2]).max()) + 1.35 * self._wall(i, j)
                    edge = [out * 1000] * ((i in (0, self.nx - 1)) + (j in (0, self.ny - 1)))
                    rho = math.sqrt(steel["x", "bottom"]["As"] * steel["y", "bottom"]["As"]) / 1000 / d
                    u1 = 4 * c + 4 * math.pi * d
                    if edge:  # Near an edge the perimeter is open.
                        u1 = min(u1, u1 / 2 ** len(edge) + 2 * out * 1000)
                    inside = min(((c + 4 * d) / 1000) ** 2 * .86, ((c + 4 * d) / 1000 / 2 + out) * (c + 4 * d) / 1000 * .86 if edge else 9e9)
                    V = max(N - mean * 1.2 * inside * .8, .3 * N)
                    beta = {0: 1.15, 1: 1.4, 2: 1.5}[len(edge)]
                    use = beta * V * 1e3 / u1 / d / m.punching(1, d, c, rho=rho)["limit"]
                    if use > punch:
                        punch, worst = use, {"where": (i, j), "N": N, "V": V, "stress": beta * V * 1e3 / u1 / d, "limit": m.punching(1, d, c, rho=rho)["limit"]}
            if over or punch > 1:
                reason = "it would break in bending" if over else "a column would punch through it"
                if over or not b.say["raft"]:
                    continue
            if high > b.soil or punch > 1:  # The thickness that the person chose does not pass. They still see it, with the checks that fail.
                trouble = max(high / b.soil, punch)
                if spare is None or trouble < spare[0]:
                    spare = (trouble, self._raft_made(t, d, out, A, X, Y, press, high, low, mean, need, steel, punch, worst, moves[0], price()))
                continue
            if best is None or price() < best["price"]:
                best = self._raft_made(t, d, out, A, X, Y, press, high, low, mean, need, steel, punch, worst, moves[0], price())
        best = best or (spare and spare[1])
        uei._need(best, f"the building is too heavy for this soil, even on a raft under all of it ({reason}). Use piles, improve the soil or make the building lighter")
        return best

    def _raft_made(self, t, d, out, A, X, Y, press, high, low, mean, need, steel, punch, worst, moves, price):
        weight = sum(A * (s["basic"][2] + (s["extra"] and area(s["extra"]) * 1000 / s["basic"][1]) * min(1, s["zone"] * 1.5)) for s in steel.values()) * 7.85e-3 * 1.12
        return {"kind": "raft", "price": price, "t": t, "d": d, "out": out, "A": A, "X": X, "Y": Y, "pressure": np.max([p.max(axis=0) for p in press], axis=0), "press": high, "low": low, "mean": mean, "need": need, "steel_of": steel, "punch": punch, "worst": worst, "bend": max(s["M"] / s["MR"] for s in steel.values()),
                "volume": A * t / 1000, "steel": weight, "deep": .3 + t / 1000, "moves": moves}

    # ---------- Totals ----------

    def volumes(self):
        b, out = self.b, {}
        net = b.xs[-1] * b.ys[-1]
        out["Slabs"] = net * self.slab / 1000 * self.n
        for g in self.groups:
            r = [q for q in self.runs if q["group"] == g]
            out[self.NAMES[g]] = sum(q["L"] for q in r) * self.w[g] / 1000 * (self.h[g] - self.slab) / 1000
        for kind, p in self.pillars.items():
            out["Columns beside the open space" if kind else "Columns"] = sum(b.hs[k[2]] for k in self.posts if bool(self.near[k[0], k[1]]) == kind) * (p["c"] / 1000) ** 2
        if self.stair:
            s = self.stair
            out["Stairs"] = 2 * s["width"] * (s["span"] * s["t"] / 1000 * 1.15 + s["steps"] / 2 * s["rise"] * s["going"] / 2e6) * self.n
        if self.found:
            out["Foundation"] = self.found["volume"]
        return out

    def masses(self):
        """Steel in kg from the bars that were chosen, with 10 to 15% for laps and hooks."""
        b, out, kg = self.b, {}, 7.85e-6 * 1000
        net, s = b.xs[-1] * b.ys[-1], self.slabs
        out["Slabs"] = net * self.n * (s["low"][2] + s["other"][2] + .6 * 2 * s["top"][2]) * kg * 1.1
        for g in self.groups:
            r = self.beams[g]
            length = sum(q["L"] for q in self.runs if q["group"] == g)
            k, legs, step = r["links"]
            ring = (2 * (r["w"] + r["h"] - 4 * b.cover) + (legs - 2) * (r["h"] - 2 * b.cover) + 20 * k) / 1000
            out[self.NAMES[g]] = length * ((r["bottom"]["As"] + .55 * r["top"]["As"] + 2 * area(12) * .5) * kg * 1.15 + ring * 1000 / step * area(k) * kg)
        for kind, p in self.pillars.items():
            length = sum(b.hs[k[2]] for k in self.posts if bool(self.near[k[0], k[1]]) == kind)
            k, step = p["ties"]
            ring = (4 * (p["c"] - 2 * b.cover) + 24 * k) / 1000 * (1 + .35 * (p["count"] > 4))
            out["Columns beside the open space" if kind else "Columns"] = length * (p["As"] * kg * 1.18 + ring * 1000 / step * area(k) * kg)
        if self.stair:
            s = self.stair
            out["Stairs"] = 2 * s["width"] * s["span"] * 1.15 * (s["bars"][2] + 500) * kg * 1.1 * self.n
        if self.found:
            out["Foundation"] = self.found["steel"]
        return out

    def concrete(self):
        return float(sum(self.volumes().values()))

    def steel_mass(self):
        return float(sum(self.masses().values()) / 1000)

    def cost(self):
        return self.concrete() + 8 * self.steel_mass()

    def long_depth(self):
        return max((self.h[g] for g in self.groups if g.startswith("main")), default=None)

    def clear_open(self):
        """The clear height under the deepest beam over an open space, m."""
        out = [b_ for z in self.b.zones for b_ in [self.b.hs[z[0]] - max((self.h[r["group"]] for r in self.runs if r["k"] == z[0] + 1 and (self._over(r, z) or r["long"])), default=self.slab) / 1000]]
        return float(min(out)) if out else None

    def clear_usual(self):
        return float(min(self.b.hs[r["k"] - 1] - self.h[r["group"]] / 1000 for r in self.runs if r["group"] in "xy"))

    def failed(self):
        b, out = self.b, []
        out += [f"{self.NAMES[g].lower()} are overloaded" for g, r in self.beams.items() if r["use"] > 1 or r["why"]]
        out += [f"{self.NAMES[g].lower()} sag too much" for g, r in self.beams.items() if r["sagging"] > r["sag_limit"]]
        out += [f"{self.NAMES[g].lower()} crack too wide" for g, r in self.beams.items() if r["crack"] > .3]
        out += ["columns are overloaded" for r in self.pillars.values() if r["use"] > 1]
        if max(self.top_move / self.top_limit, self.storey_move * b.sway_limit) > 1:
            out.append("it moves too much in the wind")
        if self.theta > .25:
            out.append("it is not stiff enough to stay upright")
        if b.zones and self.clear_open() < b.open_headroom - 1e-6:
            out.append("the open space is too low")
        if self.found and (self.found["press"] > b.soil or self.found["punch"] > 1 or self.found["bend"] > 1):
            out.append("the foundation is overloaded")
        return list(dict.fromkeys(out))
