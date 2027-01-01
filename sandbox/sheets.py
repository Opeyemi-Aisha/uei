"""Engineering drawings on an A3 sheet in millimetres, shown on the page and saved as DXF for CAD programs."""
import base64
import io
import math

import uei

LAYERS = {"steel": ("#10291d", .45), "outline": ("#10291d", .45), "thin": ("#54705f", .18), "hidden": ("#54705f", .22), "center": ("#d1604a", .16), "dim": ("#2b5fae", .16), "hot": ("#d3452f", .3), "cold": ("#2563c9", .3), "pipe": ("#10291d", .4), "signal": ("#7a4fc4", .2), "text": ("#10291d", .2)}
FILLS = {"mint": "#c4f2d1", "sky": "#cfe5ff", "butter": "#fff0b3", "peach": "#ffdcc7", "lilac": "#e6dcff", "rose": "#ffd6dc", "paper": "#ffffff", "ink": "currentColor"}


TEXT = 1.55  # Letters are drawn this much larger than their nominal size, so the sheet can be read on a screen.


def wrap(text, width):
    """Break a label into at most two lines."""
    words, lines = str(text).split(), [""]
    for w in words:
        if lines[-1] and len(lines[-1]) + len(w) + 1 > width and len(lines) < 2:
            lines.append(w)
        else:
            lines[-1] = f"{lines[-1]} {w}".strip()
    return lines


def _box(t, room=.0):
    """The four corners of a label, and the directions along it and up."""
    w, h, a = (.56 if t.get("b") else .53) * t["z"] * len(t["s"]), .74 * t["z"], math.radians(t.get("r", 0))
    along, up = (math.cos(a), math.sin(a)), (-math.sin(a), math.cos(a))
    left = {"start": 0, "middle": -w / 2, "end": -w}[t["a"]]
    return [(t["x"] + along[0] * u + up[0] * v, t["y"] + along[1] * u + up[1] * v) for u, v in ((left - room, -room), (left + w + room, -room), (left + w + room, h + room), (left - room, h + room))], along, up


def _apart(a, b):
    """Is there a line between two boxes with four corners?"""
    for p in (a, b):
        for i in (0, 1):
            n = (p[i + 1][1] - p[i][1], p[i][0] - p[i + 1][0])
            x, y = [n[0] * q[0] + n[1] * q[1] for q in a], [n[0] * q[0] + n[1] * q[1] for q in b]
            if max(x) <= min(y) + 1e-9 or max(y) <= min(x) + 1e-9:
                return True
    return False


