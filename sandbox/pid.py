"""Piping and instrumentation diagrams for a plant from plants.py: equipment, lines with sizes, control loops, trips and relief valves."""
import io
import math
import textwrap
import zipfile

import uei
from plants import _MW
from sheets import Sheet

SIZES = (1, 1.5, 2, 3, 4, 6, 8, 10, 12, 14, 16, 18, 20, 24, 30, 36, 42, 48, 54, 60, 72)
MID = 150.0


def service(s):
    top = max(s.n, key=s.n.get)
    if s.vapour < .5:
        return "PW" if s.x("H2O") > .9 else "PL"
    if s.x("H2O") > .95:
        return "ST"
    if s.x("O2") > .9:
        return "OX"
    if s.x("N2") > .5:
        return "FG" if s.x("CO2") > .02 else "AR"
    return {"H2": "HG", "CO2": "CD", "CH4": "NG", "NH3": "AM"}.get(top, "PG") if s.x(top) > .8 else "PG"


SERVICES = {"PW": "process water", "PL": "process liquid", "ST": "steam", "OX": "oxygen", "FG": "flue gas", "AR": "air", "HG": "hydrogen", "CD": "carbon dioxide", "NG": "natural gas or methane", "AM": "ammonia", "PG": "process gas", "CWS": "cooling water supply", "CWR": "cooling water return", "BFW": "boiler feed water"}


def line_size(s):
    speed = 2.0 if s.vapour < .5 else 25.0 if s.P > 5 else 30.0
    inch = math.sqrt(4 * s.volume / math.pi / speed) / .0254
    many = 1
    while inch / math.sqrt(many) > SIZES[-1]:
        many += 1
    return many, next(d for d in SIZES if d >= inch / math.sqrt(many)), speed


def rating(P, T):
    # Carbon steel holds less when hot, so the class rises with temperature.
    cold = P / max(.35, 1 - max(0, T - 100) / 700)
    name = "A" if cold < 17 else "B" if cold < 44 else "D" if cold < 88 else "E" if cold < 132 else "F"
    return name + ("3" if T > 650 else "2" if T > 400 else "1")


class Bigger(Sheet):
    """Small lettering, made easier to read."""

    def text(self, x, y, words, size=3, *rest, **more):
        return super().text(x, y, words, size * 1.22 if size < 2 else size * 1.1 if size < 2.4 else size, *rest, **more)

    def close(self):
        """Finish the sheet and give its DXF back, so that all P&IDs go into one file."""
        return self.done(keep=False)


class Page:
    def __init__(self, sheet, work):
        self.s, self.work = sheet, work

    def line(self, *points, layer="pipe", part=None):
        self.s.poly(points, layer, closed=False, part=part)

    def flow(self, *points, part=None, layer="pipe"):
        """A pipe with an arrow at its end."""
        if len(points) > 2:
            self.line(*points[:-1], part=part, layer=layer)
        self.s.arrow(*points[-2], *points[-1], layer, 2.6, part=part)

    def valve(self, x, y, up=False, tag=None, control=True, side=1):
        """A valve. Returns the point where its signal arrives."""
        a, b = 3.0, 1.9
        self.s.poly([(x - a, y + b), (x + a, y - b), (x + a, y + b), (x - a, y - b)] if not up else [(x - b, y - a), (x + b, y + a), (x - b, y + a), (x + b, y - a)], "outline", "butter" if control else "paper", part=tag or "valve")
        if not control:
            return x, y
        if up:
            self.line((x, y), (x + 5 * side, y), layer="thin")
            self.s.poly([(x + 5 * side, y - 2.4), (x + 6.6 * side, y - 1.7), (x + 7.3 * side, y), (x + 6.6 * side, y + 1.7), (x + 5 * side, y + 2.4)], "outline", "butter", part=tag)
            if tag:
                self.s.text(x + 5 * side, y - 6, tag, 1.7, "start" if side > 0 else "end", part=tag)
            return x + 7.3 * side, y
        self.line((x, y), (x, y + 5), layer="thin")
        self.s.poly([(x - 2.4, y + 5), (x - 1.7, y + 6.6), (x, y + 7.3), (x + 1.7, y + 6.6), (x + 2.4, y + 5)], "outline", "butter", part=tag)
        if tag:
            self.s.text(x, y - 6, tag, 1.7, "middle", part=tag)
        return x, y + 7.3

    def bubble(self, x, y, letters, number, room=True):
        """An instrument. A line through it means that it is shown in the control room."""
        tag = f"{letters}-{number}"
        self.s.circle(x, y, 5.2, fill="lilac" if room else "paper", part=tag)
        if room:
            self.line((x - 5.2, y), (x + 5.2, y), layer="thin", part=tag)
        self.s.text(x, y + .9, letters, 1.8, "middle", part=tag)
        self.s.text(x, y - 3.7, str(number), 1.7, "middle", part=tag)
        return tag

    def signal(self, *points):
        self.s.poly(points, "signal", closed=False)

    def relief(self, x, y, number, bar):
        tag = f"PSV-{number}"
        self.line((x, y), (x, y + 5))
        self.s.poly([(x - 2, y + 5), (x + 2, y + 5), (x, y + 8.4)], "outline", "rose", part=tag)
        self.s.poly([(x, y + 8.4), (x + 4, y + 6.4), (x + 4, y + 10.4)], "outline", "rose", part=tag)
        self.flow((x + 4, y + 8.4), (x + 11, y + 8.4))
        self.s.text(x + 12, y + 8.6, tag, 1.7, part=tag)
        self.s.text(x + 12, y + 4.8, f"{bar:.0f} bar, to flare", 1.5, part=tag)
        return tag

    def flag(self, x, y, words, name, into, part=None):
        """The mark of a line that comes from, or goes to, another sheet. x is its end nearest to the equipment."""
        w = 34
        p = [(x - w, y - 3.8), (x - 4, y - 3.8), (x, y), (x - 4, y + 3.8), (x - w, y + 3.8)] if into else [(x, y - 3.8), (x + w - 4, y - 3.8), (x + w, y), (x + w - 4, y + 3.8), (x, y + 3.8)]
        self.s.poly(p, "thin", "sky", part=part)
        left = x - w + 1.5 if into else x + 1.5
        self.s.text(left, y - 1, words[:20], 1.7, part=part)
        for k, words in enumerate(textwrap.wrap(name, 21)[:2]):
            self.s.text(left, y - 8 - 3.4 * k, words, 1.6, part=part)


