"""The drawings of a concrete building, set out as an engineering office does: floor plans, elevations, sections, framing, foundation and reinforcement. See buildings.py."""
import math

import numpy as np
from scipy.ndimage import label

import uei
from buildings import KEYS
from sheets import SCALES

OUT, IN = .225, .15  # Thickness of outside and inside walls, m.
LETTERS = "ABCDEFGHJKLMNPQRSTUVWXYZ"
ORDER = ["first", "second", "third", "fourth", "fifth", "sixth"]
mm = lambda v: f"{v * 1000:.0f}"
rod = lambda m: f"H{m[0]}-{m[1]}"  # Bars of a mesh: size and distance.


def _input(b, name, e):
    """The input behind one of several distances or heights."""
    if name not in b.names:
        return KEYS.get(name)
    which = b.names[name][e]
    return KEYS.get(f"{name}, {ORDER[which]} size" if which < 6 else f"{name}, size {which + 1}")


def _sheet(b, title):
    return uei.sheet(title, project=b.title, ticks=True)


# ---------- Rooms, walls, doors and windows ----------

class Floor:
    """What stands on one storey besides the structure. Made from the rooms that were given, or set out along the corridor."""

    def __init__(self, b, s, storey):
        self.b, self.s, self.k = b, s, storey
        X, Y = b.xs, b.ys
        self.W, self.D = float(X[-1]), float(Y[-1])
        self.halls = [(float(X[z[1]]), float(Y[z[3]]), float(X[z[2]]), float(Y[z[4]]), b.hall_names[n]) for n, z in enumerate(b.zones) if z[0] == storey]
        self.well = (float(X[b.well[0]]), float(Y[b.well[2]]), float(X[b.well[1]]), float(Y[b.well[3]])) if b.well else None
        self.lane = None
        if b.lane:
            axis, p, q = b.lane
            self.lane = (axis, float((X if axis == 0 else Y)[p]), float((X if axis == 0 else Y)[q]))  # Across this axis it lies between the two values, and it runs along the other.
        self.rooms = [dict(r) for r in b.rooms if int(r.get("storey", 1)) == storey + 1] if b.rooms is not None else None
        self.entrance = None
        if self.rooms is None:
            self.rooms = self._set_out() if self.lane else []
        else:
            self.rooms = [{"name": str(r.get("name", "Room")), "box": (float(r["x"][0]), float(r["y"][0]), float(r["x"][1]), float(r["y"][1]))} for r in self.rooms]
        self._walls()

    def _free(self):
        """The part of the corridor that is not taken by a hall or the stairs."""
        axis, p, q = self.lane
        low, high = 0.0, self.D if axis == 0 else self.W
        for x0, y0, x1, y1, *_ in [*self.halls, *([self.well] if self.well else [])]:
            a, c, e, f = (x0, x1, y0, y1) if axis == 0 else (y0, y1, x0, x1)
            if a < q - .01 and c > p + .01:
                if e <= low + .01:
                    low = max(low, f)
                elif f >= high - .01:
                    high = min(high, e)
        return low, high

    def _set_out(self):
        """Rooms of two bays or so along both sides of the corridor, and an entrance when the corridor does not reach an outside wall."""
        axis, p, q = self.lane
        at = [float(v) for v in (self.b.ys if axis == 0 else self.b.xs)]
        wide = self.W if axis == 0 else self.D
        low, high = self._free()
        end = at[-1]
        made, rooms = [], []
        for side, (a, c) in enumerate(((0.0, p), (q, wide))):
            if c - a < 1.5:
                continue
            box = lambda u, v: (a, u, c, v) if axis == 0 else (u, a, v, c)
            taken = [(h[1], h[3]) if axis == 0 else (h[0], h[2]) for h in self.halls if (h[0] < c and h[2] > a if axis == 0 else h[1] < c and h[3] > a)]
            bays = [(u, v) for u, v in zip(at, at[1:]) if not any(u < f - .01 and v > e + .01 for e, f in taken)]
            if self.k == 0 and side == 0 and low > .01 and high < end - .01 and bays:
                near = min(bays, key=lambda g: abs((g[1] - high)) if g[1] <= high + .01 else 99)
                bays.remove(near)
                self.entrance = {"name": "Entrance", "box": box(*near), "open": True}
                rooms.append(self.entrance)
            go = []
            for g in bays + [None]:
                if go and (g is None or g[0] > go[1] + .01 or go[1] - go[0] >= 6.5):
                    made.append(box(*go))
                    go = []
                if g:
                    go = [go[0] if go else g[0], g[1]]
        return rooms + [{"name": f"{self.b.use} {self.k * 100 + n + 1}", "box": r, "number": True} for n, r in enumerate(made)]

    def _walls(self):
        W, D = self.W, self.D
        lines = {}  # (axis, where): the stretches of inside wall on that line.
        def wall(axis, at, a, e):
            if .05 < at < (D if axis == 0 else W) - .05 and e - a > .05:
                lines.setdefault((axis, round(at, 3)), []).append((a, e))
        lane = None
        if self.lane:
            axis, p, q = self.lane
            lane = (p, 0.0, q, D) if axis == 0 else (0.0, p, W, q)
        boxes = [(r["box"], r.get("open")) for r in self.rooms] + [(h[:4], False) for h in self.halls] + ([(self.well, True)] if self.well else [])
        for (x0, y0, x1, y1), is_open in boxes:
            for axis, at, a, e in ((0, y0, x0, x1), (0, y1, x0, x1), (1, x0, y0, y1), (1, x1, y0, y1)):
                mid = (a + e) / 2
                if is_open and lane:  # Open towards the corridor.
                    px, py = (mid, at) if axis == 0 else (at, mid)
                    if lane[0] - .05 < px < lane[2] + .05 and lane[1] - .05 < py < lane[3] + .05:
                        along_edge = (abs(at - lane[1]) < .05 or abs(at - lane[3]) < .05) if axis == 0 else (abs(at - lane[0]) < .05 or abs(at - lane[2]) < .05)
                        if not along_edge or (x0, y0, x1, y1) != self.well:
                            continue
                wall(axis, at, a, e)
        self.inside = []
        for (axis, at), parts in lines.items():
            go = None
            for a, e in sorted(parts) + [(1e9, 1e9)]:
                if go and a > go[1] + .01:
                    self.inside.append((axis, at, *go))
                    go = None
                go = [go[0], max(go[1], e)] if go else [a, e]
        # Doors.
        self.doors = []
        spot = lambda axis, at, a, e: any(w[0] == axis and abs(w[1] - at) < .03 and w[2] - .03 <= a and w[3] + .03 >= e for w in self.inside)
        def door(axis, at, a, e, into, wide):
            """into: +1 when the door opens towards larger values."""
            self.doors.append((axis, at, a, a + wide, into, wide > 1.3))
        half = max(self.s.c.values()) / 2000 + .15
        foot = None  # The side of the stairs where a floor is reached: the axis along which they run, and the landing there.
        if self.well and self.s.stair:
            x0, y0, x1, y1 = self.well
            way = 0 if x1 - x0 >= y1 - y0 else 1
            a, e, land = (x0, x1, self.s.stair["landing"]) if way == 0 else (y0, y1, self.s.stair["landing"])
            foot = (way, a, a + land) if a > .01 else (way, e - land, e)
        def stairs(axis, at, a, e):
            """The part of this wall where a door can lead to the landing of the stairs."""
            if not foot or lane:
                return None
            x0, y0, x1, y1 = self.well
            if axis == foot[0] and min(abs(at - v) for v in ((y0, y1) if axis == 0 else (x0, x1))) < .05:
                return (max(a, foot[1]), min(e, foot[2])) if min(e, foot[2]) - max(a, foot[1]) > .8 else None
            near = (foot[1] if foot[1] in (x0, y0) else foot[2])
            if axis != foot[0] and abs(at - near) < .05:
                low, high = max(a, y0 if axis == 1 else x0), min(e, y1 if axis == 1 else x1)
                return (low, high) if high - low > 1 else None
            return None
        for r in self.rooms:
            if r.get("open"):
                continue
            x0, y0, x1, y1 = r["box"]
            sides = [(0, y0, x0, x1, 1), (0, y1, x0, x1, -1), (1, x0, y0, y1, 1), (1, x1, y0, y1, -1)]
            def rank(w):
                axis, at, a, e, _ = w
                if lane and axis != self.lane[0] and (abs(at - self.lane[1]) < .05 or abs(at - self.lane[2]) < .05):
                    return 0
                if stairs(axis, at, a, e):
                    return .5
                inner = .05 < at < (D if axis == 0 else W) - .05
                beside = max((min(e, (o["box"][2] if axis == 0 else o["box"][3])) - max(a, (o["box"][0] if axis == 0 else o["box"][1])) for o in self.rooms if o is not r and any(abs(v - at) < .05 for v in ((o["box"][1], o["box"][3]) if axis == 0 else (o["box"][0], o["box"][2])))), default=0)
                taken = any(d[0] == axis and abs(d[1] - at) < .05 and d[2] > a and d[3] < e for d in self.doors)
                return 1 + (1 / (beside + 1) if beside > 1 else 1.5) + 2 * taken if inner else 4
            axis, at, a, e, into = min(sides, key=rank)
            landing = stairs(axis, at, a, e)
            if landing:
                post = max(self.s.c.values()) / 2000 + .05
                low, high = landing
                wide = min(.9, high - low - post)
                door(axis, at, (low + post) if abs(low - a) < .3 or foot[1] == low else high - post - wide, 0, into, wide)
            elif e - a > 2 * half + .9:
                door(axis, at, a + half, e, into, .9 if (x1 - x0) * (y1 - y0) < 80 else 1.5)
        for x0, y0, x1, y1, _ in self.halls:
            if lane:
                axis, p, q = self.lane
                for at, into in ((x0, 1), (x1, -1)) if axis == 1 else ((y0, 1), (y1, -1)):
                    if spot(1 if axis == 1 else 0, at, (p + q) / 2 - .75, (p + q) / 2 + .75):
                        door(1 if axis == 1 else 0, at, (p + q) / 2 - .75, 0, into, 1.5)
            if self.k == 0:  # Ways out.
                for axis, at, a, e, into, edge in ((0, y0, x0, x1, -1, 0), (0, y1, x0, x1, 1, D), (1, x0, y0, y1, -1, 0), (1, x1, y0, y1, 1, W)):
                    if abs(at - edge) < .05 and len(self.doors) < 60 and sum(d[5] and (d[1] in (0, D) if d[0] == 0 else d[1] in (0, W)) for d in self.doors) < 2:
                        lines_ = [float(v) for v in (self.b.xs if axis == 0 else self.b.ys) if a - .01 <= v <= e + .01]
                        u, v = max(list(zip(lines_, lines_[1:]))[::-1], key=lambda g: round(g[1] - g[0], 2))  # The last of the widest, so that a section can pass beside it.
                        door(axis, at, (u + v) / 2 - .9, 0, into, 1.8)
        if self.k == 0:
            if self.entrance:
                x0, y0, x1, y1 = self.entrance["box"]
                axis = self.lane[0]
                door(0 if axis == 1 else 1, 0.0, ((x0 + x1) if axis == 1 else (y0 + y1)) / 2 - .9, 0, -1, 1.8)
            elif lane:
                low, high = self._free()
                axis, p, q = self.lane
                for at, free, into in ((0.0, low < .01, -1), (D if axis == 0 else W, high > (D if axis == 0 else W) - .01, 1)):
                    if free and q - p > 1.6:
                        wide = min(1.8, q - p - 1)
                        door(0 if axis == 0 else 1, at, (p + q) / 2 - wide / 2, 0, into, wide)
            if not any((d[1] in (0.0, D)) if d[0] == 0 else (d[1] in (0.0, W)) for d in self.doors):
                u, v = max(zip(self.b.xs, self.b.xs[1:]), key=lambda g: round(float(g[1] - g[0]), 2))
                wide = min(1.8, (v - u) / 2)
                door(0, 0.0, float(u + v) / 2 - wide / 2, 0, -1, wide)
        # Windows, one in every stretch of outside wall between columns and inside walls.
        self.windows = []
        for axis, at in ((0, 0.0), (0, D), (1, 0.0), (1, W)):
            stops = sorted({round(float(v), 3) for v in (self.b.xs if axis == 0 else self.b.ys)} | {w[1] for w in self.inside if w[0] != axis and (w[2] < .05 if at == 0 else w[3] > (D if axis == 0 else W) - .05)})
            for a, e in zip(stops, stops[1:]):
                room = e - a - 2 * half
                if room < .8 or any(d[0] == axis and abs(d[1] - at) < .05 and d[3] > a and d[2] < e for d in self.doors):
                    continue
                wide = min(room, max(.8, .5 * (e - a)), 2.4)
                wide = math.floor(wide * 10) / 10
                self.windows.append((axis, at, (a + e) / 2 - wide / 2, (a + e) / 2 + wide / 2))

    def solid(self):
        """Every piece of wall as a rectangle, without the openings."""
        W, D, out = self.W, self.D, []
        h = OUT / 2
        walls = [(0, 0.0, -h, W + h, OUT), (0, D, -h, W + h, OUT), (1, 0.0, -h, D + h, OUT), (1, W, -h, D + h, OUT)] + [(axis, at, a, e, IN) for axis, at, a, e in self.inside]
        for axis, at, a, e, t in walls:
            holes = sorted([g for g in [(d[2], d[3]) for d in self.doors if d[0] == axis and abs(d[1] - at) < .05] + [(w[2], w[3]) for w in self.windows if w[0] == axis and abs(w[1] - at) < .05] if g[0] >= a - .01 and g[1] <= e + .01])
            go = a
            for u, v in holes + [(e, e)]:
                if u > go:
                    out.append((go, at - t / 2, u, at + t / 2) if axis == 0 else (at - t / 2, go, at + t / 2, u))
                go = max(go, v)
        return out