def tidy(items, notes=(0, 0)):
    """Labels that lie on each other, on the title block or over the edge of the sheet are moved to the nearest free place. Returns how many could not be placed well."""
    words = [i for i in items if i["t"] == "text" and i["s"].strip()]
    for t in words:
        if t.get("u"):  # The text of a dimension that is longer than its line.
            room = math.dist(t["u"], t["v"])
            t["z"] = round(max(min(t["z"], 2.6), min(t["z"], .92 * room / (.53 * len(t["s"])))), 2)
    words.sort(key=lambda t: (not t.get("u"), not t.get("i"), bool(t.get("b")), -t["z"]))
    block = lambda l, b, r, t: [(l, b), (r, b), (r, t), (l, t)]
    placed, lost = [block(250, 10, 410, 28)] + ([block(14, 11, 14 + notes[0], 12 + notes[1])] if notes[0] else []), 0
    lines = [(p, q) for i in items if i["t"] == "poly" for p, q in zip(i["p"], i["p"][1:] + ([i["p"][0]] if i.get("c") else []))]
    for t in words:
        def cost(dx, dy, z):
            x, y, size = t["x"], t["y"], t["z"]
            t.update(x=x + dx, y=y + dy, z=z)
            box = _box(t, .9 if t.get("i") or t.get("u") else .25)[0]
            t.update(x=x, y=y, z=size)
            out = sum(max(0, 11.5 - p[0], p[0] - 408.5) + max(0, 11 - p[1], p[1] - 286) for p in box)
            hits = sum(not _apart(box, o) for o in placed)
            return hits * 1000 + out * 100, box
        first, box = cost(0, 0, t["z"])
        if first:
            _, along, up = _box(t)
            w, h, best = .53 * t["z"] * len(t["s"]), 1.25 * t["z"], None
            for z in (t["z"], max(t["z"] * .8, 2.6)):
                for u in (0, -.25, .25, -.5, .5, -.75, .75, -1.05, 1.05):
                    for v in (0, 1, -1, .5, -.5, 2, -2, 3, -3, 4, -4, 5, -5):
                        dx, dy = along[0] * u * w + up[0] * v * h, along[1] * u * w + up[1] * v * h
                        bad, b = cost(dx, dy, z)
                        if best and bad > best[0]:
                            continue
                        over = sum(not _apart(b, [p, q, q, p]) for p, q in lines if min(p[0], q[0]) < max(c[0] for c in b) and max(p[0], q[0]) > min(c[0] for c in b) and min(p[1], q[1]) < max(c[1] for c in b) and max(p[1], q[1]) > min(c[1] for c in b))
                        rank = (bad, math.hypot(dx, dy) + 2.5 * over + (z < t["z"]) * 4)
                        if best is None or rank < best[:2]:
                            best = (*rank, dx, dy, z, b)
                if best[0] == 0:
                    break
            lost += best[0] >= 1000
            t.update(x=round(t["x"] + best[2], 2), y=round(t["y"] + best[3], 2), z=round(best[4], 2))
            box = best[5]
        placed.append(box)
    return lost