SHAPE = {"reactor": (18, 46), "column": (15, 60), "drum": (16, 42), "vessel": (16, 42), "psa": (32, 40), "heater": (30, 13), "cooler": (30, 13), "exchanger": (30, 13), "compressor": (24, 22), "pump": (13, 13), "mixer": (18, 8), "splitter": (8, 8), "valve": (6, 4), "furnace": (28, 40)}


def shape(u):
    return (28, 36) if u.kind == "heater" and u.by == "fired" else SHAPE.get(u.kind, (16, 16))


def equipment(g, u, x, y):
    s, (w, h), t = g.s, shape(u), u.tag
    P = lambda *pts: [(x + a * w / 2, y + b * h / 2) for a, b in pts]
    if u.kind in ("reactor", "column", "drum", "vessel"):
        arc = [(math.cos(k / 8 * math.pi), math.sin(k / 8 * math.pi)) for k in range(9)]
        r = w / h * .5
        s.poly(P(*[(a, 1 - r + b * r) for a, b in arc], *[(-a, -1 + r - b * r) for a, b in arc]), "steel", {"reactor": "butter", "column": "lilac"}.get(u.kind, "sky"), part=t)
        if u.kind == "reactor":
            s.poly(P((-1, .45), (1, .45), (1, -.55), (-1, -.55)), "thin", part=t)
            for a, b in ((-1, 1), (1, -1)):
                s.poly(P((a, .45), (b, -.55)), "thin", closed=False, part=t)
        if u.kind == "column":
            for a in (.62, -.05):
                s.poly(P((-1, a), (1, a), (1, a - .5), (-1, a - .5)), "thin", closed=True, part=t)
                s.poly(P((-1, a), (1, a - .5)), "thin", closed=False, part=t)
                s.poly(P((1, a), (-1, a - .5)), "thin", closed=False, part=t)
        if u.kind == "drum":
            s.poly(P((-1, .62), (1, .62)), "hidden", closed=False, part=t)
            s.poly(P((-1, .54), (1, .54)), "hidden", closed=False, part=t)
            s.poly(P((-1, -.35), (1, -.35)), "cold", closed=False, part=t)
    elif u.kind == "psa":
        for a in (-.68, 0, .68):
            s.poly(P((a - .24, .8), (a - .12, 1), (a + .12, 1), (a + .24, .8), (a + .24, -.8), (a + .12, -1), (a - .12, -1), (a - .24, -.8)), "steel", "mint", part=t)
        s.poly(P((-1, 0), (1, 0)), "hidden", closed=False, part=t)
    elif u.kind == "furnace" or (u.kind == "heater" and u.by == "fired"):
        s.poly(P((-1, -1), (1, -1), (1, .35), (.3, .62), (.3, 1.25), (-.3, 1.25), (-.3, .62), (-1, .35)), "steel", "rose", part=t)
        if u.kind == "heater":
            s.poly(P((-1, 0), (-.7, 0), (-.5, .3), (-.2, -.3), (.1, .3), (.4, -.3), (.6, 0), (1, 0)), "hot", closed=False, part=t)
        for a in (-.5, 0, .5):
            s.poly(P((a - .1, -1), (a, -.62), (a + .1, -1)), "hot", "peach", part=t)
    elif u.kind in ("heater", "cooler", "exchanger"):
        s.poly(P((-1, -.8), (1, -.8), (1, .8), (-1, .8)), "steel", {"heater": "peach", "exchanger": "butter"}.get(u.kind, "sky"), part=t)
        for a in (-.72, .72):
            s.poly(P((a, -1), (a, 1)), "steel", closed=False, part=t)
        for b in (-.35, 0, .35):
            s.poly(P((-.72, b), (.72, b)), "thin", closed=False, part=t)
    elif u.kind == "compressor":
        s.poly(P((-1, 1), (1, .45), (1, -.45), (-1, -1)), "steel", "mint", part=t)
        s.line(x, y - h / 2 + 2.6, x, y - h / 2 - 7, layer="thin")
        s.circle(x, y - h / 2 - 12, 5, fill="paper", part=t)
        s.text(x, y - h / 2 - 13.5, "M", 2.4, "middle", part=t)
    elif u.kind == "pump":
        s.circle(x, y, w / 2, layer="steel", fill="mint", part=t)
        s.poly(P((-.5, .8), (1, 0), (-.5, -.8)), closed=False, part=t)
    elif u.kind == "mixer":
        s.poly(P((-1, -1), (1, -1), (1, 1), (-1, 1)), "steel", "mint", part=t)
        for a in (-1, -.33, .33):
            s.poly(P((a, -1), (a + .66, 1)), "thin", closed=False, part=t)
            s.poly(P((a, 1), (a + .66, -1)), "thin", closed=False, part=t)
    elif u.kind == "splitter":
        s.circle(x, y, 1.6, fill="ink", part=t)
    elif u.kind == "valve":
        g.valve(x, y, tag=t)