def _outline(rects):
    """The edges of several rectangles that are joined together, without the lines between them."""
    xs, ys = sorted({round(v, 4) for r in rects for v in (r[0], r[2])}), sorted({round(v, 4) for r in rects for v in (r[1], r[3])})
    at, up = {v: i for i, v in enumerate(xs)}, {v: i for i, v in enumerate(ys)}
    full = np.zeros((len(xs) + 1, len(ys) + 1), bool)
    for x0, y0, x1, y1 in rects:
        full[at[round(x0, 4)] + 1:at[round(x1, 4)] + 1, up[round(y0, 4)] + 1:up[round(y1, 4)] + 1] = True
    out = []
    for grid, a, c, turn in ((full, xs, ys, False), (full.T, ys, xs, True)):
        for j in range(len(c)):  # Lines along a at c[j].
            go = None
            for i in range(len(a) - 1 + 1):
                edge = i < len(a) - 1 and grid[i + 1, j] != grid[i + 1, j + 1]
                side = edge and grid[i + 1, j]
                if go and (not edge or side != go[1]):
                    out.append((c[j], go[0], c[j], a[i]) if turn else (go[0], c[j], a[i], c[j]))
                    go = None
                if edge and not go:
                    go = (a[i], side)
    return out


# ---------- Parts that several drawings share ----------

def _grid(v, b, s, out, total=True):
    """Grid lines with their names, the distances between them and the whole size."""
    X, Y, sheet, k = b.xs, b.ys, v.sheet, v.scale
    far = out + 21 / k
    for i, x in enumerate(X):
        v.line(x, -out - 1 / k, x, Y[-1] + far, layer="center")
        a = v.at(x, Y[-1] + far)
        sheet.circle(a[0], a[1] + 3.6, 3.6, layer="outline")
        sheet.text(a[0], a[1] + 2.3, str(i + 1), 2.2, "middle", bold=True)
    for j, y in enumerate(Y):
        v.line(-far, y, X[-1] + out + 1 / k, y, layer="center")
        a = v.at(-far, y)
        sheet.circle(a[0] - 3.6, a[1], 3.6, layer="outline")
        sheet.text(a[0] - 3.6, a[1] - 1.3, LETTERS[j % 24], 2.2, "middle", bold=True)
    for e in range(len(X) - 1):
        v.dim((X[e], Y[-1] + out), (X[e + 1], Y[-1] + out), 9, mm(X[e + 1] - X[e]), input=_input(b, "Column spacing along the length", e))
    for e in range(len(Y) - 1):
        v.dim((-out, Y[e]), (-out, Y[e + 1]), 9, mm(Y[e + 1] - Y[e]), input=_input(b, "Column spacing across", e))
    if total and len(X) > 2:
        v.dim((X[0], Y[-1] + out), (X[-1], Y[-1] + out), 16, mm(X[-1]))
    if total and len(Y) > 2:
        v.dim((-out, Y[0]), (-out, Y[-1]), 16, mm(Y[-1]))


def _room(b, out, low=12, right=10):
    """The window of a plan, with the place that the grid lines and sizes need, for the scale that fits on the sheet."""
    W, D = b.xs[-1] + 2 * out, b.ys[-1] + 2 * out
    k = min((390 - 30 - right) / W, (241 - 30 - low) / D)
    k = 1000 / next(n for n in SCALES if 1000 / n <= k)
    if low / k < 1.1:  # A door that opens outwards needs its place above the title.
        k = min(k, (241 - 30) / (D + 1.1))
        k, low = (lambda q: (q, max(low, 1.1 * q)))(1000 / next(n for n in SCALES if 1000 / n <= k))
    return (-out - 30 / k, -out - low / k, b.xs[-1] + out + right / k, b.ys[-1] + out + 30 / k), 1000 / k


def _plan(b, s, sheet, title, out=.3, box=(14, 34, 406, 285)):
    window, scale = _room(b, out)
    return sheet.view(title, window, box, "m", scale)


def _columns(v, b, s, storey, names=False):
    for (i, j, k) in s.posts:
        if k == storey:
            c = s.size_of(i, j) / 1000
            part = "Columns beside the open space" if s.near[i, j] else "Columns"
            v.rect(b.xs[i] - c / 2, b.ys[j] - c / 2, c, c, layer="steel", fill="ink", part=part)
            if names:
                v.text(b.xs[i] + c / 2, b.ys[j] + c / 2, _mark(s, i, j), dx=.8, dy=.8, size=1.7, bold=True, part=part)


_mark = lambda s, i, j: "C2" if s.near[i, j] and len(s.pillars) > 1 else "C1"


def _cut(v, b, axis, at, name):
    """The mark that shows where a section is taken, and which way it looks."""
    X, Y, k, sheet = b.xs, b.ys, v.scale, v.sheet
    a, c = (v.at(0, at), v.at(X[-1], at)) if axis == 0 else (v.at(at, 0), v.at(at, Y[-1]))
    ends = [(a[0] - 5.5, a[1]), (c[0] + 5.5, c[1])] if axis == 0 else [(a[0], a[1] - 5.5), (c[0], c[1] + 5.5)]
    for n, (x, y) in enumerate(ends):
        s = -1 if n == 0 else 1
        if axis == 0:
            sheet.line(x - s * 3, y, x + s * 2.5, y, layer="steel")
            sheet.arrow(x + s * 2.5, y, x + s * 2.5, y + 5.5, layer="steel", head=2)
            sheet.text(x + s * 2.5, y - 4, name, 2.4, "middle", bold=True)
        else:
            sheet.line(x, y - s * 3, x, y + s * 2.5, layer="steel")
            sheet.arrow(x, y + s * 2.5, x + 5.5, y + s * 2.5, layer="steel", head=2)
            sheet.text(x - 2.6, y + s * 2.5 - 1.3, name, 2.4, "middle", bold=True)


def _level(v, x, z, side=-1, name=""):
    """The sign for a level: a small triangle with the height."""
    a, c = v.at(x, z)
    a += side * 5
    v.sheet.line(a - side * 4, c, a + side * 13, c, layer="thin")
    v.sheet.poly([(a, c), (a - 1.3, c + 2.1), (a + 1.3, c + 2.1)], layer="outline", fill="ink")
    v.sheet.text(a + side * 2.4, c + .9, f"{'+' if z > 0 else ''}{z:.3f}" if abs(z) > 1e-9 else "±0.000", 1.7, "start" if side > 0 else "end")
    if name:
        v.sheet.text(a + side * 2.4, c - 3.3, name, 1.5, "start" if side > 0 else "end")


def _ground(v, a, e, gaps=()):
    """The line of the ground, with short strokes below it."""
    k = v.scale
    for u, w in zip([a, *[g[1] for g in gaps]], [*[g[0] for g in gaps], e]):
        v.line(u, 0, w, 0, layer="steel")
        n = int((w - u) * k / 5)
        for q in range(n):
            x, y = v.at(u, 0)
            for d in (0, 1.1, 2.2):
                v.sheet.line(x + 5 * q + 2.4 + d * .9, y - .1, x + 5 * q + .9 + d * .9, y - 1.9, layer="thin")