class Sheet:
    """Everything here is in millimetres from the bottom left of a 420 by 297 sheet."""

    def __init__(self, title):
        self.title, self.items, self.notes, self.views, self.free, self.about = uei._short(title, 90), [], [], [], False, {}

    def add(self, **item):
        uei._need(len(self.items) < 6000, "the drawing has too many lines")
        self.items.append({k: (round(v, 2) if isinstance(v, float) else v) for k, v in item.items() if v not in (None, "", False)})

    def poly(self, points, layer="outline", fill=None, closed=True, part=None, dash=False):
        uei._need(layer in LAYERS, f"layer must be one of {', '.join(LAYERS)}")
        uei._need(fill is None or fill in FILLS, f"fill must be one of {', '.join(FILLS)}")
        self.add(t="poly", p=[[round(float(x), 2), round(float(y), 2)] for x, y in points], l=layer, f=fill, c=closed, part=part, d=dash or layer in ("hidden", "signal", "center"))

    def circle(self, x, y, r, layer="outline", fill=None, part=None):
        self.add(t="circle", x=float(x), y=float(y), r=float(r), l=layer, f=fill, part=part)

    def text(self, x, y, text, size=3.0, anchor="start", layer="text", input=None, turn=0, bold=False, part=None):
        self.add(t="text", x=float(x), y=float(y), s=uei._short(text, 160), z=round(float(size) * TEXT, 2), a=anchor, l=layer, i=input, r=turn, b=bold, part=part)

    def line(self, x1, y1, x2, y2, **style):
        self.poly([(x1, y1), (x2, y2)], closed=False, **style)

    def rect(self, x, y, w, h, **style):
        self.poly([(x, y), (x + w, y), (x + w, y + h), (x, y + h)], **style)

    def arrow(self, x1, y1, x2, y2, layer="outline", head=2.4, part=None):
        self.poly([(x1, y1), (x2, y2)], layer, closed=False, part=part)
        a = math.atan2(y2 - y1, x2 - x1)
        self.poly([(x2, y2), (x2 - head * math.cos(a - .32), y2 - head * math.sin(a - .32)), (x2 - head * math.cos(a + .32), y2 - head * math.sin(a + .32))], layer, "ink", part=part)

    def dim(self, p, q, offset, text, input=None):
        """A dimension line. offset moves it away from the two points, to the left of the direction p to q."""
        a = math.atan2(q[1] - p[1], q[0] - p[0])
        n = (-math.sin(a), math.cos(a))
        s = 1 if offset > 0 else -1
        u, v = [(e[0] + n[0] * offset, e[1] + n[1] * offset) for e in (p, q)]
        for e, f in ((p, u), (q, v)):
            self.poly([(e[0] + n[0] * s, e[1] + n[1] * s), (f[0] + n[0] * s, f[1] + n[1] * s)], "dim", closed=False)
        mid = ((u[0] + v[0]) / 2, (u[1] + v[1]) / 2)
        self.arrow(*mid, *u, "dim", 1.8)
        self.arrow(*mid, *v, "dim", 1.8)
        turn = math.degrees(a)
        turn = turn - 180 if turn > 91 else turn + 180 if turn < -89 else turn
        r = math.radians(turn)
        self.text(mid[0] - math.sin(r) * 1.1, mid[1] + math.cos(r) * 1.1, text, 3, "middle", "dim", input, turn)
        self.items[-1].update(u=[round(float(c), 2) for c in u], v=[round(float(c), 2) for c in v])  # So that it can be dragged on the page.

    def place(self, title, box, x0, y0, scale, axes=("across", "up")):
        """Remember which part of the real object an area of the sheet shows, so that a click on it can be understood."""
        if len(self.views) < 20:
            self.views.append({"title": uei._short(title or "", 60), "box": [round(float(c), 2) for c in box], "x": round(float(x0), 4), "y": round(float(y0), 4), "k": float(scale), "axes": list(axes)})

    def view(self, title, window, box):
        """An area of the sheet that shows a part of the real world. window and box are (left, bottom, right, top)."""
        return View(self, title, window, box)

    @staticmethod
    def nice(size, room):
        """A usual drawing scale at which `size` metres fits in `room` millimetres."""
        need = size * 1000 / room
        return f"1:{next((n * 10 ** k for k in range(6) for n in (1, 2, 5) if n * 10 ** k >= need), 1)}"

    def note(self, text):
        self.notes.append(uei._short(text, 150))

    def done(self, name=None, keep=True):
        """Finish the drawing: add the frame and title block, show it and save a DXF."""
        if uei.BRAND == "Nucle" and not self.free:
            self.lost = tidy(self.items, (max((2.5 * TEXT * .5 * len(n) for n in self.notes[:5]), default=0), 6 * len(self.notes[:5])))
            self.items.sort(key=lambda i: i["t"] == "text")  # Labels lie on top of the lines.
        ink, drawn = "outline", len(self.items)
        self.poly([(10, 10), (410, 10), (410, 287), (10, 287)], ink)
        self.poly([(250, 10), (410, 10), (410, 28), (250, 28)], ink, "mint")
        self.text(254, 19.6, self.title, 3.6 if len(self.title) < 34 else 3.6 * 34 / len(self.title), bold=True)
        self.text(254, 13, f"Preliminary design by {uei.BRAND}. Not for construction.", 2.3)
        self.text(406, 19.6, uei.BRAND, 3.6, "end", bold=True)
        for i, n in enumerate(self.notes[:5]):
            self.text(15, 14 + 6 * (len(self.notes[:5]) - 1 - i), n, 2.5)
        for i in self.items[drawn:]:
            i["x0"] = 1  # The frame, title block and notes are not part of the design.
        uei._add({"kind": "sheet", "title": self.title, "items": self.items, "views": self.views, **({"free": True} if self.free else {}), **({"about": self.about} if self.about and uei.BRAND == "Nucle" else {})})  # free: a diagram, on which things may be moved about.
        if not keep:
            return self._dxf()
        uei._keep(f"{name or self.title}.dxf".replace(" ", "_"), self._dxf())

    def _dxf(self):
        import ezdxf
        doc = ezdxf.new("R2010", setup=True)
        doc.units = ezdxf.units.MM
        space = doc.modelspace()
        for name, (color, width) in LAYERS.items():
            doc.layers.add(name.upper(), **({"color": 7} if uei.BRAND == "Nucle" else {"true_color": int(color[1:], 16)}), linetype={"hidden": "DASHED", "center": "CENTER", "signal": "DASHED"}.get(name, "CONTINUOUS"), lineweight=min((13, 18, 25, 35, 50), key=lambda w: abs(w - width * 100)))
        for i in self.items:
            on = {"layer": i["l"].upper()}
            if i["t"] == "poly":
                space.add_lwpolyline(i["p"], close=bool(i.get("c")), dxfattribs=on)
            elif i["t"] == "circle":
                space.add_circle((i["x"], i["y"]), i["r"], dxfattribs=on)
            else:
                space.add_text(i["s"], height=i["z"] * .72, rotation=i.get("r", 0), dxfattribs=on).set_placement((i["x"], i["y"]), align={"start": ezdxf.enums.TextEntityAlignment.LEFT, "middle": ezdxf.enums.TextEntityAlignment.CENTER, "end": ezdxf.enums.TextEntityAlignment.RIGHT}[i["a"]])
        out = io.StringIO()
        doc.write(out)
        return out.getvalue()