def tower(g, u, x, lines, details, loop, note, reliefs, trips, goes):
    """What stands round a distillation column: condenser, reflux drum and pump, reboiler, and what controls them."""
    t, sheet, d, i = u.tag, g.s, u.info["distil"], u.info
    w, h = shape(u)
    top, foot, right, left = MID + h / 2, MID - h / 2, x + w / 2, x - w / 2
    C, V, B, P = (f"{t} {k}" for k in ("condenser", "reflux drum", "reboiler", "reflux pump"))
    code = lambda s: lines[s.number][0]
    one, two, off = u.outs[0], u.outs[1], u.outs[2] if len(u.outs) > 2 and u.outs[2].total > 0 else None
    for name, does, facts in ((C, "Condenses the vapour from the top", [["Heat", _MW(i["condenser"])], ["Outlet", f"{one.T:.0f} °C"]]), (V, "Holds the liquid for the reflux and the product", [["Working", f"{one.T:.0f} °C, {one.P:.3g} bar"]]),
                              (B, "Boils the bottom of the column", [["Heat", _MW(i["reboiler"])], ["Bottom", f"{two.T:.0f} °C, {two.P:.3g} bar"]]), (P, "Sends the reflux back and the product out", [["Reflux ratio", f"{i['got']['R']:.3g}"]])):
        details[name] = {"name": name, "where": does, "facts": facts, "ask": [t], "inputs": [u.input] if u.input else []}

    def shell(cx, cy, name):
        sheet.poly([(cx - 15, cy - 6), (cx + 15, cy - 6), (cx + 15, cy + 6), (cx - 15, cy + 6)], "steel", "paper", part=name)
        for k in (-3, 0, 3):
            g.line((cx - 12, cy + k), (cx + 12, cy + k), layer="thin", part=name)
        for k in (-12, 12):
            g.line((cx + k, cy - 6), (cx + k, cy + 6), layer="thin", part=name)
    cx, cy, vy, py, by = x + 80, 214, 190, 164, 112
    # Over the top, through the condenser, into the drum
    g.flow((x, top), (x, 236), (cx, 236), (cx, cy + 6), part=f"{t} vapour")
    shell(cx, cy, C)
    sheet.text(cx + 17, cy + 8, C, 1.7, part=C)
    g.flow((cx + 32, cy + 3), (cx + 15, cy + 3)); sheet.text(cx + 33, cy + 2.2, "Refrigerant" if d["T_top"] < 303 else "CWS", 1.8)
    g.flow((cx + 15, cy - 3), (cx + 32, cy - 3)); sheet.text(cx + 33, cy - 3.8, "Return" if d["T_top"] < 303 else "CWR", 1.8)
    g.flow((cx, cy - 6), (cx, vy + 6))
    r = 6
    arc = [(math.cos(a), math.sin(a)) for a in [math.pi / 2 - math.pi * k / 10 for k in range(11)]]
    sheet.poly([*[(cx + 14 + 4 * a, vy + r * b) for a, b in arc], *[(cx - 14 - 4 * a, vy - r * b) for a, b in arc]], "steel", "paper", part=V)
    sheet.text(cx, vy - .7, "Reflux drum", 1.7, "middle", part=V)
    end = 268
    if off is not None:
        k = loop()
        g.flow((cx + 12, vy + 6), (cx + 12, 202), (end, 202), part=code(off))
        g.flag(end, 202, goes(off), off.end or off.name, False, part=off.end or off.name)
        at = g.valve(cx + 58, 202, tag=f"PV-{k}")
        tag = g.bubble(cx + 74, 220, "PIC", k)
        g.line((cx + 74, 202), (cx + 74, 214.8), layer="thin")
        g.signal((cx + 68.8, 220), (at[0], 220), at)
        note(tag, f"Pressure in {t}", f"moves PV-{k}")
        sheet.text(cx + 66, 204, code(off), 1.6, part=code(off))
    # The pump, the reflux and the product
    g.flow((cx, vy - 6), (cx, py + 4))
    sheet.circle(cx, py, 4, fill="paper", part=P)
    sheet.text(cx + 5.5, py + 4, P, 1.6, part=P)
    k = loop()
    g.flow((cx - 4, py), (x + 24, py), (x + 24, top - 8), (right, top - 8), part=f"{t} reflux")
    at = g.valve(cx - 18, py, tag=f"FV-{k}")
    tag = g.bubble(cx - 34, py + 15, "FIC", k)
    g.line((cx - 34, py), (cx - 34, py + 9.8), layer="thin")
    g.signal((cx - 28.8, py + 15), (at[0], py + 15), at)
    note(tag, f"Reflux to {t}", f"moves FV-{k}")
    k = loop()
    g.flow((cx + 4, py), (end, py), part=code(one))
    g.flag(end, py, goes(one), one.end or one.name, False, part=one.end or one.name)
    at = g.valve(cx + 42, py, tag=f"LV-{k}")
    tag = g.bubble(cx + 42, vy, "LIC", k)
    g.line((cx + 18, vy), (cx + 36.8, vy), layer="thin")
    g.signal((cx + 42, vy - 5.2), at)
    note(tag, f"Liquid level in {V}", f"moves LV-{k}")
    sheet.text(cx + 50, py + 2, code(one), 1.6, part=code(one))
    tag = g.bubble(cx + 74, py - 15, "AI", loop())
    g.line((cx + 74, py), (cx + 74, py - 9.8), layer="thin")
    note(tag, f"Purity of {one.end or one.name}", "alarm when the purity is off")
    # The bottom, and the reboiler beside it
    rx = x + 52
    g.flow((x, foot), (x, 86), (end, 86), part=code(two))
    g.flow((rx, 86), (rx, by - 6), part=f"{t} to reboiler")
    shell(rx, by, B)
    sheet.text(rx + 17, by + 9, B, 1.7, part=B)
    g.flow((rx, by + 6), (rx, by + 18), (right, by + 18), part=f"{t} boil-up")
    g.flag(end, 86, goes(two), two.end or two.name, False, part=two.end or two.name)
    sheet.text(cx + 50, 88, code(two), 1.6, part=code(two))
    k = loop()
    at = g.valve(cx + 42, 86, tag=f"LV-{k}")
    tag = g.bubble(left - 17, foot + 6, "LIC", k)
    g.line((left - 11.8, foot + 6), (left, foot + 6), layer="thin")
    g.signal((left - 17, foot + .8), (left - 17, 102), (at[0], 102), at)
    note(tag, f"Liquid level at the bottom of {t}", f"moves LV-{k}")
    k = loop()
    g.flow((rx + 62, by + 3), (rx + 15, by + 3)); sheet.text(rx + 63, by + 2.2, "Steam", 1.8)
    g.flow((rx + 15, by - 3), (rx + 36, by - 3)); sheet.text(rx + 37, by - 3.8, "Condensate", 1.8)
    at = g.valve(rx + 48, by + 3, tag=None)
    sheet.text(rx + 53, by + 9, f"TV-{k}", 1.7, part=f"TV-{k}")
    tag = g.bubble(right + 15, MID - 6, "TIC", k)
    g.line((right + 9.8, MID - 6), (right, MID - 6), layer="thin")
    g.signal((right + 20.2, MID - 6), (at[0], MID - 6), at)
    note(tag, f"Temperature low in {t}, which holds the purity", f"moves TV-{k}, the steam valve")
    for y, letters, words in ((MID + 26, "PI", f"Pressure at the top of {t}"), (MID + 11, "PDI", f"Pressure drop over {t}, which warns of flooding")):
        tag = g.bubble(left - 17, y, letters, loop())
        g.line((left - 11.8, y), (left, y), layer="thin")
        note(tag, words)
    bar = u.size["P"]
    reliefs.append([g.relief(x + 4, top - 2, loop(), bar), t, float(f"{bar:.3g}"), "flare" if one.lhv > .01 else "safe place outside"])
    trips.append([f"Very high pressure in {t}", "Close the steam to the reboiler"])