def _north(sheet, x, y):
    sheet.circle(x, y, 5, layer="thin")
    sheet.poly([(x, y + 6.4), (x - 2, y - 3.4), (x, y - 1.8)], layer="outline", fill="ink")
    sheet.poly([(x, y + 6.4), (x + 2, y - 3.4), (x, y - 1.8)], layer="outline")
    sheet.text(x, y + 7.4, "N", 2, "middle", bold=True)


def _stairs_plan(v, b, s, first, last, arrow=True):
    """Two flights with their steps, and an arrow that goes up."""
    if not s.stair:
        return
    t, n = s.stair, s.stair["steps"] // 2
    i0, i1, j0, j1 = b.well
    x0, x1, y0, y1 = float(b.xs[i0]), float(b.xs[i1]), float(b.ys[j0]), float(b.ys[j1])
    along = (x1 - x0) >= (y1 - y0)
    L, wide = (x1 - x0, y1 - y0) if along else (y1 - y0, x1 - x0)
    low = (x0 if along else y0) > .01  # The corridor comes from the lower side, unless the stairs stand at that end.
    P = lambda u, w: ((x0 + (u if low else L - u), y0 + w) if along else (x0 + w, y0 + (u if low else L - u)))
    line = lambda a, c, **style: v.line(*P(*a), *P(*c), part="Stairs", **style)
    g, land, f = t["going"] / 1000, t["landing"], t["width"]
    end = land + (n - 1) * g
    gap = (wide - 2 * f) / 2
    for side in (0, 1):
        a = .0 if side == 0 else wide - f
        for k in range(n):
            if first and side == 1 and not last:
                line((land + k * g, a), (land + k * g, a + f), layer="hidden")
            else:
                line((land + k * g, a), (land + k * g, a + f), layer="thin")
    for w in (f, wide - f):
        line((land, w), (end, w), layer="outline")
    line((land, f), (land, wide - f), layer="outline")
    line((end, f), (end, wide - f), layer="outline")
    if arrow:
        a, c = P(land - .25, f / 2), P(end + .4, f / 2)
        v.line(*a, *c, layer="thin")
        v.line(*c, *P(end + .4, wide - f / 2), layer="thin")
        v.arrow(*P(end + .4, wide - f / 2), *P(land if not first else land + 1.2 * g, wide - f / 2), layer="thin", head=1.8)
        v.sheet.circle(*v.at(*a), .5, layer="thin", fill="ink")
        v.text(*P(land - .3, f / 2), "UP", size=1.5, anchor="middle", dy=1.4)


# ---------- The sheets ----------

def drawing(b, s):
    b.floors = []
    for k in range(s.n):
        b.floors.append(Floor(b, s, k))
    X, Y = b.xs, b.ys
    # Where the two sections are taken: lengthways between two lines, and across through the first bay, or through the open space.
    z = b.zones[0] if b.zones else None
    wide = lambda at, low, high: max(range(low, high), key=lambda e: -abs(e + .5 - (low + high) / 2))
    j = wide(Y, z[3], z[4]) if z else (b.lane[1] if b.lane and b.lane[0] == 1 else wide(Y, 0, len(Y) - 1))
    i = z[1] if z else wide(X, 0, len(X) - 1)
    busy = [(d[2] - .5, d[3] + .5) for f in b.floors for d in f.doors if d[0] == 0 and (d[1] < .05 or d[1] > Y[-1] - .05)]  # Beside the doors, so that the marks can be read.
    spots = [float(X[i] + t * (X[i + 1] - X[i])) for t in (.55, .4, .7, .25, .8, .15, .88)]
    cuts = {"A": (0, float(Y[j] + Y[j + 1]) / 2), "B": (1, next((x for x in spots if not any(a < x < e for a, e in busy)), spots[0]))}
    _floor_plans(b, s, cuts)
    _elevations(b, s)
    _sections(b, s, cuts)
    _framing(b, s, cuts)
    if s.found:
        _foundation(b, s)
    _slab_steel(b, s)
    _beam_sheets(b, s)
    _column_sheet(b, s)
    if s.stair:
        _stair_sheet(b, s)


def _floor_plans(b, s, cuts):
    same = {}
    for f in b.floors:  # Floors that are alike share one drawing.
        key = (tuple(f.inside), tuple(f.doors), tuple(f.windows), tuple(h[:4] for h in f.halls), s.col[:, :, f.k].tobytes(), f.k == 0 and bool(s.stair))
        same.setdefault(key, []).append(f)
    for group in same.values():
        f = group[0]
        names = ["Ground floor plan" if f.k == 0 else f"{ORDER[f.k - 1].capitalize() if f.k <= 6 else f'Floor {f.k}'} floor plan"]
        if len(group) > 1:
            last = group[-1].k
            names = [f"Typical floor plan, floors {f.k or 'ground'} to {last}"]
        sheet = _sheet(b, names[0])
        v = _plan(b, s, sheet, names[0])
        rects = f.solid()
        for x0, y0, x1, y1 in _outline(rects):
            v.line(x0, y0, x1, y1, layer="steel", part="Walls")
        for axis, at, a, e in f.windows:
            for t in (-OUT / 2, -.02, .02, OUT / 2):
                v.line(*((a, at + t, e, at + t) if axis == 0 else (at + t, a, at + t, e)), layer="thin", part="Windows")
            for u in (a, e):
                v.line(*((u, at - OUT / 2, u, at + OUT / 2) if axis == 0 else (at - OUT / 2, u, at + OUT / 2, u)), layer="outline", part="Windows")
        for axis, at, a, e, into, double in f.doors:
            leaves = [(a, 1, (e - a) / 2), (e, -1, (e - a) / 2)] if double else [(a, 1, e - a)]
            for h, way, r in leaves:
                P = (lambda u, w: (u, at + w)) if axis == 0 else (lambda u, w: (at + w, u))
                v.line(*P(h, 0), *P(h, into * r), layer="outline", part="Doors")
                turn = [P(h + way * r * math.sin(q), into * r * math.cos(q)) for q in np.linspace(0, math.pi / 2, 10)]
                v.poly(turn, layer="thin", closed=False, part="Doors")
        _columns(v, b, s, f.k)
        _grid(v, b, s, .3)
        _stairs_plan(v, b, s, f.k == 0, False)
        tags = [(r["name"].rsplit(" ", 1)[0] if len(group) > 1 and r.get("number") else r["name"], r["box"]) for r in f.rooms] + [(h[4], h[:4]) for h in f.halls]
        if f.lane:
            low, high = f._free()
            axis, p, q = f.lane
            tags.append(("Corridor", (p, low, q, high) if axis == 0 else (low, p, high, q)))
        if not tags:
            tags = [("Open floor", (0, 0, f.W, f.D))]
        if f.well:
            x0, y0, x1, y1 = f.well
        for name, (x0, y0, x1, y1) in tags:
            if x1 - x0 < .5 or y1 - y0 < .5:
                continue
            x, y = (x0 + x1) / 2, (y0 + y1) / 2
            tall = (y1 - y0) > 2.2 * (x1 - x0) and (x1 - x0) * v.scale < 30
            if tall:
                v.text(x, y, f"{name}, {(x1 - x0) * (y1 - y0):.0f} m²", size=1.9, anchor="middle", turn=90, bold=True)
                continue
            # Kept off the grid lines, which run through the middle of a room of two bays.
            v.text(x, y, name.upper(), size=2, anchor="middle", dy=3.4, bold=True)
            if (y1 - y0) * v.scale > 22:
                v.text(x, y, f"{mm(x1 - x0)} × {mm(y1 - y0)}", size=1.6, anchor="middle", dy=-1)
                v.text(x, y, f"{(x1 - x0) * (y1 - y0):.0f} m²", size=1.6, anchor="middle", dy=-5)
        for name, (axis, at) in cuts.items():
            _cut(v, b, axis, at, name)
        _north(sheet, 396, 268)
        sheet.note("1. All dimensions are in millimetres and all levels in metres. Do not scale from this drawing.")
        sheet.note(f"2. Outside walls {OUT * 1000:.0f} mm, inside walls {IN * 1000:.0f} mm. Columns are shown solid.")
        sheet.note("3. Rooms, doors and windows are a first layout. Ways of escape and toilets must follow the building rules." if b.rooms is None else "3. Ways of escape must follow the building rules.")
        sheet.done(names[0].lower().replace(",", ""))


def _elevations(b, s):
    W, D, H = float(b.xs[-1]), float(b.ys[-1]), float(b.zs[-1])
    sheet = _sheet(b, "Elevations")
    wide = W + D > 2.1 * H
    top = H + 1.0
    k = min(300 / (W + D), 200 / (top + 1)) if W + D < 3.2 * (top + 1) else min(330 / max(W, D), 92 / (top + 1))
    scale = next(n for n in SCALES if 1000 / n <= k)
    k = 1000 / scale
    if W + D < 3.2 * (top + 1):
        cut = 16 + 372 * (W * k + 45) / ((W + D) * k + 90)
        boxes = (14, 32, cut, 285), (cut, 32, 406, 285)
    else:
        boxes = (14, 160, 406, 285), (14, 32, 406, 157)
    for (title, axis, at, L), box in zip((("Front elevation", 0, 0.0, W), ("Side elevation", 1, 0.0, D)), boxes):
        side = 24 / k
        v = sheet.view(title, (-side, -3 / k, L + side * .8, top + 12 / k), box, "m", scale)
        h = OUT / 2
        v.poly([(-h, 0), (-h, top), (L + h, top), (L + h, 0)], closed=False, layer="steel", part="Outside walls")
        v.line(-h, top - .15, L + h, top - .15, layer="thin")
        for z in b.zs[1:]:
            v.line(-h, z, L + h, z, layer="thin", part="Floors")
            v.line(-h, z - s.slab / 1000, L + h, z - s.slab / 1000, layer="thin", part="Floors")
        for f in b.floors:
            z0 = float(b.zs[f.k])
            clear = float(b.hs[f.k]) - max(s.h.values()) / 1000
            sill, head = .9, min(2.4, clear)
            for w in f.windows:
                if w[0] == axis and abs(w[1] - at) < .05:
                    a, e = w[2], w[3]
                    v.rect(a, z0 + sill, e - a, head - sill, layer="outline", part="Windows")
                    v.rect(a + .05, z0 + sill + .05, e - a - .1, head - sill - .1, layer="thin", part="Windows")
                    n = max(1, round((e - a) / .8))
                    for q in range(1, n):
                        v.line(a + (e - a) * q / n, z0 + sill + .05, a + (e - a) * q / n, z0 + head - .05, layer="thin", part="Windows")
                    v.rect(a - .08, z0 + sill - .08, e - a + .16, .08, layer="thin", part="Windows")
            for d in f.doors:
                if d[0] == axis and abs(d[1] - at) < .05:
                    a, e, tall = d[2], d[3], min(2.1, clear)
                    v.rect(a, z0, e - a, tall, layer="outline", part="Doors")
                    for q in ((a, (a + e) / 2), ((a + e) / 2, e)) if d[5] else ((a, e),):
                        v.rect(q[0] + .08, z0 + .1, q[1] - q[0] - .16, tall - .2, layer="thin", part="Doors")
        _ground(v, -side * .7, L + side * .6)
        for q, z in enumerate(b.zs):
            _level(v, -h, float(z), name="" if q == 0 else "Roof" if q == s.n else f"Floor {q}")
        _level(v, -h, top, name="")
        for e, line in enumerate(b.xs if axis == 0 else b.ys):
            a = v.at(float(line), top)
            sheet.line(a[0], a[1] + 1.5, a[0], a[1] + 4, layer="center")
            sheet.circle(a[0], a[1] + 7.4, 3.4, layer="outline")
            sheet.text(a[0], a[1] + 6.1, str(e + 1) if axis == 0 else LETTERS[e % 24], 2.1, "middle", bold=True)
    sheet.note("Levels are in metres above the ground floor.")
    sheet.done("elevations")