class View:
    def __init__(self, sheet, title, window, box):
        self.sheet = sheet
        (l, b, r, t), (L, B, R, T) = window, box
        uei._need(r > l and t > b, "a view needs a window with some width and height")
        self.scale = min((R - L) / (r - l), (T - B - 9) / (t - b))
        self.x0, self.y0 = (L + R) / 2 - (l + r) / 2 * self.scale, (B + T - 9) / 2 - (b + t) / 2 * self.scale
        sheet.place(title, box, self.x0, self.y0, self.scale)
        if title:
            sheet.text((L + R) / 2, min(T - 6, self.y0 + t * self.scale + 3), title, 3.2, "middle", bold=True)

    def at(self, x, y):
        return self.x0 + x * self.scale, self.y0 + y * self.scale

    def poly(self, points, **style):
        self.sheet.poly([self.at(*p) for p in points], **style)

    def line(self, x1, y1, x2, y2, **style):
        self.poly([(x1, y1), (x2, y2)], closed=False, **style)

    def rect(self, x, y, w, h, **style):
        self.poly([(x, y), (x + w, y), (x + w, y + h), (x, y + h)], **style)

    def circle(self, x, y, r, **style):
        self.sheet.circle(*self.at(x, y), r * self.scale, **style)

    def arc(self, x, y, r, start, end, **style):
        n = max(6, round(abs(end - start) / 8))
        self.poly([(x + r * math.cos(math.radians(start + (end - start) * i / n)), y + r * math.sin(math.radians(start + (end - start) * i / n))) for i in range(n + 1)], closed=False, **style)

    def arrow(self, x1, y1, x2, y2, **style):
        self.sheet.arrow(*self.at(x1, y1), *self.at(x2, y2), **style)

    def text(self, x, y, text, dx=0, dy=0, **style):
        """dx and dy shift the text by millimetres on the sheet."""
        a, b = self.at(x, y)
        self.sheet.text(a + dx, b + dy, text, **style)

    def dim(self, p, q, offset, text, input=None):
        self.sheet.dim(self.at(*p), self.at(*q), offset, text, input)

    def support(self, x, y, kind):
        a, b = self.at(x, y)
        s = self.sheet
        if kind == "fixed":
            s.poly([(a - 6, b), (a + 6, b)], closed=False)
        else:
            s.poly([(a, b), (a - 3.5, b - 5.5), (a + 3.5, b - 5.5)], fill="butter")
            b -= 5.5
            if kind == "roller":
                b -= 1.6
                s.poly([(a - 5, b), (a + 5, b)], closed=False)
            else:
                s.poly([(a - 5, b), (a + 5, b)], closed=False)
        for i in range(6):
            s.poly([(a - 5 + i * 2, b), (a - 6.6 + i * 2, b - 1.8)], "thin", closed=False)