def draw(p, title, per=3):
    todo = [u for u in p.units if u.ins and any(s.total > 0 for s in u.outs)]
    pages, now = [], []
    meets = lambda a, b: any(s.total > 0 and (s in b.ins or s.goes == b.tag) for s in a.outs)
    for u in todo:  # Up to three units to a sheet, following the flow. Two that are not joined stand further apart.
        if "distil" in u.info:  # A distillation column has its own sheet, with its condenser, reflux drum and reboiler.
            pages += [now] if now else []
            pages.append([(u, 0)])
            now = []
            continue
        slot = now[-1][1] + (1 if meets(now[-1][0], u) else 2) if now else 0
        if slot >= per:
            pages.append(now)
            now, slot = [], 0
        now.append((u, slot))
    if now:
        pages.append(now)
    where = {u.tag: k for k, page in enumerate(pages, 1) for u, _ in page}
    kept, details = {}, p._about()
    count, instruments, trips, reliefs, lines = [100], [], [], [], {}
    for k, s in enumerate(p.real, 1):
        many, d, speed = line_size(s)
        code = f'{d:g}"-{service(s)}-{1000 + s.number}-{rating(max(s.P * 1.1, s.P + 2), s.T + 30)}'
        lines[s.number] = (f"{many} × {code}" if many > 1 else code, s, many, d, speed)

        if str(s.number) in details:
            one = details[str(s.number)]
            details[code] = {**one, "name": f"Line {1000 + s.number}, {one['name']}", "facts": [*one["facts"][:4], ["Pipe", lines[s.number][0]], ["Speed", f"{speed:.3g} m/s"], *one["facts"][4:]]}

    def loop():
        count[0] += 1
        return count[0]

    def note(tag, what, does=""):
        instruments.append([tag, what, does])

    def fork(s):  # The stream as it is known at its other end, since a recycle has two halves.
        return s.number

    for n, spread in enumerate(pages, 1):
        page = [u for u, _ in spread]
        sheet = Bigger(f"{title}, P&ID {n} of {len(pages)}")
        sheet.free, sheet.about = True, details
        g, xs = Page(sheet, p), [100 + 112 * i for _, i in spread]
        joined = [next((s for s in a.outs if s.total > 0 and (s in b.ins or s.goes == b.tag)), None) for a, b in zip(page, page[1:])]
        for i, (u, x) in enumerate(zip(page, xs)):
            w, h = shape(u)
            top, foot = MID + h / 2, MID - h / 2
            left, right = x - w / 2, x + w / 2
            z = u.size
            # What is known about the equipment, at the head of the sheet.
            out = u.outs[0]
            act = f"{out.T:.0f} °C, {out.P:.0f} bar" if out.P > 3 else f"{out.T:.0f} °C, {out.P:.2f} bar"
            facts = [f"Size {z['text']}" if z.get("text") else "", f"Design {z['T']:.0f} °C, {z['P']:.0f} bar"]
            if abs(u.heat) > 1e-6 and u.kind in ("heater", "cooler"):
                facts.insert(0, f"Duty {_MW(abs(u.heat))}")
            sheet.text(x, 278, u.tag, 3, "middle", bold=True, part=u.tag)
            sheet.text(x, 272, u.label[:34], 2, "middle", part=u.tag)
            sheet.text(x, 266.5, act, 1.9, "middle", layer="dim" if u.input else "text", input=u.input, part=u.tag)
            for k, words in enumerate(t for t in facts if t):
                sheet.text(x, 261.5 - 4.6 * k, words, 1.7, "middle", part=u.tag)
            equipment(g, u, x, MID)

            known = joined[i - 1] if i else None
            ins = sorted([s for s in u.ins if s.total > 0], key=lambda s: (s.number != (known.number if known else -1), s.role == "feed" and len(u.ins) > 1 and u.kind == "reactor", -s.mass))
            meter = {}
            for j, s in enumerate(ins):
                words = f"{s.source}, sheet {where[s.source]}" if s.source in where else "Plant limit"
                name, code = s.end or s.name, lines[s.number][0]
                if j == 0:
                    if known is not None and s.number == known.number:
                        continue  # Drawn with the unit before.
                    fresh = s.source is None
                    start = max(46, left - (62 if fresh else 30))
                    g.flag(start, MID, words, name, True, part=name)
                    g.flow((start, MID), (left, MID), part=code)
                    sheet.text((start + left) / 2 if not fresh else left - 13, MID + (2 if not fresh else -11), code, 1.6, "middle", part=code)
                    y, sx = MID, start
                    vx, bx = left - 24, left - 40
                else:
                    y = 198 + 24 * (j - 1)
                    down = x - 4 * (j - 1) - (4 if len(ins) > 2 or u.kind in ("reactor", "column") else 0)
                    if u.kind in ("mixer", "splitter", "heater", "cooler", "exchanger"):
                        down = x - 4 * (j - 1)
                    start = x - 46
                    g.flag(start, y, words, name, True, part=name)
                    end = (top + (6 if u.kind == "furnace" else 0)) if u.kind != "exchanger" else MID + h / 2 * .8
                    g.flow((start, y), (down, y), (down, end), part=code)
                    sheet.text(down + 1.5, y - 7, code, 1.6, part=code)
                    vx, bx = start + 24, start + 8
                if s.source is None:
                    k = loop()
                    act_at = g.valve(vx, y, tag=f"FV-{k}")
                    kind = "FFIC" if j and u.kind in ("mixer", "reactor") else "FIC"
                    tag = g.bubble(bx, y + 14, kind, k)
                    g.line((bx, y), (bx, y + 8.8), layer="thin")
                    g.signal((bx + 5.2, y + 14), (act_at[0], y + 14), act_at)
                    meter[j] = (tag, vx, y, k)
                    note(tag, f"Flow of {name}", f"moves FV-{k}" + (" to keep a set ratio to the main feed" if kind == "FFIC" else ""))

            if "distil" in u.info:
                tower(g, u, x, lines, details, loop, note, reliefs, trips, lambda s: "Plant limit" if s.role == "product" or s.goes is None else f"{s.goes}, sheet {where.get(s.goes, n)}")
                continue
            outs = [s for s in u.outs if s.total > 0]
            ahead = joined[i] if i < len(joined) else None
            first = ahead or max(outs, key=lambda s: (s.vapour > .5, s.mass if u.kind not in ("column", "psa") else -s.MW))
            goes = lambda s: ("Plant limit" if s.role == "product" or s.goes is None else f"{s.goes}, sheet {where.get(s.goes, n)}")
            code = lines[first.number][0]
            if ahead is not None:
                nx = xs[i + 1] - shape(page[i + 1])[0] / 2
                if ahead not in page[i + 1].ins[:1] and len(page[i + 1].ins) > 1 and page[i + 1].ins[0].number != ahead.number:
                    pass
                g.flow((right, MID), (nx, MID), part=code)
                sheet.text((right + nx) / 2 + 6, MID - 5.6, code, 1.6, "middle", part=code)
            else:
                y, end = MID, right + 30
                g.flow(*([(right, y), (end, y)] if y == MID else [(right, MID), (right + 5, MID), (right + 5, y), (end, y)]), part=code)
                g.flag(end, y, goes(first), first.end or first.name, False, part=first.end or first.name)
                sheet.text(right + 2 if y == MID else end, y + 2 if y == MID else y + 5, code, 1.6, part=code)
            low = [s for s in outs if s is not first]
            for j, s in enumerate(low):
                code, wet = lines[s.number][0], s.vapour < .5 or u.kind in ("column", "psa", "exchanger", "splitter")
                if wet:
                    y, sx = 92 - 16 * j, x + 3 * j
                    g.flow((sx, foot if u.kind != "exchanger" else MID - h * .4), (sx, y), (x + 28, y), part=code)
                    g.flag(x + 28, y, goes(s), s.end or s.name, False, part=s.end or s.name)
                    sheet.text(sx + 1.5, y + 2, code, 1.6, part=code)
                    if u.kind == "splitter":  # A side stream, such as a purge, is held by its own valve.
                        k = loop()
                        at = g.valve(sx, y + 22, up=True, tag=f"FV-{k}")
                        tag = g.bubble(sx + 30, y + 22, "FIC", k)
                        g.signal((sx + 24.8, y + 22), at)
                        note(tag, f"Flow of {s.end or s.name}", f"moves FV-{k}")
                    if u.kind in ("drum", "column", "vessel", "compressor"):
                        k = loop()
                        at = g.valve(sx, y + 14, up=True, tag=f"LV-{k}", side=-1)
                        lx, ly = x - w / 2 - 17, MID - h * .22
                        tag = g.bubble(lx, ly, "LIC", k)
                        g.line((lx + 5.2, ly), (x - w / 2, ly), layer="thin")
                        g.signal((lx, ly - 5.2), (lx, at[1]), at)
                        note(tag, f"Liquid level in {u.tag}", f"moves LV-{k}")
                else:
                    y = 226 - 16 * j
                    g.flow((x + 3, top), (x + 3, y), (x + 20, y), part=code)
                    g.flag(x + 20, y, goes(s), s.end or s.name, False, part=s.end or s.name)
                    sheet.text(x + 4.5, y - 14, code, 1.6, part=code)

            # Control, trips and relief, by the kind of equipment.
            if u.kind in ("heater", "cooler"):
                k, bx = loop(), right + 15
                tag = g.bubble(bx, MID + 16, "TIC", k)
                g.line((bx, MID), (bx, MID + 10.8), layer="thin")
                inn, back, what = {"fired": ("Fuel gas", None, "fuel"), "steam": ("LP steam", "Condensate", "steam"), "steam raising": ("BFW", "Steam", "bypass"), "reboiler": ("Solvent", "To stripper", "solvent"), "cooling water": ("CWS", "CWR", "water"), "chilled": ("Refrigerant", "Return", "refrigerant"), "electric": ("Power", None, "power"), "air": ("Air", None, "fan speed")}.get(u.by, ("Utility", None, "utility"))
                g.flow((x - 7, 100), (x - 7, foot + (1.3 if u.by != "fired" else 0)))
                sheet.text(x - 8.2, 98, inn, 1.9, "end")
                if back:
                    g.flow((x + 7, foot + 1.3), (x + 7, 100))
                    sheet.text(x + 8.2, 98, back, 1.9)
                at = g.valve(x - 7, 116, up=True, tag=f"TV-{k}", side=-1)
                g.signal((bx + 5.2, MID + 16), (bx + 9, MID + 16), (bx + 9, 107), (at[0] - 3, 107), (at[0] - 3, at[1]), at)
                note(tag, f"Outlet temperature of {u.tag}", f"moves TV-{k}, the {what} valve")
                ti = g.bubble(left - 14, MID - 16, "TI", loop())
                g.line((left - 14, MID), (left - 14, MID - 10.8), layer="thin")
                note(ti, f"Inlet temperature of {u.tag}")
                if u.by == "steam raising":
                    k = loop()
                    tag = g.bubble(x + 25, 112, "LIC", k)
                    g.line((x + 7, 112), (x + 19.8, 112), layer="thin")
                    note(tag, f"Water level in the steam drum of {u.tag}", "moves the boiler feed water valve")
                    trips.append([f"Low water level in {u.tag}", "Stop the hot gas to the boiler"])
                if u.by == "fired":
                    trips.append([f"Loss of flame or low process flow in {u.tag}", "Close the fuel gas"])
            if u.kind == "reactor":
                for m, (dy, words) in enumerate(((13, "top of the bed"), (-13, "bottom of the bed"))):
                    k = loop()
                    tag = g.bubble(right + 15, MID + dy + (4 if m == 0 else -4), "TI", k)
                    g.line((right, MID + dy + (4 if m == 0 else -4)), (right + 9.8, MID + dy + (4 if m == 0 else -4)), layer="thin")
                    note(tag, f"Temperature at the {words} of {u.tag}")
                k = loop()
                tag = g.bubble(left - 17, MID - 20, "PDI", k)
                g.line((left - 11.8, MID - 20), (left, MID - 20), layer="thin")
                note(tag, f"Pressure drop over {u.tag}")
                k = loop()
                tag = g.bubble(right + 33, MID + 17, "TSHH", k)
                g.line((right + 20.2, MID + 17), (right + 27.8, MID + 17), layer="thin")
                note(tag, f"Very high temperature in {u.tag}", "trips the unit")
                if u.by and abs(u.heat) > 1e-6 and not [s for s in outs if s is not first]:
                    k = loop()
                    inn, back, what = {"fired": ("Fuel gas", None, "fuel"), "steam raising": ("BFW", "Steam", "steam pressure")}.get(u.by, ("Coolant", "Return", "coolant"))
                    g.flow((x - 5, 100), (x - 5, foot + 1))
                    sheet.text(x - 7, 95, inn, 1.9, "middle")
                    if back:
                        g.flow((x + 5, foot + 1), (x + 5, 100))
                        sheet.text(x + 8, 95, back, 1.9, "middle")
                    at = g.valve(x - 5, 113, up=True, tag=f"TV-{k}", side=-1)
                    tag = g.bubble(left - 22, 113, "TIC", k)
                    g.signal((left - 16.8, 113), at)
                    note(tag, f"Bed temperature of {u.tag}", f"moves TV-{k}, the {what} valve")
                feed = meter.get(1) or meter.get(0)
                if feed and u.info.get("fires"):
                    sheet.poly([(feed[1] + 12, feed[2] + 14), (feed[1] + 16, feed[2] + 18), (feed[1] + 20, feed[2] + 14), (feed[1] + 16, feed[2] + 10)], "outline", "rose", part="trip")
                    sheet.text(feed[1] + 16, feed[2] + 12.9, "I", 2.2, "middle", part="trip")
                    g.signal((feed[1] + 12, feed[2] + 14), (feed[1], feed[2] + 14))
                    g.signal((right + 33, MID + 22.2), (right + 33, feed[2] + 14), (feed[1] + 20, feed[2] + 14))
                trips.append([f"Very high temperature in {u.tag} (TSHH-{k})", f"Close FV-{feed[3]}" if feed else "Close the feed"])
            if u.kind in ("drum", "vessel", "column"):
                k = loop()
                tag = g.bubble(right + 15, MID + 16, "PI", k)
                g.line((right, MID + 16), (right + 9.8, MID + 16), layer="thin")
                note(tag, f"Pressure in {u.tag}")
                if u.kind == "drum":
                    trips.append([f"Very high liquid level in {u.tag}", "Stop the machines and units after it"])
            if u.kind == "column":
                k = loop()
                tag = g.bubble(left - 17, MID + 20, "PDI", k)
                g.line((left - 11.8, MID + 20), (left, MID + 20), layer="thin")
                note(tag, f"Pressure drop over {u.tag}, which warns of flooding")
            if u.kind in ("column", "psa"):
                k = loop()
                tag = g.bubble(right + 15, MID - 16, "AI", k)
                g.line((right + 15, MID), (right + 15, MID - 10.8), layer="thin")
                note(tag, f"Analyser on the gas leaving {u.tag}", "alarm when the purity is off")
            if u.kind == "psa":
                k = loop()
                tag = g.bubble(x, foot - 14 if not low else top + 14, "KIC", k)
                g.signal((x, foot - 8.8 if not low else top + 8.8), (x, foot if not low else top))
                note(tag, f"Valve sequence of {u.tag}", "switches the beds")
            if u.kind == "compressor":
                for bx, letters, words in ((left - 14, "PI", "Suction pressure"), (right + 14, "PI", "Discharge pressure"), (right + 27, "TI", "Discharge temperature")):
                    k = loop()
                    tag = g.bubble(bx, MID + 16, letters, k)
                    g.line((bx, MID), (bx, MID + 10.8), layer="thin")
                    note(tag, f"{words} of {u.tag}")
                k = loop()
                g.line((right + 6, MID), (right + 6, MID + 32), (left - 5, MID + 32), (left - 5, MID))
                at = g.valve(x + 5, MID + 32, tag=f"FV-{k}")
                tag = g.bubble(x - 12, MID + 46, "FIC", k)
                g.signal((x - 6.8, MID + 46), (at[0], MID + 46), at)
                note(tag, f"Anti-surge flow of {u.tag}", f"opens FV-{k} to send gas back")
                trips.append([f"High discharge temperature or vibration of {u.tag}", "Stop the motor"])
            if u.kind == "pump":
                k = loop()
                tag = g.bubble(right + 14, MID + 16, "PI", k)
                g.line((right + 14, MID), (right + 14, MID + 10.8), layer="thin")
                note(tag, f"Discharge pressure of {u.tag}")
                sheet.text(x, foot - 7, "A and spare B", 1.7, "middle", part=u.tag)
            if u.kind == "valve":
                k = loop()
                tag = g.bubble(right + 15, MID + 16, "PIC", k)
                g.line((right + 15, MID), (right + 15, MID + 10.8), layer="thin")
                g.signal((right + 9.8, MID + 16), (x, MID + 16), (x, MID + 7.3))
                note(tag, f"Pressure after {u.tag}", f"moves {u.tag}")
            if u.kind == "exchanger":
                k = loop()
                tag = g.bubble(right + 15, MID + 16, "TI", k)
                g.line((right + 15, MID), (right + 15, MID + 10.8), layer="thin")
                note(tag, f"Outlet temperature of the hot side of {u.tag}")
            if u.kind == "furnace":
                k = loop()
                tag = g.bubble(right + 15, MID + 16, "AI", k)
                g.line((right + 15, MID), (right + 15, MID + 10.8), layer="thin")
                note(tag, "Oxygen in the flue gas", "corrects the air flow")
                trips.append([f"Loss of flame in {u.tag}", "Close every fuel valve"])
            if u.kind in ("reactor", "drum", "vessel", "column", "compressor", "pump") and u.size["P"] > 1.5:
                bar = u.size["P"]
                if u.kind in ("compressor", "pump"):
                    tag = g.relief(right + 21, MID, loop(), bar) if u.kind == "pump" else f"PSV-{loop()}"
                else:
                    tag = g.relief(right - 4, top - 2, loop(), bar)
                reliefs.append([tag, u.tag, float(f"{bar:.3g}"), "flare" if u.outs[0].lhv > .01 else "safe place outside"])
        sheet.note("Isolation, bypass, vent and drain valves are left out to keep the drawing clear.")
        sheet.note(f"Line numbers: size, service, number, pipe class. See the line list.")
        kept[f"PID_{n}.dxf"] = sheet.close()
    kept["PID_symbols.dxf"] = legend(title)
    pack = io.BytesIO()
    with zipfile.ZipFile(pack, "w", zipfile.ZIP_DEFLATED) as z:
        for name, data in kept.items():
            z.writestr(name, data)
    uei._keep("PID_drawings_DXF.zip", pack.getvalue())
    num = lambda v: float(f"{v:.4g}")
    uei.table("Line list", ["Line", "Carries", "From", "To", "Size, inch", "Speed, m/s", "Working °C", "Working bar", "Design °C", "Design bar"],
              [[code, s.end or s.name, s.source or "plant limit", s.goes or "plant limit", d, num(s.volume / many / (math.pi / 4 * (d * .0254) ** 2)), round(s.T), num(s.P), round(s.T + 30), num(max(s.P * 1.1, s.P + 2))] for code, s, many, d, _ in lines.values()], tab="equipment")
    uei.table("Instrument list", ["Tag", "Measures", "Does"], instruments, tab="equipment")
    if reliefs:
        uei.table("Relief valves", ["Tag", "Protects", "Set pressure, bar", "Goes to"], reliefs, tab="equipment")
    if trips:
        uei.table("Safety trips", ["When", "What happens"], trips, tab="equipment")
    uei.assume("The P&ID shows the usual control loops, trips and relief valves for each kind of equipment. A hazard study (HAZOP) must confirm them")