def _sections(b, s, cuts):
    f, H = s.found, float(b.zs[-1])
    deep = f["deep"] if f else .8
    for name, (axis, c) in cuts.items():
        at, other = (b.xs, b.ys) if axis == 0 else (b.ys, b.xs)
        L = float(at[-1])
        out = (f["out"] if f["kind"] == "raft" else max(p["B"] for p in f["pads"].values()) / 2) if f else .5
        beyond = int(np.searchsorted(other, c))
        where = (lambda e: (e, beyond)) if axis == 0 else (lambda e: (beyond, e))
        sheet = _sheet(b, f"Section {name}-{name}")
        k = min((390 - 62) / (L + 2 * out), (248 - 42) / (H + 1 + deep))
        scale = next(n for n in SCALES if 1000 / n <= k)
        k = 1000 / scale
        v = sheet.view(f"Section {name}-{name}", (-out - 28 / k, -deep - 4 / k, L + out + 26 / k, H + 1 + 24 / k), (14, 30, 406, 286), "m", scale)
        slab, h = s.slab / 1000, OUT / 2
        half = lambda e: s.size_of(*where(e)) / 2000
        # The ground and the foundation.
        if f and f["kind"] == "raft":
            v.rect(-out, -deep, L + 2 * out, f["t"] / 1000, layer="steel", part="Raft")
            v.concrete(-out, -deep, L + 2 * out, f["t"] / 1000, part="Raft")
            v.rect(-out - .1, -deep - .05, L + 2 * out + .2, .05, layer="thin", part="Blinding")
            v.dim((L + out, -deep), (L + out, -deep + f["t"] / 1000), -5, f"{f['t']:.0f}", input=KEYS.get("Foundation thickness"))
            v.text(L * .5, -deep, f"{f['t']:.0f} mm raft on 50 mm blinding", dy=f["t"] / 2000 * k - 1, size=1.8, anchor="middle", part="Raft")
        base = {}
        for e in range(len(at)):
            if s.col[(*where(e), 0)]:
                t = (f["pads"][where(e)]["t"] if f["kind"] == "pads" else f["t"]) / 1000 if f else 0
                base[e] = -deep + t
                if f and f["kind"] == "pads":
                    p = f["pads"][where(e)]
                    v.rect(at[e] - p["B"] / 2, -deep, p["B"], t, layer="steel", part="Footings")
                    v.concrete(at[e] - p["B"] / 2, -deep, p["B"], t, part="Footings")
                    v.text(at[e], -deep, f"{mm(p['B'])} × {mm(p['B'])}", dy=-4.4, size=1.6, anchor="middle", part="Footings")
        v.line(-h, 0, L + h, 0, layer="outline", part="Ground floor")
        v.line(-h, -.15, L + h, -.15, layer="thin", part="Ground floor")
        _ground(v, -out - 9 / k, -h)
        _ground(v, L + h, L + out + 9 / k)
        if b.water is not None and b.water < deep + 1.5:
            v.line(-out - 7 / k, -b.water, L + out + 7 / k, -b.water, layer="hidden", part="Groundwater")
            v.text(-out - 7 / k, -b.water, "Groundwater", dy=-4, size=1.6)
        # Columns and beams that are seen behind the cut.
        line = {}
        for r in s.runs:
            if r["axis"] == axis and r["c"] == beyond:
                for e in range(r["from"], r["to"]):
                    line[e, r["k"]] = (s.h[r["group"]] / 1000, r)
        for e in range(len(at)):
            for q in range(s.n):
                if s.col[(*where(e), q)]:
                    low = base.get(e, 0) if q == 0 else float(b.zs[q])
                    high = float(b.zs[q + 1]) - slab
                    sides = [line.get((g, q + 1), (slab,))[0] for g in (e - 1, e)]
                    for x, t in ((at[e] - half(e), sides[0] if e else slab), (at[e] + half(e), sides[1] if e < len(at) - 1 else slab)):
                        v.line(x, low, x, high - max(t - slab, 0), layer="outline", part="Columns")
        for (e, q), (t, r) in line.items():
            a = at[e] + (half(e) if s.col[(*where(e), q - 1)] else 0)
            w = at[e + 1] - (half(e + 1) if s.col[(*where(e + 1), q - 1)] else 0)
            v.line(a, b.zs[q] - t, w, b.zs[q] - t, layer="outline", part=s.NAMES[r["group"]])
        # What is cut: slabs, the beams across, and the outside walls.
        well = None
        if b.well:
            u, w = (b.well[0], b.well[1]) if axis == 0 else (b.well[2], b.well[3])
            p, q = (b.well[2], b.well[3]) if axis == 0 else (b.well[0], b.well[1])
            if other[p] < c < other[q]:
                well = float(at[u]), float(at[w])
        edge = s.slab / 1000
        for q in range(1, s.n + 1):
            z = float(b.zs[q])
            rects = [(-h, L + h)] if not well or q == s.n else [(-h, well[0]), (well[1], L + h)]
            for a, e in rects:
                if e - a > .3:
                    v.rect(a, z - edge, e - a, edge, layer="steel", fill="ink", part="Slabs")
            for r in s.runs:
                if r["axis"] != axis and r["k"] == q and other[r["from"]] < c < other[r["to"]]:
                    w, t = s.w[r["group"]] / 1000, s.h[r["group"]] / 1000
                    x = float(at[r["c"]])
                    v.rect(x - w / 2, z - t, w, t, layer="steel", fill="ink", part=s.NAMES[r["group"]])
        for side, x in ((0, 0.0), (1, L)):
            for fl in b.floors:
                z0 = float(b.zs[fl.k])
                cross = max((s.h[r["group"]] for r in s.runs if r["axis"] != axis and r["k"] == fl.k + 1 and r["c"] in (0, len(at) - 1)), default=s.slab) / 1000
                soffit = float(b.hs[fl.k]) - cross
                hole = next(((.9, min(2.4, soffit)) for w in fl.windows if w[0] != axis and abs(w[1] - x) < .05 and w[2] < c < w[3]), None) or next(((0, min(2.1, soffit)) for d in fl.doors if d[0] != axis and abs(d[1] - x) < .05 and d[2] < c < d[3]), None)
                for a, e in ((0, hole[0]), (hole[1], soffit)) if hole else ((0, soffit),):
                    if e - a > .05:
                        v.rect(x - h, z0 + a, 2 * h, e - a, layer="outline", part="Outside walls")
                        v.hatch([(x - h, z0 + a), (x + h, z0 + a), (x + h, z0 + e), (x - h, z0 + e)], gap=1.1, part="Outside walls")
                if hole and hole[0]:
                    v.line(x, z0 + hole[0], x, z0 + hole[1], layer="thin", part="Windows")
            v.rect(x - h, H, 2 * h, 1.0, layer="outline", part="Parapet")
            v.hatch([(x - h, H), (x + h, H), (x + h, H + 1), (x - h, H + 1)], gap=1.1, part="Parapet")
        for fl in b.floors:  # Inside walls that are cut.
            z0, soffit = float(b.zs[fl.k]), float(b.hs[fl.k])
            for w in fl.inside:
                if w[0] != axis and w[2] < c < w[3]:
                    over = next((s.h[r["group"]] for r in s.runs if r["axis"] != axis and r["k"] == fl.k + 1 and abs(at[r["c"]] - w[1]) < .05 and other[r["from"]] < c < other[r["to"]]), s.slab) / 1000
                    low = 2.1 if any(d[0] == w[0] and abs(d[1] - w[1]) < .05 and d[2] < c < d[3] for d in fl.doors) else 0
                    if soffit - over - low > .05:
                        v.rect(w[1] - IN / 2, z0 + low, IN, soffit - over - low, layer="outline", part="Inside walls")
                        v.hatch([(w[1] - IN / 2, z0 + low), (w[1] + IN / 2, z0 + low), (w[1] + IN / 2, z0 + soffit - over), (w[1] - IN / 2, z0 + soffit - over)], gap=1.1, part="Inside walls")
        if well and s.stair and abs((well[1] - well[0]) - s.stair["span"]) < .05:
            _stairs_section(v, b, s, well)
        for fl in b.floors:
            z0 = float(b.zs[fl.k])
            for box in [(*r["box"], r["name"]) for r in fl.rooms] + [*fl.halls]:
                lo, hi, p, q = (box[0], box[2], box[1], box[3]) if axis == 0 else (box[1], box[3], box[0], box[2])
                if p < c < q:
                    v.text((lo + hi) / 2, z0, box[4], dy=3, size=1.9, anchor="middle", bold=True)
            if fl.lane:
                ax, p, q = fl.lane
                low, high = fl._free()
                if ax == axis:
                    if low < c < high:
                        v.text((p + q) / 2, z0, "Corridor", dy=3, size=1.7, anchor="middle", bold=True)
                elif p < c < q:
                    v.text((low + high) / 2, z0, "Corridor", dy=3, size=1.9, anchor="middle", bold=True)
        # Levels and sizes.
        for q, z in enumerate(b.zs):
            _level(v, -out if q == 0 else -h, float(z), name="" if q == 0 else "Roof" if q == s.n else f"Floor {q}")
            if q:
                v.dim((L + h, b.zs[q - 1]), (L + h, z), -8, mm(b.hs[q - 1]), input=_input(b, "Storey height", q - 1))
        v.dim((L + h, 0), (L + h, H), -15, mm(H))
        for e in range(len(at) - 1):
            v.dim((at[e], H + 1), (at[e + 1], H + 1), 5, mm(at[e + 1] - at[e]), input=_input(b, "Column spacing along the length" if axis == 0 else "Column spacing across", e))
        for e, x in enumerate(at):
            a = v.at(float(x), H + 1)
            sheet.line(a[0], a[1] + 1, a[0], a[1] + 12, layer="center")
            sheet.circle(a[0], a[1] + 15.5, 3.5, layer="outline")
            sheet.text(a[0], a[1] + 14.2, str(e + 1) if axis == 0 else LETTERS[e % 24], 2.1, "middle", bold=True)
        for z in b.zones:
            lo, hi, p, q = (z[1], z[2], z[3], z[4]) if axis == 0 else (z[3], z[4], z[1], z[2])
            if other[p] < c < other[q]:
                room = s.clear_open()
                x = at[lo] + .22 * (at[hi] - at[lo])
                v.dim((x, b.zs[z[0]]), (x, b.zs[z[0]] + room), 1, f"{mm(room)} clear")
        sheet.note("1. All dimensions are in millimetres and all levels in metres.")
        sheet.note("2. Black: concrete that is cut. Slanted lines: walls that are cut. Thin lines: what is seen behind the cut.")
        sheet.done(f"section_{name}")