# ---------- Process flow diagrams ----------

UNITS = {"feed": (0, 0), "product": (0, 0), "exchanger": (16, 16), "heater": (16, 16), "cooler": (16, 16), "furnace": (18, 22), "pump": (13, 13), "compressor": (16, 16), "expander": (16, 16), "valve": (11, 8), "mixer": (12, 14), "splitter": (12, 14), "tank": (22, 20), "vessel": (14, 28), "drum": (28, 14), "column": (14, 46), "reactor": (18, 30), "filter": (16, 16), "block": (28, 16)}


def flowsheet(title, units, streams, instruments=()):
    """Lay out and draw a process flow diagram, or a simple P&ID when instruments are given."""
    units = {u["id"]: {**u} for u in units}
    for u in units.values():
        uei._need(u.get("kind") in UNITS, f"unit kind must be one of {', '.join(UNITS)}")
    for s in streams:
        uei._need(s["from"] in units and s["to"] in units, f"stream {s.get('id')} joins a unit that does not exist")
    order = list(units)
    column, back = {}, set()
    for u in order:  # Left to right by the longest path. A stream that would go backwards is a recycle.
        column.setdefault(u, 0)
    ahead = set()
    def reach(a, goal, seen=()):
        return a == goal or any(streams[i]["from"] == a and streams[i]["to"] not in seen and reach(streams[i]["to"], goal, (*seen, a)) for i in ahead)
    for i, s in enumerate(streams):  # The order in which streams are given decides which one closes a loop.
        (back if reach(s["to"], s["from"]) else ahead).add(i)
    for _ in order:
        for i, s in enumerate(streams):
            if i not in back:
                column[s["to"]] = max(column[s["to"]], column[s["from"]] + 1)
    for u in order:  # Bring loose feeds next to the unit they enter.
        after = [column[s["to"]] for i, s in enumerate(streams) if s["from"] == u and i not in back]
        if after and not any(s["to"] == u for i, s in enumerate(streams) if i not in back):
            column[u] = min(after) - 1
    low = min(column.values())
    lanes, rows = {}, {}
    for u in sorted(order, key=lambda u: column[u]):
        c = column[u] = column[u] - low
        near = [rows[s["from"]] for i, s in enumerate(streams) if s["to"] == u and s["from"] in rows and i not in back]
        want = round(sum(near) / len(near)) if near else 0
        taken = lanes.setdefault(c, set())
        want = next(w for k in range(99) for w in (want + k, want - k) if w not in taken)
        taken.add(want)
        rows[u] = want
    for u, spec in units.items():
        if spec.get("at"):
            column[u], rows[u] = spec["at"]
    sheet = Sheet(title)
    sheet.free = True
    left, right, top, bottom = 48, 372, 268, 58
    wide = max(column.values()) + 1
    first = min(column.values())
    # A long process is folded into bands, read like lines of text.
    bands = 1 if wide - first <= 7 or any(u.get("at") for u in units.values()) else 2 if wide - first <= 14 else 3
    per = math.ceil((wide - first) / bands)
    band = {u: int((column[u] - first) // per) for u in order}
    for i, s in enumerate(streams):  # A product or feed stays in the band of the unit it belongs to.
        a, b = s["from"], s["to"]
        if units[b]["kind"] == "product" and band[b] != band[a]:
            band[b], column[b] = band[a], column[a] + 1
        if units[a]["kind"] == "feed" and band[a] != band[b]:
            band[a], column[a] = band[b], column[b] - 1
    begin = {k: min((column[u] for u in order if band[u] == k), default=0) for k in range(bands)}
    most = max(max((column[u] for u in order if band[u] == k), default=0) - begin[k] for k in range(bands))
    levels = {k: sorted({rows[u] for u in order if band[u] == k}) for k in range(bands)}
    total = sum(len(v) for v in levels.values()) + .35 * (bands - 1)
    gx, gy = min(78, (right - left) / max(1, most)), min(72, (top - bottom) / max(1, total))
    y, line = (top + bottom) / 2 + gy * total / 2 - gy * .42, {}
    for k in range(bands):
        for r in range(int(min(levels[k], default=0)), int(max(levels[k], default=0)) + 1) if not any(u.get("at") for u in units.values()) else levels[k]:
            if r in levels[k]:
                line[k, r] = y
                y -= gy
        y -= .35 * gy
    start = (left + right) / 2 - gx * most / 2
    place = {u: (start + (column[u] - begin[band[u]]) * gx, line[band[u], rows[u]]) for u in order}
    zoom = max(.6, min(1.15, gx / 46 if most else 1.15, gy / 56))
    small, letters = max(.74, min(1, gy / 40)), int(max(13, min(24, gx / 2.5)))  # Lettering for a crowded sheet, and how long a line of it may be.
    size = {u: (UNITS[units[u]["kind"]][0] * zoom, UNITS[units[u]["kind"]][1] * zoom) for u in order}
    outs, ins = {u: [] for u in order}, {u: [] for u in order}
    for i, s in enumerate(streams):
        outs[s["from"]].append(i)
        ins[s["to"]].append(i)
    def port(u, i, side):
        if units[u]["kind"] in ("feed", "product"):
            return place[u][0] + 7 * side * (1 if units[u]["kind"] == "feed" else .7), place[u][1]
        group = sorted((outs if side > 0 else ins)[u], key=lambda k: -place[streams[k]["to" if side > 0 else "from"]][1])
        n, k = len(group), group.index(i)
        spread = size[u][1] * (.66 if units[u]["kind"] in ("column", "vessel", "reactor", "drum", "tank") else .5)
        return place[u][0] + side * size[u][0] / 2, place[u][1] + (spread * (.5 - k / (n - 1)) if n > 1 else 0)
    middle, floor = {}, min(p[1] - size[u][1] / 2 for u, p in place.items()) - 16
    for i, s in enumerate(streams):
        a, b = port(s["from"], i, 1), port(s["to"], i, -1)
        layer = {"hot": "hot", "cold": "cold"}.get(s.get("tone"), "pipe")
        if i not in back and band[s["from"]] != band[s["to"]]:  # On to the next band.
            edge, below = max(p[0] + size[u][0] / 2 for u, p in place.items() if band[u] == band[s["from"]]) + 9, max(p[1] + size[u][1] / 2 for u, p in place.items() if band[u] == band[s["to"]]) + 5
            head = b[0] - 9
            path = [a, (edge, a[1]), (edge, below), (head, below), (head, b[1]), b]
            tag = ((edge + head) / 2, below)
        elif i in back:
            path = [a, (a[0] + 5, a[1]), (a[0] + 5, floor), (b[0] - 6, floor), (b[0] - 6, b[1]), b]
            floor -= 9
            tag = ((a[0] + b[0]) / 2, path[2][1])
        else:
            lane = sorted(outs[s["from"]], key=lambda k: abs(port(streams[k]["to"], k, -1)[1] - port(s["from"], k, 1)[1])).index(i)
            x = a[0] + (b[0] - a[0]) * (.5 + .13 * ((lane + 1) // 2) * (-1) ** lane) if abs(a[1] - b[1]) > .5 else a[0]
            path = [a, (x, a[1]), (x, b[1]), b] if abs(a[1] - b[1]) > .5 else [a, b]
            legs = [(path[k], path[k + 1]) for k in range(len(path) - 1) if abs(path[k][1] - path[k + 1][1]) < .5]
            leg = max(legs, key=lambda g: abs(g[1][0] - g[0][0]))
            tag = ((leg[0][0] + leg[1][0]) / 2, leg[0][1])
        sheet.poly(path[:-1] + [((path[-2][0] + path[-1][0]) / 2, path[-1][1])], layer, closed=False)
        sheet.arrow((path[-2][0] + path[-1][0]) / 2, path[-1][1], *path[-1], layer)
        middle[s["id"]] = tag
    for s in streams:
        x, y = middle[s["id"]]
        r = 4.4
        sheet.poly([(x - r - len(str(s["id"])) * .9, y), (x, y + r), (x + r + len(str(s["id"])) * .9, y), (x, y - r)], "thin", "butter", part=str(s["id"]))
        sheet.text(x, y - 1.3, str(s["id"]), 2.3, "middle", part=str(s["id"]))
        for k, note in enumerate([s.get("label"), s.get("note")]):
            if note and not (k == 0 and units[s["to"]].get("label") == note or k == 0 and units[s["from"]].get("label") == note):
                sheet.text(x, y + 5.6 if k == 0 else y - 8.4, note, 2.1, "middle", input=s.get("input") if k == 1 or not s.get("note") else None)
    for u in order:
        _symbol(sheet, units[u], place[u], size[u], zoom, small, letters)
    placed = {}
    for t in instruments:
        on = t["on"]
        uei._need(on in place or on in middle, f"instrument {t['id']} is on something that does not exist")
        x, y = place.get(on) or middle[on]
        n = placed[on] = placed.get(on, 0) + 1
        px, py = x + (n - 1) * 12 - (6 if n > 1 else 0), y + (size[on][1] / 2 if on in size else 3) + 13
        sheet.poly([(px, py - 5.4), (x + (n - 1) * 3, y + (size[on][1] / 2 if on in size else 3.6))], "thin", closed=False)
        if t.get("controls"):
            goal = place.get(t["controls"]) or middle.get(t["controls"])
            uei._need(goal, f"instrument {t['id']} controls something that does not exist")
            high = max(py, goal[1] + 14) + 9
            sheet.poly([(px, py + 5.4), (px, high), (goal[0], high), (goal[0], goal[1] + (size[t["controls"]][1] / 2 if t["controls"] in size else 3.6))], "signal", closed=False)
        sheet.circle(px, py, 5.4, fill="lilac", part=t["id"])
        head, _, number = str(t["id"]).partition("-")
        sheet.text(px, py + .4, head, 2.1, "middle", part=t["id"])
        sheet.text(px, py - 3.6, number, 1.8, "middle", part=t["id"])
    return sheet


def _symbol(sheet, u, at, size, zoom, small=1.0, letters=13):
    (x, y), (w, h), kind, name = at, size, u["kind"], u["id"]
    P = lambda *pts: [(x + a * w / 2, y + b * h / 2) for a, b in pts]
    fill = {"exchanger": "peach", "heater": "rose", "cooler": "sky", "furnace": "rose", "pump": "mint", "compressor": "mint", "expander": "mint", "reactor": "butter", "column": "lilac", "vessel": "sky", "drum": "sky", "tank": "sky"}.get(kind, "paper")
    if kind in ("feed", "product"):
        s = 1 if kind == "feed" else -1
        lines = wrap(u.get("label") or name, max(10, int(letters * .7)))
        for k, line in enumerate(lines):
            sheet.text(x + (6 if s > 0 else -3), y - 1.4 + (len(lines) - 1) * 2.8 * small - k * 5.6 * small, line, 2.6 * small, "end" if s > 0 else "start", bold=True, part=name)
        return
    if kind in ("exchanger", "heater", "cooler"):
        sheet.circle(x, y, w / 2, fill=fill, part=name)
        sheet.poly(P((-1, 0), (-.45, 0), (-.2, .55), (.2, -.55), (.45, 0), (1, 0)), closed=False, part=name)
        if kind != "exchanger":
            sheet.arrow(*(P((-.95, -.95), (.95, .95)) if kind == "heater" else P((-.95, .95), (.95, -.95)))[0], *(P((-.95, -.95), (.95, .95)) if kind == "heater" else P((-.95, .95), (.95, -.95)))[1], "hot" if kind == "heater" else "cold")
    elif kind == "pump":
        sheet.poly(P((-.75, -1.25), (.75, -1.25), (0, -.2)), "thin", fill, part=name)
        sheet.circle(x, y, w / 2, fill=fill, part=name)
        sheet.poly(P((-.5, .85), (1, 0), (-.5, -.85)), closed=False, part=name)
    elif kind in ("compressor", "expander"):
        a, b = (1, .45) if kind == "compressor" else (.45, 1)
        sheet.poly(P((-1, a), (1, b), (1, -b), (-1, -a)), fill=fill, part=name)
    elif kind == "valve":
        sheet.poly(P((-1, 1), (1, -1), (1, 1), (-1, -1)), fill="butter", part=name)
    elif kind in ("mixer", "splitter"):
        sheet.poly(P((-1, 1), (1, 0), (-1, -1)) if kind == "mixer" else P((-1, 0), (1, 1), (1, -1)), fill="mint", part=name)
    elif kind in ("column", "vessel", "reactor", "drum"):
        lying = kind == "drum"
        cap = .28
        arc = [(math.cos(t / 8 * math.pi), math.sin(t / 8 * math.pi)) for t in range(9)]
        r = min(w, h) / max(w, h) * .5
        up = [(a, 1 - r + b * r) for a, b in arc] + [(-a, -1 + r - b * r) for a, b in arc]
        sheet.poly(P(*([(b, a) for a, b in up] if lying else up)), fill=fill, part=name)
        if kind == "column":
            for k in range(7):
                v = -.66 + k * .22
                sheet.poly(P((-1, v), (.55, v)) if k % 2 else P((-.55, v), (1, v)), "thin", closed=False, part=name)
        if kind == "reactor":
            for a, b in ((-1, 1), (1, -1)):
                sheet.poly(P((a, -.5), (b, .5)), "thin", closed=False, part=name)
            for v in (-.5, .5):
                sheet.poly(P((-1, v), (1, v)), "thin", closed=False, part=name)
    elif kind == "furnace":
        sheet.poly(P((-1, -1), (1, -1), (1, .3), (.35, .7), (.35, 1), (-.35, 1), (-.35, .7), (-1, .3)), fill=fill, part=name)
        sheet.poly(P((-1, -.2), (-.4, -.2), (-.2, .2), (.2, -.5), (.4, -.2), (1, -.2)), "hot", closed=False, part=name)
    elif kind == "tank":
        sheet.poly(P((-1, -1), (1, -1), (1, .6), (0, 1), (-1, .6)), fill=fill, part=name)
    else:
        sheet.poly(P((-1, -1), (1, -1), (1, 1), (-1, 1)), fill="mint", part=name)
        if kind == "block":
            sheet.text(x, y - 1, u.get("label") or name, 2.6, "middle", part=name)
            return
        sheet.poly(P((-1, -1), (1, 1)), "hidden", closed=False, part=name)
    base = y - h / 2 * (1.3 if kind == "pump" else 1) - 5.6 * small
    sheet.text(x, base, name, 2.6 * small, "middle", bold=True, input=u.get("input") if not u.get("note") else None, part=name)
    for line in wrap(u.get("label") or "", letters):
        if line:
            base -= 5 * small
            sheet.text(x, base, line, 2.1 * small, "middle", part=name)
    if u.get("note"):
        sheet.text(x, base - 5.4 * small, u["note"], 2.1 * small, "middle", layer="dim", input=u.get("input"), part=name)