def legend(title):
    s = Bigger(f"{title}, P&ID symbols")
    g = Page(s, None)
    s.text(24, 272, "What the symbols mean", 3.6, bold=True)
    g.bubble(34, 250, "TIC", 101); s.text(46, 248.6, "Instrument shown in the control room", 2.4)
    g.bubble(34, 232, "PI", 102, False); s.text(46, 230.6, "Instrument read at the equipment", 2.4)
    g.valve(34, 212, tag="FV-101"); s.text(46, 212, "Control valve", 2.4)
    g.valve(34, 196, control=False); s.text(46, 194.6, "Hand valve", 2.4)
    g.relief(30, 172, 103, 40); s.text(66, 176, "Relief valve and its set pressure", 2.4)
    g.signal((24, 160), (44, 160)); s.text(50, 158.6, "Signal", 2.4)
    g.flow((24, 148), (44, 148)); s.text(50, 146.6, "Pipe", 2.4)
    g.flag(57, 132, "R-101, sheet 2", "Name of the stream", True); s.text(64, 130.6, "Continues on another sheet", 2.4)
    s.poly([(30, 112), (34, 116), (38, 112), (34, 108)], "outline", "rose"); s.text(34, 110.9, "I", 2.2, "middle"); s.text(46, 110.6, "Trip: stops the flow for safety", 2.4)
    s.text(200, 272, "First letters of a tag", 3.6, bold=True)
    for k, (a, b) in enumerate((("F", "flow"), ("P", "pressure"), ("PD", "pressure difference"), ("T", "temperature"), ("L", "level"), ("A", "analysis"), ("K", "time or sequence"), ("FF", "ratio of flows"))):
        s.text(200, 260 - 8 * k, a, 2.4, bold=True); s.text(214, 260 - 8 * k, b, 2.4)
    s.text(290, 272, "Last letters", 3.6, bold=True)
    for k, (a, b) in enumerate((("I", "shows the value"), ("IC", "shows and controls"), ("V", "valve"), ("SHH", "trips when very high"), ("SV", "safety valve"))):
        s.text(290, 260 - 8 * k, a, 2.4, bold=True); s.text(306, 260 - 8 * k, b, 2.4)
    s.text(200, 180, 'Line number, such as 12"-PG-1004-B1', 3.6, bold=True)
    for k, words in enumerate(("12 inch: the pipe size, for a usual speed in the pipe", "PG: what it carries. " + ", ".join(f"{a} {b}" for a, b in list(SERVICES.items())[:5]), ", ".join(f"{a} {b}" for a, b in list(SERVICES.items())[5:8]), ", ".join(f"{a} {b}" for a, b in list(SERVICES.items())[8:11]), "1004: stream 4 of the stream table", "B1: pipe class. A to F: 150, 300, 600, 900, 1500 lb", "1 is carbon steel, 2 is alloy steel above 400 °C, 3 has a heat-proof lining")):
        s.text(200, 168 - 8 * k, words[:92], 2.1)
    return s.close()