def _stairs_section(v, b, s, well):
    t = s.stair
    n, g, land, thick = t["steps"] // 2, t["going"] / 1000, t["landing"], t["t"] / 1000
    low = well[0] > .01
    P = lambda x, z: (well[0] + x if low else well[1] - x, z)
    for k in range(s.n - 1):
        z0, q = float(b.zs[k]), float(b.hs[k]) / (2 * n)
        end, up = land + (n - 1) * g, z0 + n * q
        drop = thick * math.hypot(g, q) / g
        steps = [(land, z0)]
        for e in range(n):
            steps += [(land + e * g, z0 + (e + 1) * q), (land + min(e + 1, n - 1) * g, z0 + (e + 1) * q)]
        under = [(end, up - drop), (land, z0 - drop + q if k else z0)]
        v.poly([P(*p) for p in steps + [(t["span"], up), (t["span"], up - thick), (end, up - thick), *under[1:]]], layer="steel", fill="ink", part="Stairs")
        back = [(end, up)]
        for e in range(n):
            back += [(end - e * g, up + (e + 1) * q), (end - min(e + 1, n - 1) * g, up + (e + 1) * q)]
        v.poly([P(*p) for p in back + [(0, up + n * q)]], layer="outline", closed=False, part="Stairs")
        v.line(*P(end, up - drop + q), *P(land, up + n * q - drop), layer="outline", part="Stairs")


def _framing(b, s, cuts):
    X, Y = b.xs, b.ys
    shown, seen = [], set()
    for k in range(1, s.n + 1):  # One sheet for every different level.
        key = tuple((r["axis"], r["c"], r["from"], r["to"], r["group"]) for r in s.runs if r["k"] == k), s.col[:, :, k - 1].tobytes()
        if key not in seen:
            seen.add(key)
            shown.append((k, [q for q in range(1, s.n + 1) if (tuple((r["axis"], r["c"], r["from"], r["to"], r["group"]) for r in s.runs if r["k"] == q), s.col[:, :, q - 1].tobytes()) == key]))
    name = lambda q: "roof" if q == s.n else f"floor {q}"
    for k, levels in shown[:3]:
        title = f"Framing plan, {name(levels[0])}" + (f" to {name(levels[-1])}" if len(levels) > 1 else "")
        sheet = _sheet(b, title)
        v = _plan(b, s, sheet, title)
        out = max(s.w[g] for g in s.groups) / 2000
        v.rect(-.15, -.15, X[-1] + .3, Y[-1] + .3, layer="steel", part="Slab")
        for r in (r for r in s.runs if r["k"] == k):
            g, w = r["group"], s.w[r["group"]] / 1000
            at, line = (X, Y[r["c"]]) if r["axis"] == 0 else (Y, X[r["c"]])
            half = lambda e: s.size_of(*((e, r["c"]) if r["axis"] == 0 else (r["c"], e))) / 2000
            for e in range(r["from"], r["to"]):
                held = [s.col[(q, r["c"], k - 1) if r["axis"] == 0 else (r["c"], q, k - 1)] for q in (e, e + 1)]
                a, c = at[e] + (half(e) if held[0] else 0), at[e + 1] - (half(e + 1) if held[1] else 0)
                for side in (-w / 2, w / 2):
                    v.line(*((a, line + side, c, line + side) if r["axis"] == 0 else (line + side, a, line + side, c)), layer="hidden", part=s.NAMES[g])
            e = max(range(r["from"], r["to"]), key=lambda e: round(at[e + 1] - at[e], 3))
            m, room = float(at[e] + at[e + 1]) / 2, (at[e + 1] - at[e]) * v.scale
            words = f"{s.TAGS[g]} {s.w[g]:.0f}×{s.h[g]:.0f}"
            if room < 24:
                words = s.TAGS[g]
            size = KEYS.get("Depth of the beams over the open space" if g.startswith("main") else "Beam depth" if g in "xy" else "")
            if r["axis"] == 0:
                last = r["c"] == len(Y) - 1
                v.text(m, line - w / 2 if last else line + w / 2, words, size=1.6, dy=-3.2 if last else 1, anchor="middle", input=size, part=s.NAMES[g])
            else:
                first = r["c"] == 0
                v.text(line + w / 2 if first else line - w / 2, m, words, size=1.6, dx=3.2 if first else -1, anchor="middle", turn=90, input=size, part=s.NAMES[g])
        _columns(v, b, s, k - 1, names=True)
        for i, j, lx, ly in s.panels():
            x, y = float(X[i] + lx / 2), float(Y[j] + ly / 2)
            if b.well and b.well[0] <= i < b.well[1] and b.well[2] <= j < b.well[3] and k < s.n:
                x0, x1, y0, y1 = X[b.well[0]], X[b.well[1]], Y[b.well[2]], Y[b.well[3]]
                if (i, j) == (b.well[0], b.well[2]):
                    v.line(x0 + .2, y0 + .2, x1 - .2, y1 - .2, layer="thin", part="Stairs")
                    v.line(x0 + .2, y1 - .2, x1 - .2, y0 + .2, layer="thin", part="Stairs")
                    v.text((x0 + x1) / 2, (y0 + y1) / 2, "STAIRS", size=1.7, anchor="middle", dy=-1)
                continue
            # The slab: its thickness in a circle and arrows for the ways in which it spans.
            a = v.at(x, y)
            sheet.circle(*a, 4, layer="thin", part="Slab")
            sheet.text(a[0], a[1] - 1, f"{s.slab:.0f}", 1.5, "middle", input=KEYS.get("Slab thickness"), part="Slab")
            two = max(lx, ly) <= 2 * min(lx, ly)
            for way, span in ((0, lx), (1, ly)):
                if two or span == min(lx, ly):
                    reach = min(span * v.scale * .2, 9)
                    for sign in (-1, 1):
                        sheet.arrow(a[0] + sign * 4 * (way == 0), a[1] + sign * 4 * (way == 1), a[0] + sign * (4 + reach) * (way == 0), a[1] + sign * (4 + reach) * (way == 1), layer="thin", head=1.5)
        _grid(v, b, s, .3)
        for n, (axis, at) in cuts.items():
            _cut(v, b, axis, at, n)
        sheet.note("1. All dimensions are in millimetres. Beam sizes are width × whole depth.")
        sheet.note(f"2. Concrete C{b.fck}, steel B{b.fyk}. The number in the circle is the thickness of the slab, and the arrows are the ways it spans.")
        sheet.note("3. Dashed lines are the beams below the slab.")
        sheet.done(f"framing_{k}")


def _foundation(b, s):
    X, Y, f = b.xs, b.ys, s.found
    sheet = _sheet(b, "Foundation plan and details")
    raft = f["kind"] == "raft"
    out = f["out"] if raft else max(p["B"] for p in f["pads"].values()) / 2
    k = min(350 / (X[-1] + 2 * out), (286 - 108 - 46) / (Y[-1] + 2 * out))
    scale = next(n for n in SCALES if 1000 / n <= k)
    k = 1000 / scale
    v = sheet.view("Raft foundation plan" if raft else "Footing plan", (-out - 30 / k, -out - 3 / k, X[-1] + out + 10 / k, Y[-1] + out + 30 / k), (14, 104, 406, 286), "m", scale)
    _grid(v, b, s, out)
    if raft:
        v.rect(-out, -out, X[-1] + 2 * out, Y[-1] + 2 * out, layer="steel", part="Raft")
        v.dim((X[-1], -out), (X[-1] + out, -out), 3, mm(out))
        q = f["steel_of"]
        more = [(way, side) for (way, side), w in q.items() if w["extra"]]
        notes = []
        for (way, side), tag in zip(more, "abcd"):
            notes.append(f"{tag}: add H{q[way, side]['extra']}-{q[way, side]['basic'][1]} {'B' if side == 'bottom' else 'T'} {'along' if way == 'x' else 'across'}")
            spots, count = label(q[way, side]["where"])
            for n in range(1, min(count, 40) + 1):
                e, g = np.nonzero(spots == n)
                box = [float(c) for c in (f["X"][e.min()], f["Y"][g.min()], f["X"][e.max() + 1], f["Y"][g.max() + 1])]
                if side == "bottom":  # As far on both sides of the columns.
                    for at, a, c in ((X, 0, 2), (Y, 1, 3)):
                        mine = [float(x) for x in at if box[a] - .3 < x < box[c] + .3]
                        if mine:
                            reach = max(mine[0] - box[a], box[c] - mine[-1])
                            box[a], box[c] = max(mine[0] - reach, -out), min(mine[-1] + reach, float(at[-1]) + out)
                v.rect(box[0], box[1], box[2] - box[0], box[3] - box[1], layer="hidden", part=f"More bars, {tag}")
                v.text(*((box[0], box[3]) if side == "bottom" else (box[2], box[1])), tag, size=1.9, dx=1 if side == "bottom" else -3, dy=-3.6 if side == "bottom" else 1, bold=True)
        sheet.note("B: bottom, T: top. H16-200: high-yield bars of 16 mm every 200 mm.")
        for p in range(0, len(notes), 2):
            sheet.note(". ".join(notes[p:p + 2]))
    else:
        seen = {}
        for (i, j), p in f["pads"].items():
            v.rect(X[i] - p["B"] / 2, Y[j] - p["B"] / 2, p["B"], p["B"], layer="steel", part="Footings")
            seen.setdefault((round(p["B"], 1), p["t"], p["bars"]), len(seen) + 1)
            v.text(X[i] + p["B"] / 2, Y[j] + p["B"] / 2, f"F{seen[round(p['B'], 1), p['t'], p['bars']]}", dx=.8, dy=-3, size=1.9, bold=True)
        rows = [["Footing", "Size", "Thick", "Steel, both ways"]] + [[f"F{n}", f"{mm(B)} × {mm(B)}", f"{t:.0f}", f"{rod(bars)} B"] for (B, t, bars), n in list(seen.items())[:7]]
        _schedule(sheet, 250, 98, (22, 46, 22, 50), rows)
    _columns(v, b, s, 0, names=True)
    # A detail of the edge of the raft, or of one footing, with the bars of the column that stand in it.
    kind = max(s.pillars)
    p = s.pillars[kind]
    c, t = p["c"], f["t"]
    if raft:
        L = out * 1000 + max(2.2 * t, 1500)
        top, low = q["x", "top"]["basic"], q["x", "bottom"]["basic"]
        at, name = out * 1000, "Edge of the raft"
    else:
        key = max(f["pads"], key=lambda k: f["pads"][k]["B"])
        t, L = f["pads"][key]["t"], f["pads"][key]["B"] * 1000
        top, low, at, name = None, f["pads"][key]["bars"], L / 2, f"Footing F{seen[round(f['pads'][key]['B'], 1), t, f['pads'][key]['bars']]}"
    high = t + 900
    w = sheet.view(name, (-.25 * L, -60, 1.5 * L, high + 60), (14, 30 if not raft else 32, 246, 102), "mm")
    w.poly([(0, 0), (L, 0), (L, t), (at + c / 2, t), (at + c / 2, high)], closed=False, layer="steel", part="Foundation")
    w.poly([(at - c / 2, high), (at - c / 2, t), (0, t), (0, 0)], closed=False, layer="steel", part="Foundation")
    if raft:
        _break(w, L, 0, t)
    _break(w, at - c / 2, high, high, c)
    e = 50
    for y, bars, hook in ((e, low, 1), (t - e, top, -1)):
        if bars:
            right = L - e if not raft else L
            up = y + hook * max(200, .4 * t) if top else y + 180
            w.poly([(e, up), (e, y), (right, y), *([(right, up)] if not raft else [])], closed=False, layer="steel", part="Steel of the foundation")
            for x in np.arange(e + 60, L - 20, bars[1]):
                w.circle(x, y + hook * (bars[0] + 2), max(bars[0] / 2, 5), fill="ink", layer="steel", part="Steel of the foundation")
            w.text(L, y, f"{rod(bars)} {'B' if hook > 0 else 'T'} both ways", dx=4, dy=-1, size=1.8, part="Steel of the foundation")
    edge = b.cover + p["ties"][0] + p["bar"] / 2
    for x, way in ((at - c / 2 + edge, -1), (at + c / 2 - edge, 1)):
        w.poly([(x + way * 250, e + 2.5 * low[0]), (x, e + 2.5 * low[0]), (x, high)], closed=False, layer="steel", part="Starter bars")
    for y in np.arange(t + 75, high - 40, 150):
        w.line(at - c / 2 + b.cover, y, at + c / 2 - b.cover, y, layer="thin", part="Ties")
    w.text(at + c / 2, high, f"{p['count']}H{p['bar']} starter bars", dx=2.5, dy=-6, size=1.8, part="Starter bars")
    w.dim((0, 0), (0, t), 5, f"{t:.0f}", input=KEYS.get("Foundation thickness"))
    w.rect(-60, -50, L + (120 if not raft else 60), 50, layer="thin", part="Blinding")
    sheet.done("foundation")


def _break(v, x, low, high, wide=None):
    """A line with a small kink, where a part goes on beyond the drawing."""
    if wide is None:
        m = (low + high) / 2
        d = 2 / v.scale
        v.poly([(x, low - 1.5 * d), (x, m - d), (x - d, m - d / 3), (x + d, m + d / 3), (x, m + d), (x, high + 1.5 * d)], closed=False, layer="thin")
    else:
        m, d = x + wide / 2, 2 / v.scale
        v.poly([(x - 1.5 * d, low), (m - d, low), (m - d / 3, low + d), (m + d / 3, low - d), (m + d, low), (x + wide + 1.5 * d, low)], closed=False, layer="thin")


def _schedule(sheet, x, top, widths, rows, high=6.2):
    """A table on the drawing."""
    wide = sum(widths)
    for r, row in enumerate(rows):
        y = top - high * (r + 1)
        sheet.rect(x, y, wide, high, layer="outline" if r == 0 else "thin")
        a = x
        for w, cell in zip(widths, row):
            sheet.text(a + 1.5, y + 1.9, cell, min(1.7, (w - 2) / (.56 * 1.55 * max(1, len(str(cell))))), bold=r == 0)
            a += w
    a = x
    for w in widths[:-1]:
        a += w
        sheet.line(a, top, a, top - high * len(rows), layer="thin")
    sheet.rect(x, top - high * len(rows), wide, high * len(rows), layer="outline")


def _slab_steel(b, s):
    X, Y, q = b.xs, b.ys, s.slabs
    sheet = _sheet(b, "Slab reinforcement")
    v = _plan(b, s, sheet, "Slab reinforcement, all floors")
    v.rect(-.15, -.15, X[-1] + .3, Y[-1] + .3, layer="steel", part="Slab")
    for r in (r for r in s.runs if r["k"] == 1):
        w = s.w[r["group"]] / 2000
        at, line = (X, Y[r["c"]]) if r["axis"] == 0 else (Y, X[r["c"]])
        for side in (-w, w):
            v.line(*((at[r["from"]], line + side, at[r["to"]], line + side) if r["axis"] == 0 else (line + side, at[r["from"]], line + side, at[r["to"]])), layer="hidden", part=s.NAMES[r["group"]])
    _columns(v, b, s, 0)
    taken = lambda i, j: b.well and b.well[0] <= i < b.well[1] and b.well[2] <= j < b.well[3]
    tick = 1.6 / v.scale
    def bar(x0, y0, x1, y1, words, top):
        """One bar that stands for all the bars of its kind. Its ends turn up at the bottom and down at the top."""
        flat = abs(y1 - y0) < 1e-9
        d = tick * (1 if not top else -1)
        v.poly([(x0, y0 + d), (x0, y0), (x1, y1), (x1, y1 + d)] if flat else [(x0 - d, y0), (x0, y0), (x1, y1), (x1 - d, y1)], closed=False, layer="steel", part="Top steel" if top else "Bottom steel")
        m = ((x0 + x1) / 2 + (.12 * (x1 - x0) if not top else 0), (y0 + y1) / 2 + (.16 * (y1 - y0) if not top else 0))
        long = (abs(x1 - x0) + abs(y1 - y0)) * v.scale
        size = max(1.25, min(1.7, .86 * long / (.53 * 1.55 * len(words)))) if top else 1.7
        v.text(*m, words, size=size, anchor="middle", turn=0 if flat else 90, dy=1 if flat else 0, dx=0 if flat else -1, part="Top steel" if top else "Bottom steel")
    for i, j, lx, ly in s.panels():
        x0, y0 = float(X[i]), float(Y[j])
        short = 0 if lx <= ly else 1
        if i % 2 == 0 and not taken(i, j):
            for way in (0, 1):
                m, n = (q["low"], "B1") if way == short else (q["other"], "B2")
                if way == 0:
                    bar(x0 + .1, y0 + .36 * ly, x0 + lx - .1, y0 + .36 * ly, f"{rod(m)} {n}", False)
                else:
                    bar(x0 + .36 * lx, y0 + .1, x0 + .36 * lx, y0 + ly - .1, f"{rod(m)} {n}", False)
        reach = .25 * min(lx, ly)
        if i % 2 == 0 and i + 1 < len(X) - 1 and not taken(i + 1, j) and not taken(i, j):
            r2 = .25 * min(float(X[i + 2] - X[i + 1]), ly)
            a = y0 + .72 * ly
            bar(x0 + lx - max(reach, .6), a, x0 + lx + max(r2, .6), a, f"{rod(q['top'])} T1", True)
        if (i % 2 == 1 or len(X) == 2) and j + 1 < len(Y) - 1 and not taken(i, j + 1) and not taken(i, j):
            r2 = .25 * min(float(Y[j + 2] - Y[j + 1]), lx)
            a = x0 + .5 * lx
            bar(a, y0 + ly - max(reach, .6), a, y0 + ly + max(r2, .6), f"{rod(q['top'])} T1", True)
    _grid(v, b, s, .3)
    sheet.note("1. Bars are drawn once and are the same in all panels. H10-200: high-yield bars of 10 mm every 200 mm.")
    sheet.note(f"2. B1, B2: bottom, first and second layer. T1: top, over every beam, to a quarter of the span on both sides. Slab {s.slab:.0f} mm, cover {s.slab - q['d'] - 6:.0f} mm.")
    sheet.note("3. Put H8-200 across the top bars, and top bars of half this amount along the outside edges.")
    sheet.done("slab_reinforcement")


def _beam_sheets(b, s):
    rows = list(s.groups)
    for page in range(0, len(rows), 2):
        part = rows[page:page + 2]
        sheet = _sheet(b, "Beam details, " + " and ".join(s.TAGS[g] for g in part))
        for n, g in enumerate(part):
            _beam(b, s, sheet, g, 284 - 126 * n)
        sheet.note(f"1. 3H20-01: three high-yield bars of 20 mm with mark 01. 20H8-04-200: twenty links of 8 mm with mark 04, every 200 mm.")
        sheet.note(f"2. Concrete C{b.fck}, steel B{b.fyk}, cover to the links {b.cover:.0f} mm. Laps at least {math.ceil(s.b.m.fyd / (4 * 2.25 * s.b.m.fctm * .7 / 1.5) * 1.5 / 5) * 5:.0f} bar diameters.")
        sheet.done(f"beams_{page // 2 + 1}")


def _beam(b, s, sheet, g, top):
    """One span seen from the side with every kind of bar, and two cross sections."""
    r = s.beams[g]
    run = max((q for q in s.runs if q["group"] == g), key=lambda q: (round(q["L"], 2), q["from"] > 0, -q["k"], q["c"] > 0))
    at = b.xs if run["axis"] == 0 else b.ys
    place = lambda e: (e, run["c"]) if run["axis"] == 0 else (run["c"], e)
    half = [s.size_of(*place(e)) / 2 for e in (run["from"], run["to"])]
    L, w, h = run["L"] * 1000, r["w"], r["h"]
    left, right = run["from"] > 0, run["to"] < len(at) - 1
    stub, post = .16 * L, max(350, .5 * h)
    low, high = -half[0] - (stub if left else 0), L + half[1] + (stub if right else 0)
    scale = next(n for n in SCALES if n >= (high - low) / 262)
    post = min(post, 9 * scale)
    v = sheet.view(f"{s.TAGS[g]}, {s.NAMES[g][0].lower() + s.NAMES[g][1:]}", (low, -h - 16 * scale, high, 24 * scale), (14, top - 112, 286, top), "mm", scale)
    k, c, ring = v.scale, b.cover, r["links"][0]
    name = s.NAMES[g]
    # Concrete.
    v.line(low, 0, high, 0, layer="steel", part=name)
    inner = (half[0], L - half[1])
    v.line(inner[0], -h, inner[1], -h, layer="steel", part=name)
    for e, x, more, sign in ((0, 0, left, -1), (1, L, right, 1)):
        for side in (-1, 1):
            v.line(x + side * half[e], -h if side == -sign or more else 0, x + side * half[e], -h - post, layer="steel", part="Columns")
        _break(v, x - half[e], -h - post, -h - post, 2 * half[e])
        if more:
            v.line(x + sign * half[e], -h, x + sign * (half[e] + stub), -h, layer="steel", part=name)
            _break(v, x + sign * (half[e] + stub), -h, 0)
        else:
            v.line(x + sign * half[e], 0, x + sign * half[e], -h, layer="steel", part="Columns")
        mid = v.at(x, 0)
        sheet.line(mid[0], mid[1] + 1, mid[0], v.at(0, -h - post)[1] - 2, layer="center")
    # Bars.
    (nb, db, rb), (nt, dt, rt) = r["bottom"]["bars"], r["top"]["bars"]
    yb, yt = -h + c + ring + db / 2, -c - ring - dt / 2
    reach = .3 * (L - half[0] - half[1])
    for q in range(rb):
        y = yb + q * (db + max(db, 25))
        v.poly([*([(-half[0] + c + 30, y + 250)] if not left and q == 0 else []), (-half[0] + c + 30 if not left else -half[0] * .2, y), (L + half[1] - c - 30 if not right else L + half[1] * .2, y), *([(L + half[1] - c - 30, y + 250)] if not right and q == 0 else [])], closed=False, layer="steel", part="Bottom bars")
    for q in range(rt):
        y = yt - q * (dt + max(dt, 25))
        for x, more, sign, e in ((0, left, 1, 0), (L, right, -1, 1)):
            stop = x + sign * (half[e] + reach * (1 if q == 0 else .8))
            begin = x - sign * (half[e] + min(stub, reach)) if more else x - sign * (half[e] - c - 30)
            v.poly([*([(begin, y - min(h * .6, 12 * dt + 100))] if not more else []), (begin, y), (stop, y)], closed=False, layer="steel", part="Top bars")
    through = _through(b, s, g, reach / 1000)
    if through < nt:
        v.line(half[0] + reach * .6, yt - 2.2 / k, L - half[1] - reach * .6, yt - 2.2 / k, layer="steel", part="Top bars")
    else:
        for q in range(rt):
            v.line(half[0], yt - q * (dt + max(dt, 25)), L - half[1], yt - q * (dt + max(dt, 25)), layer="steel", part="Top bars")
    if run["to"] - run["from"] > 1:  # Beams that cross below or beside it.
        for e in range(run["from"] + 1, run["to"]):
            other = next((o for o in s.runs if o["k"] == run["k"] and o["axis"] != run["axis"] and o["c"] == e and o["from"] <= run["c"] <= o["to"] and s.h[o["group"]] > 0), None)
            if other:
                x, wo, ho = float(at[e] - at[run["from"]]) * 1000, s.w[other["group"]], s.h[other["group"]]
                v.poly([(x - wo / 2, -min(h, ho)), (x - wo / 2, -ho), (x + wo / 2, -ho), (x + wo / 2, -min(h, ho))] if ho > h else [(x - wo / 2, 0), (x - wo / 2, -ho), (x + wo / 2, -ho), (x + wo / 2, 0)], closed=False, layer="outline" if ho > h else "hidden", part=s.NAMES[other["group"]])
                v.text(x + wo / 2, -max(h, ho), s.TAGS[other["group"]], dx=.8, dy=-3.2, size=1.6, bold=True, part=s.NAMES[other["group"]])
    # Links.
    step = r["links"][2]
    count = int((inner[1] - inner[0] - 100) // step) + 1
    first = (inner[0] + inner[1]) / 2 - (count - 1) * step / 2
    for q in range(count):
        v.line(first + q * step, -c, first + q * step, -h + c, layer="thin", part="Links")
    # Names of the bars, with lines to them.
    def call(x, y, words, up, part, shift=0, far=6):
        a = v.at(x, y)
        end = v.at(0, 0)[1] + far if up else v.at(0, -h)[1] - far
        sheet.arrow(a[0] + shift, end, a[0], a[1], layer="thin", head=1.5)
        sheet.text(a[0] + shift, end + (1 if up else -3.4), words, 1.9, "middle", part=part, bold=True)
    if through < nt:
        call(half[0] + reach * .45, yt, f"{nt}H{dt}-02 T", True, "Top bars")
        call(L - half[1] - reach * .45, yt, f"{nt}H{dt}-02 T", True, "Top bars")
        call(L / 2, yt - 2.2 / k, f"{through}H{dt}-03 T", True, "Top bars")
    else:
        call(L / 2, yt, f"{nt}H{dt}-02 T, over the whole length", True, "Top bars")
    call(L * .5, yb, f"{nb}H{db}-01 B", False, "Bottom bars")
    call(first + step * round(count * .28), -h + c, f"{count}H{ring}-04-{step}", False, "Links")
    low_ = v.at(0, -h)[1]
    v.dim((half[0], -h), (L - half[1], -h), -13.5, f"{L - half[0] - half[1]:.0f} clear")
    v.dim((0, 0), (L, 0), 20, f"{L:.0f}")
    if through < nt:
        v.dim((half[0], 0), (half[0] + reach, 0), 13.5, f"{reach:.0f}")
        v.dim((L - half[1] - reach, 0), (L - half[1], 0), 13.5, f"{reach:.0f}")
    for x, tag in ((half[0] + reach * .8, "1"), (L * .62, "2")):  # Where the cross sections are.
        for y, up in ((0, 1), (-h, -1)):
            a = v.at(x, y)
            sheet.line(a[0], a[1] + up * 1, a[0], a[1] + up * 3.6, layer="steel")
            sheet.text(a[0] + 1, a[1] + up * 2.4 - .8, tag, 1.9, bold=True)
    # Cross sections.
    fit = min(44 / w, 66 / h)
    scale = next(n for n in SCALES if 1 / n <= fit)
    for q, tag in enumerate("12"):
        box = (288 + 59 * q, top - 112, 347 + 59 * q, top - 10)
        u = sheet.view(f"{tag}-{tag}", (-9 * scale, -4 * scale - 0, w + 2 * scale, h + 2 * scale), box, "mm", scale)
        u.rect(0, 0, w, h, layer="steel", part=name)
        u.rect(c, c, w - 2 * c, h - 2 * c, layer="outline", part="Links")
        if r["links"][1] > 2:
            u.rect(c + (w - 2 * c) * .3, c, (w - 2 * c) * .4, h - 2 * c, layer="outline", part="Links")
        for x in (c + 15, c + 32):
            u.line(x, h - c, x + 45, h - c - 50, layer="outline", part="Links")
        bars(u, r["bottom"]["bars"], w, h, c + ring, False)
        bars(u, r["top"]["bars"] if tag == "1" or through >= nt else (through, dt, 1), w, h, c + ring, True)
        u.dim((0, 0), (w, 0), -4, f"{w:.0f}", input=KEYS.get("Beam width") if g in "xy" else None)
        u.dim((0, 0), (0, h), 4, f"{h:.0f}", input=KEYS.get("Depth of the beams over the open space" if g.startswith("main") else "Beam depth" if g in "xy" else ""))
        u.text(w / 2, h, f"{nt}H{dt}-02" if tag == "1" or through >= nt else f"{through}H{dt}-03", dy=2, size=1.7, anchor="middle", part="Top bars")
        u.text(w / 2, c + ring + (db + 25) * rb, f"{nb}H{db}-01", dy=2, size=1.7, anchor="middle", part="Bottom bars")


def _through(b, s, g, reach):
    """How many top bars have to go on between the ends of the others, from the largest moment there in any span of this kind."""
    r, worst = s.beams[g], 0.0
    n, d, _ = r["top"]["bars"]
    for q in (q for q in s.runs if q["group"] == g):
        f = s.design[:, q["rods"]]
        M = np.concatenate([f[:, :, 4], -f[:, -1:, 10]], axis=1).min(axis=0)
        x = np.concatenate([[0], np.cumsum(s.parts["L"][q["rods"]])])
        half = .5 * max(s.c.values()) / 1000
        inside = (x > half + reach - r["h"] / 1000) & (x < q["L"] - half - reach + r["h"] / 1000)  # The bars must also be held beyond the place where they are needed.
        if inside.any():
            worst = max(worst, float(-M[inside].min()))
    need = s.b.m.bending(worst, r["w"], r["top"]["d"])["calculated"] if worst > 0 else 0
    go = max(2, math.ceil(need / (math.pi * d * d / 4)))
    return n if go > .7 * n else go


def bars(v, made, w, h, edge, top):
    """The bars of one side of a beam in a cross section."""
    n, d, rows = made
    gap = max(d, 25)
    most = n if rows == 1 else int((w - 2 * edge + gap) // (d + gap))
    left = n
    for k in range(rows):
        here = min(left, most)
        left -= here
        y = edge + d / 2 + k * (d + gap)
        for x in (np.linspace(edge + d / 2, w - edge - d / 2, here) if here > 1 else [w / 2]):
            v.circle(x, h - y if top else y, d / 2, layer="steel", fill="ink", part="Top bars" if top else "Bottom bars")


def _column_sheet(b, s):
    sheet = _sheet(b, "Column details")
    kinds = sorted(s.pillars)
    f = s.found
    H = float(b.hs[0]) * 1000
    beam = max(s.h[g] for g in s.groups)
    rows = [["Column", "Size", "Bars", "Ties", "Ties at the ends", "Number of pieces", "Largest load"]]
    for n, kind in enumerate(kinds):
        p = s.pillars[kind]
        c, d, (tie, step) = p["c"], p["bar"], p["ties"]
        tag = "C2" if kind and len(kinds) > 1 else "C1"
        part = "Columns beside the open space" if kind else "Columns"
        depth = max(s.h[g] for g in s.groups if kind or not g.startswith(("main", "cross")))
        x0 = 14 + 196 * n
        t = f["t"] if f else 500
        lap = math.ceil(50 * d / 50) * 50
        close = max(50, int(.6 * step // 25 * 25))
        zone = max(c, lap)
        low = -min(t, 700) - 100
        scale = next(q for q in SCALES if 1 / q <= min(190 / (H - low + 500), .09))
        v = sheet.view(f"{tag}, from the foundation to floor 1", (-c / 2 - 900, low, c / 2 + 1500, H + 400), (x0, 74, x0 + 100, 286), "mm", scale)
        k = v.scale
        for sign in (-1, 1):
            v.line(sign * c / 2, 0, sign * c / 2, H - depth, layer="steel", part=part)
            v.line(sign * c / 2, H, sign * c / 2, H + 350, layer="steel", part=part)
            v.poly([(sign * c / 2, H - depth), (sign * (c / 2 + 350), H - depth)], closed=False, layer="steel", part="Beams")
            v.line(sign * c / 2, H, sign * (c / 2 + 350), H, layer="steel", part="Beams")
            _break(v, sign * (c / 2 + 350), H - depth, H)
            v.line(sign * c / 2, 0, sign * (c / 2 + 400), 0, layer="steel", part="Foundation")
            edge = c / 2 - b.cover - tie - d / 2
            v.line(sign * edge, 60, sign * edge, H + 350, layer="steel", part="Bars")
            inner = edge - 1.6 / k
            v.poly([(sign * (inner + 250), low + 120), (sign * inner, low + 120), (sign * inner, lap)], closed=False, layer="steel", part="Starter bars")
        _break(v, -c / 2, H + 350, H + 350, c)
        z, rows_ = 50, []
        while z < H:
            rows_.append(z)
            z += close if z < zone or z > H - depth - c else step
        for z in rows_:
            v.line(-c / 2 + b.cover, z, c / 2 - b.cover, z, layer="thin", part="Ties")
        for z in (-120, -320):
            v.line(-c / 2 + b.cover, z, c / 2 - b.cover, z, layer="thin", part="Ties")
        v.text(c / 2, H * .55, f"{p['count']}H{d}-01", dx=6, size=1.9, bold=True, part="Bars")
        v.arrow(c / 2 + 5 / k, H * .55 + 1 / k, edge, H * .55 + 1 / k, layer="thin", head=1.5)
        v.text(c / 2, H * .45, f"H{tie}-02-{step}", dx=6, size=1.9, bold=True, part="Ties")
        v.text(c / 2, zone * .5, f"H{tie}-02-{close}", dx=6, size=1.9, bold=True, part="Ties")
        v.text(c / 2, zone * .5, f"{p['count']}H{d}-03", dx=6, dy=-5, size=1.9, bold=True, part="Starter bars")
        v.dim((-c / 2, 0), (-c / 2, lap), 5, f"Lap {lap}")
        v.dim((-c / 2, 0), (-c / 2, H), 13, f"{H:.0f}", input=_input(b, "Storey height", 0))
        size = next(q for q in SCALES if 1 / q <= 52 / c)
        u = sheet.view(f"Section {tag}", (-9 * size, -5 * size, c + 2 * size, c + 2 * size), (x0 + 104, 120, x0 + 194, 240), "mm", size)
        u.rect(0, 0, c, c, layer="steel", part=part)
        u.rect(b.cover, b.cover, c - 2 * b.cover, c - 2 * b.cover, layer="outline", part="Ties")
        for x in (b.cover + 15, b.cover + 32):
            u.line(x, c - b.cover, x + 45, c - b.cover - 50, layer="outline", part="Ties")
        side = p["count"] // 4 + 1
        place = np.linspace(b.cover + tie + d / 2, c - b.cover - tie - d / 2, side)
        for a in place:
            for q in place:
                if a in (place[0], place[-1]) or q in (place[0], place[-1]):
                    u.circle(a, q, d / 2, layer="steel", fill="ink", part="Bars")
        if side > 3:  # Cross ties hold the bars between the corners.
            m = side // 2 if side % 2 else side // 2
            for a in {place[m], place[side - 1 - m]}:
                u.line(a, b.cover, a, c - b.cover, layer="thin", part="Ties")
                u.line(b.cover, a, c - b.cover, a, layer="thin", part="Ties")
        u.dim((0, 0), (c, 0), -5, f"{c:.0f}", input=KEYS.get("Column size"))
        u.dim((0, 0), (0, c), 5, f"{c:.0f}", input=KEYS.get("Column size"))
        u.text(c / 2, c, f"{p['count']}H{d}", dy=2.5, size=2, anchor="middle", bold=True, part="Bars")
        rows.append([tag, f"{c:.0f} × {c:.0f}", f"{p['count']}H{d}", f"H{tie}-{step}", f"H{tie}-{close}", str(p["number"]), f"{p['most']:.0f} kN"])
    _schedule(sheet, 14, 68, (24, 36, 30, 30, 42, 42, 32), rows)
    sheet.note(f"1. Concrete C{b.fck}, steel B{b.fyk}, cover to the ties {b.cover:.0f} mm. 12H16-01: twelve high-yield bars of 16 mm with mark 01.")
    sheet.note("2. The bars and ties are the same on all storeys. Put the closer ties at laps and at both ends of every storey.")
    sheet.done("columns")


def _stair_sheet(b, s):
    t = s.stair
    n, g, q, land, thick = t["steps"] // 2, t["going"], t["rise"], t["landing"] * 1000, t["t"]
    L, up = t["span"] * 1000, n * q
    sheet = _sheet(b, "Stair details")
    v = sheet.view("Section through one flight", (-.09 * L, -thick - .12 * L, 1.08 * L, up + .14 * L), (14, 34, 262, 286), "mm")
    drop, end = thick * math.hypot(g, q) / g, land + (n - 1) * g
    turn = (thick - drop) * g / q
    top = [(0, 0), (land, 0)]
    for e in range(n):
        top += [(land + e * g, (e + 1) * q), (land + min(e + 1, n - 1) * g, (e + 1) * q)]
    v.poly(top + [(L, up), (L, up - thick), (end + turn + g, up - thick), (land + turn + g, -thick), (0, -thick)], layer="steel", part="Stairs")
    cover, bar, other = thick - t["d"] - 6, t["bars"][0], 10
    a = math.atan2(q, g)
    low = [(40, -thick + cover), (land + turn + g, -thick + cover), (end + turn + g, up - thick + cover), (L - 40, up - thick + cover)]
    v.poly(low, closed=False, layer="steel", part="Main bars")
    for (x0, y0), (x1, y1) in zip(low, low[1:]):
        for m in np.arange(100, math.hypot(x1 - x0, y1 - y0), 200):
            f = m / math.hypot(x1 - x0, y1 - y0)
            v.circle(x0 + (x1 - x0) * f, y0 + (y1 - y0) * f + bar / 2 + 7, 7, layer="steel", fill="ink", part="Bars across")
    v.line(40, -cover, land + turn + g + .6 * thick * g / q, -cover, layer="steel", part="Top bars")
    bend = end + (q + .5 * cover) * g / q  # From here the bar follows the flight, below the steps.
    v.poly([(L - 40, up - cover), (bend, up - cover), (bend - .2 * L, up - cover - .2 * L * q / g)], closed=False, layer="steel", part="Top bars")
    def call(x, y, dx, dy, words, part):
        c = v.at(x, y)
        sheet.arrow(c[0] + dx, c[1] + dy, c[0], c[1], layer="thin", head=1.5)
        sheet.text(c[0] + dx + (1 if dx >= 0 else -1), c[1] + dy - (3 if dy < 0 else -.8), words, 1.9, "start" if dx >= 0 else "end", bold=True, part=part)
    mid = (land + end) / 2
    call(mid + turn + g, up / 2 - thick + cover, 12, -14, f"H{bar}-01-{t['bars'][1]} B", "Main bars")
    call(mid + turn + g * 2.5, up / 2 + 1.5 * q - thick + cover + 15, 22, -9, "H10-02-200 across", "Bars across")
    call(land * .5, -cover, 2, 16, "H10-03-200 T", "Top bars")
    call(L - land * .5, up - cover, -16, 12, "H10-03-200 T", "Top bars")
    v.dim((0, -thick), (L, -thick), -9, f"{L:.0f}")
    v.dim((0, 0), (land, 0), 24, f"{land:.0f}")
    v.dim((land, -thick), (end, -thick), -16, f"{n - 1} × {g:.0f} = {(n - 1) * g:.0f}")
    v.dim((L, 0), (L, up), -6, f"{n} × {q:.0f} = {up:.0f}")
    v.dim((0, -thick), (0, 0), 5, f"{thick:.0f}")
    i0, i1, j0, j1 = b.well
    x0, x1, y0, y1 = (float(w) for w in (b.xs[i0], b.xs[i1], b.ys[j0], b.ys[j1]))
    pad = .16 * max(x1 - x0, y1 - y0)
    w = sheet.view("Stair plan", (x0 - pad, y0 - pad, x1 + pad * .5, y1 + pad * .8), (266, 120, 404, 286), "m")
    w.rect(x0, y0, x1 - x0, y1 - y0, layer="steel", part="Stairs")
    _stairs_plan(w, b, s, False, True)
    along = (x1 - x0) >= (y1 - y0)
    w.dim((x0, y1), (x1, y1), 5, mm(x1 - x0))
    w.dim((x0, y0), (x0, y1), 5, mm(y1 - y0))
    sheet.note(f"1. {t['steps']} steps of {q:.0f} mm and {g:.0f} mm on every floor. Flights {t['width'] * 1000:.0f} mm wide. Handrail 900 mm high on the open side.")
    sheet.note(f"2. Concrete C{b.fck}, steel B{b.fyk}, cover {cover:.0f} mm. Both flights have the same bars.")
    sheet.done("stairs")
