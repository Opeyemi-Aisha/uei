"""What a concrete building shows on the page: results, checks, tables, drawings and the 3D model. See buildings.py."""
import math

import numpy as np
from scipy.ndimage import label

import uei
from buildings import CUTS, KEYS
from concrete import area

SHEAR = "1000."  # CalculiX also counts the slip of short thick pieces. Both methods leave it out here, so that they can be compared.
say = lambda bars: f"{bars[0]} bars of {bars[1]} mm" + (f" in {bars[2]} rows" if bars[2] > 1 else "")
mat = lambda m: f"{m[0]} mm bars every {m[1]} mm"
base_steel = lambda s: mat(s["basic"]) + (f", and {s['extra']} mm bars between them under the heavy columns" if s["extra"] else "")


def _calculix(s):
    """The same frame in CalculiX, as a second method. Both are without the stiff floor plates and with the same twisting stiffness."""
    s._model(tie=False, twist=None)
    s._loads()
    mix = np.array([1, 1, 1, 1, 0, 0, 0], float)
    mine = s.solve(s.F[:, :]) @ mix
    P, p = s.nodes, s.parts
    F = (s.F @ mix).reshape(-1, 6)
    deck = ["*NODE, NSET=NALL"] + [f"{i + 1},{x:.8g},{y:.8g},{z:.8g}" for i, (x, y, z) in enumerate(P)]
    deck.append("*USER ELEMENT,TYPE=U1,NODES=2,INTEGRATION POINTS=2,MAXDOF=6")
    groups, tail = {}, ["*MATERIAL, NAME=CONCRETE", "*ELASTIC", f"{s.b.E * 1000:.6g}, 0.2"]
    for i, rod in enumerate(s.rods):
        groups.setdefault((round(p["A"][i], 9), round(p["Iy"][i], 12), round(p["Iz"][i], 12), tuple(np.round(p["ez"][i], 6))), []).append((i + 1, rod))
    for j, ((A, Iy, Iz, axis), rows) in enumerate(groups.items(), 1):
        deck += [f"*ELEMENT, TYPE=U1, ELSET=G{j}"] + [f"{i},{r[0] + 1},{r[1] + 1}" for i, r in rows]
        tail += [f"*BEAM SECTION, ELSET=G{j}, MATERIAL=CONCRETE, SECTION=GENERAL", f"{A:.8g},{Iy:.8g},0.,{Iz:.8g},{SHEAR}", ",".join(f"{v:.6g}" for v in axis)]
    deck += tail + ["*BOUNDARY"] + [f"{i + 1},1,6" for i in np.nonzero(s.ground)[0]] + ["*STEP", "*STATIC", "*CLOAD"]
    deck += [f"{i + 1},{d + 1},{F[i, d] * 1000:.8g}" for i in range(len(P)) for d in range(6) if abs(F[i, d]) > 1e-9 and not s.ground[i]]
    deck += ["*NODE PRINT, NSET=NALL", "U", "*NODE FILE", "U", "*END STEP", ""]
    found = np.zeros((len(P), 3))
    for line in uei.calculix("\n".join(deck), name="building").dat.splitlines():
        cells = line.split()
        if len(cells) >= 4 and cells[0].isdigit():
            found[int(cells[0]) - 1] = [float(v) for v in cells[1:4]]
    mine = mine.reshape(-1, 6)[:, :3]
    top = float(np.abs(found).max())
    apart = float(np.abs(mine - found).max() / top)
    s._analyse()  # Back to the building itself.
    return apart, top


def report(b, s):
    kN, f = float, s.found
    worst_beam = max(s.beams, key=lambda g: s.beams[g]["use"])
    uei.result("Concrete", s.concrete(), "m³")
    uei.result("Reinforcing steel", s.steel_mass(), "t")
    uei.result("Slab thickness", s.slab, "mm")
    for g, r in s.beams.items():
        uei.result(s.NAMES[g], f"{r['w']:.0f} × {r['h']:.0f} mm")
    for near, p in s.pillars.items():
        uei.result("Columns beside the open space" if near else "Columns", f"{p['c']:.0f} × {p['c']:.0f} mm")
    if f:
        uei.result("Foundation", f"Raft {f['t']:.0f} mm thick" if f["kind"] == "raft" else f"Separate footings up to {max(p['B'] for p in f['pads'].values()):.1f} m wide")
        uei.result("Largest pressure on the soil", kN(f["press"]), "kPa")
    if b.zones:
        uei.result("Clear height in the open space", s.clear_open(), "m")
    if b.wind:
        uei.result("Movement of the top in the wind", s.top_move, "mm")

    # Checks. Every part has its own.
    q = s.slabs
    uei.check("Slabs are strong enough", bool(q["Mtop"] <= q["MRtop"] and q["Mlow"] <= q["MRlow"] and q["V"] <= q["VR"]), f"Over the beams {q['Mtop']:.1f} of {q['MRtop']:.1f} kNm/m, in the middle {q['Mlow']:.1f} of {q['MRlow']:.1f} kNm/m, shear {q['V']:.0f} of {q['VR']:.0f} kN/m")
    uei.check("Slabs are stiff enough", bool(q["slim"] <= q["limit"]), f"Span over depth is {q['slim']:.1f}, and {q['limit']:.1f} is allowed (EN 1992-1-1, 7.4.2)")
    for g, r in s.beams.items():
        uei.check(f"{s.NAMES[g]} are strong enough", bool(r["use"] <= 1 and not r["why"]), f"Middle {r['bottom']['M']:.0f} of {r['bottom']['MR']:.0f} kNm, over the columns {r['top']['M']:.0f} of {r['top']['MR']:.0f} kNm, shear {r['V']:.0f} of {r['VR']:.0f} kN" + (f". But {r['why']}" if r["why"] else ""))
    sag = max(s.beams, key=lambda g: s.beams[g]["sagging"] / s.beams[g]["sag_limit"])
    r = s.beams[sag]
    uei.check("Beams do not sag too much after years", bool(r["sagging"] <= r["sag_limit"]), f"{s.NAMES[sag]}: {r['sagging']:.1f} mm with cracks and creep, limit {r['sag_limit']:.1f} mm for a span of {r['span']:.1f} m")
    crack = max(s.beams, key=lambda g: s.beams[g]["crack"])
    uei.check("Cracks in the beams stay thin", bool(s.beams[crack]["crack"] <= .3), f"At most {s.beams[crack]['crack']:.2f} mm, limit 0.30 mm ({s.NAMES[crack].lower()})")
    for near, p in s.pillars.items():
        uei.check(("Columns beside the open space" if near else "Columns") + " are strong enough", bool(p["use"] <= 1), f"The hardest one works at {p['use']:.0%} with {p['N']:.0f} kN and {p['My']:.0f} and {p['Mz']:.0f} kNm about its two axes. The most heavily loaded one carries {p['most']:.0f} of {p['NR']:.0f} kN")
    if s.stair:
        t = s.stair
        uei.check("Stairs are strong and stiff enough", bool(t["M"] <= t["MR"] and t["V"] <= t["VR"] and t["slim"] <= t["limit"] * 1.001), f"{t['M']:.1f} of {t['MR']:.1f} kNm/m, span over depth {t['slim']:.1f} of {t['limit']:.1f}")
        uei.check("Stairs fit in their place", bool(t["fits"]), f"Two flights {t['width']:.2f} m wide with {t['steps']} steps of {t['rise']:.0f} mm and {t['going']:.0f} mm, landings {t['landing']:.2f} m")
    if b.zones:
        uei.check("Open space is high enough", bool(s.clear_open() >= b.open_headroom - 1e-6), f"{s.clear_open():.2f} m under the deepest beam, at least {b.open_headroom:.2f} m is wanted")
    uei.check("Headroom under the other beams", bool(s.clear_usual() >= b.headroom - 1e-6), f"{s.clear_usual():.2f} m, at least {b.headroom:.2f} m")
    if b.wind:
        share = max(s.top_move / s.top_limit, s.storey_move * b.sway_limit)
        uei.check("Building moves little enough in the wind", bool(share <= 1), f"{s.top_move:.1f} mm at the top, limit {s.top_limit:.1f} mm. The worst storey moves 1/{1 / max(s.storey_move, 1e-9):.0f} of its height, limit 1/{b.sway_limit:.0f}")
    uei.check("Building is stable as a whole", bool(s.theta <= .25), f"Its own movement adds {1 / (1 - min(s.theta, .99)) - 1:.1%} to the sideways effects, which is included. Above 33% it would have to be stiffer")
    if f:
        uei.check("Soil can carry the building", bool(f["press"] <= b.soil), f"{f['press']:.0f} kPa at the worst point with the wind, limit {b.soil:.0f} kPa")
        uei.check("Foundation is strong enough in bending", bool(f["bend"] <= 1), f"{f['bend']:.0%} of its strength at the worst place, with soft and with stiff soil")
        uei.check("Columns do not punch through the foundation", bool(f["punch"] <= 1 and f.get("shear", 0) <= 1), f"{f['punch']:.0%} of its strength at the worst column")
        if b.water is not None:
            lift = max(0.0, f["deep"] - b.water) * 9.81
            dead = sum(float(v[2, 0]) for v in s.base.values()) * .9
            size = f["A"] if f["kind"] == "raft" else 0
            uei.check("Groundwater cannot lift the building", bool(dead >= lift * size * 1.0), f"The water stands at {b.water:.1f} m, below the underside at {f['deep']:.1f} m, so it does not push up" if lift * size <= 0 else f"The underside is {f['deep']:.1f} m deep and the water stands at {b.water:.1f} m, so it pushes up with {lift * size:.0f} kN against {dead:.0f} kN of weight")
    down, up = -float(s.F[2::6].sum(axis=0)[:3].sum()), sum(float(v[2, :3].sum()) for v in s.base.values())
    around = lambda k: sum(r["L"] * (b.facade * (b.hs[k] - s.h[r["group"]] / 1000) if k < s.n else b.facade) for r in s.runs if r["k"] == k and r["c"] in (0, (s.ny if r["axis"] == 0 else s.nx) - 1))
    plan = b.xs[-1] * b.ys[-1]
    own = float(25 * sum(v for k, v in s.volumes().items() if k not in ("Stairs", "Foundation")) + plan * (b.finishes * s.n + b.partitions * (s.n - 1)) + sum(around(k) for k in range(1, s.n + 1)))
    live = float(sum(s.imposed(i, j, k) * lx * ly for k in range(1, s.n + 1) for i, j, lx, ly in s.panels()))
    by_hand = own + live
    uei.check("All loads reach the ground", bool(abs(up - by_hand) < 2e-3 * by_hand), f"The columns bring down {up:.0f} kN, and the loads added up by hand are {by_hand:.0f} kN")
    apart, top = _calculix(s)
    uei.check("CalculiX agrees with the design calculation", bool(apart < .01), f"The movements of the whole frame under all loads differ by at most {apart:.2%} of the largest, {top * 1000:.1f} mm")

    # The calculation, step by step.
    last = s.n
    uei.step("Permanent load on a floor", "slab × 25 + finishes + walls", s.dead(1) if last > 1 else s.dead(last), "kPa")
    uei.step("Permanent load on the roof", "slab × 25 + finishes", s.dead(last), "kPa")
    uei.step("Largest design load on a slab", "1.35 permanent + 1.5 imposed", q["w"], "kPa")
    uei.step("Permanent load of the building above the foundation", "added up floor by floor", own, "kN")
    uei.step("Imposed load of the building", "added up floor by floor", live, "kN")
    if b.wind:
        uei.step("Wind pressure at the top", "(1 + 7 Iv) ½ ρ vm², EN 1991-1-4, open country" if b.wind_is == "basic" else "0.613 v² with the gust speed", s.qp, "kPa")
        uei.step("Wind on the long side", "1.3 × pressure × area", float(max(s.wind_force.sum(axis=1))), "kN")
    uei.step("Slab moment in the middle", "coefficient × w × lx²", q["Mlow"], "kNm/m")
    for g, r in s.beams.items():
        uei.step(f"{s.NAMES[g]}: largest moment in the middle", "3D frame, worst combination", r["bottom"]["M"], "kNm")
        uei.step(f"{s.NAMES[g]}: largest moment over a column", "3D frame, at the face of the column", r["top"]["M"], "kNm")
        uei.step(f"{s.NAMES[g]}: largest shear", "3D frame", r["V"], "kN")
    for near, p in s.pillars.items():
        uei.step(f"Largest load in {'columns beside the open space' if near else 'the columns'}", "3D frame, 1.35 permanent + 1.5 imposed", p["most"], "kN")
    if f and f["kind"] == "raft":
        uei.step("Mean pressure below the raft", "(building + raft + ground floor) / area", kN(f["mean"]), "kPa")
        uei.step("Largest moment in the raft", "plate on springs, soft and stiff soil", max(v["M"] for v in f["steel_of"].values()), "kNm/m")
        uei.step("Punching stress at the worst column", "β V / (u1 d)", kN(f["worst"]["stress"]), "MPa")
        uei.step("Punching strength", "EN 1992-1-1, 6.4.4", kN(f["worst"]["limit"]), "MPa")
        uei.step("Settlement under everyday load, first estimate", "soil springs that give 25 mm at the safe pressure", float(f["moves"].max() * 1000), "mm")

    # Tables.
    rows = []
    for g, r in s.beams.items():
        k, legs, step = r["links"]
        rows.append([s.NAMES[g], f"{r['w']:.0f} × {r['h']:.0f}", r["L"], say(r["bottom"]["bars"]), say(r["top"]["bars"]), f"{k} mm, {legs} legs, every {step} mm", float(r["use"]) * 100])
    uei.table("Beams", ["Beam", "Size, mm", "Longest, m", "Bottom steel", "Top steel over the columns", "Links", "Used, %"], rows)
    uei.table("Columns", ["Columns", "Number of pieces", "Size, mm", "Bars", "Ties", "Largest load, kN", "Used, %"], [["Beside the open space" if near else "Ordinary", p["number"], f"{p['c']:.0f} × {p['c']:.0f}", f"{p['count']} bars of {p['bar']} mm", f"{p['ties'][0]} mm every {p['ties'][1]} mm, closer at the ends", p["most"], p["use"] * 100] for near, p in s.pillars.items()])
    rows = [["Slabs, bottom, short way", f"{s.slab:.0f}", mat(q["low"])], ["Slabs, bottom, long way", f"{s.slab:.0f}", mat(q["other"])], ["Slabs, top, over the beams", f"{s.slab:.0f}", mat(q["top"])]]
    if s.stair:
        rows.append(["Stairs, bottom, along the flight", f"{s.stair['t']:.0f}", mat(s.stair["bars"])])
    if f and f["kind"] == "raft":
        rows += [[f"Raft, {side}, along {'the length' if way == 'x' else 'the width'}", f"{f['t']:.0f}", base_steel(v)] for (way, side), v in f["steel_of"].items()]
    elif f:
        kinds = {}
        for p in f["pads"].values():
            kinds.setdefault((round(p["B"], 1), p["t"], p["bars"]), []).append(p)
        rows += [[f"Footings {B:.1f} × {B:.1f} m, {len(v)} of them, both ways", f"{t:.0f}", mat(bars)] for (B, t, bars), v in sorted(kinds.items())]
    uei.table("Slabs, stairs and foundation", ["Part", "Thickness, mm", "Steel"], rows)
    vol, kg = s.volumes(), s.masses()
    uei.table("Quantities", ["Part", "Concrete, m³", "Steel, t", "Steel, kg/m³"], [[k, float(v), float(kg[k]) / 1000, float(kg[k] / v)] for k, v in vol.items()] + [["Total", s.concrete(), s.steel_mass(), s.steel_mass() * 1000 / s.concrete()]])
    if b.zones and len(b.compared) > 1:
        uei.table("Ways to carry the floors above the open space", ["Way", "Beam depth, mm", "Clear height, m", "Concrete above the foundation, m³", "Steel, t", "Outcome"], [["-" if v is None else float(v) if not isinstance(v, str) else v for v in r] for r in b.compared])
    uei.assume(f"Eurocode 2 with concrete of {b.fck} MPa (cylinder) and steel of {b.fyk} MPa, {b.cover:.0f} mm cover to the links, {b.fire} minutes of fire resistance")
    uei.assume("Frame in 3D with cracked stiffness (half for beams, 0.7 for columns), fixed at the foundation, every floor stiff in its own plane. Imposed load on all bays and on alternate bays, wind and leaning in both directions, and the extra effect of the movement")
    uei.assume("Beams run along every grid line, and the slabs rest on them on four sides")
    if b.wind:
        uei.assume("The wind speed is the 10 minute mean in open country, as Eurocode 1 uses it. A speed given as a gust of 3 seconds, as in many older codes, gives a much lower load" if b.wind_is == "basic" else "The wind speed is the gust speed at the building")
    if f:
        uei.assume("The safe pressure already includes the safety of the soil. Settlement, soft layers deeper down and the depth of the groundwater in the wet season must come from a soil investigation")
    uei.assume("Earthquakes, retaining walls, the roof covering and the details of joints and laps are not included")


def _grid(v, b, s, dims=True, out=0.0):
    """Grid lines with their names, and the distances between them."""
    X, Y, sheet = b.xs, b.ys, v.sheet
    far = 9 / v.scale + out
    for i, x in enumerate(X):
        v.line(x, -far, x, Y[-1] + out + 1.5 / v.scale, layer="center")
        a = v.at(x, -far)
        sheet.circle(a[0], a[1] - 3.6, 3.6, layer="thin")
        sheet.text(a[0], a[1] - 5, str(i + 1), 2.3, "middle")
    for j, y in enumerate(Y):
        v.line(-far, y, X[-1] + out + 1.5 / v.scale, y, layer="center")
        a = v.at(-far, y)
        sheet.circle(a[0] - 3.6, a[1], 3.6, layer="thin")
        sheet.text(a[0] - 3.6, a[1] - 1.4, "ABCDEFGHJKLMNPQRSTUVWXYZ"[j % 24], 2.3, "middle")
    if dims:
        for at, name, place in ((X, "Column spacing along the length", lambda p, q: ((p, Y[-1] + out), (q, Y[-1] + out), 5)), (Y, "Column spacing across", lambda p, q: ((X[-1] + out, p), (X[-1] + out, q), -6))):
            for e, (p, q) in enumerate(zip(at, at[1:])):
                if name in b.names:
                    kind = ["first", "second", "third", "fourth", "fifth", "sixth"]
                    which = b.names[name][e]
                    input_ = KEYS.get(f"{name}, {kind[which]} size" if which < 6 else f"{name}, size {which + 1}")
                else:
                    input_ = KEYS.get(name)
                v.dim(*place(p, q), f"{q - p:.2f} m", input=input_)


def _columns(v, b, s, storey):
    for (i, j, k) in s.posts:
        if k == storey:
            c = s.size_of(i, j) / 1000
            v.rect(b.xs[i] - c / 2, b.ys[j] - c / 2, c, c, layer="steel", fill="ink", part="Columns beside the open space" if s.near[i, j] else "Columns")


def _stairs(v, b, s):
    if not s.stair:
        return
    i0, i1, j0, j1 = b.well
    x0, x1, y0, y1 = b.xs[i0], b.xs[i1], b.ys[j0], b.ys[j1]
    along = (x1 - x0) >= (y1 - y0)
    t, n = s.stair, s.stair["steps"] // 2
    for k in range(n):
        at = t["landing"] + k * t["going"] / 1000
        for a, c in (((0.0, t["width"])), ((y1 - y0 if along else x1 - x0) - t["width"], (y1 - y0 if along else x1 - x0))):
            v.line(*((x0 + at, y0 + a, x0 + at, y0 + c) if along else (x0 + a, y0 + at, x0 + c, y0 + at)), layer="thin", part="Stairs")
    v.rect(x0, y0, x1 - x0, y1 - y0, layer="thin", part="Stairs")


def _boxes(b, top=282, low=42):
    """Two views on a sheet: above each other for a long building, otherwise beside each other."""
    if b.xs[-1] > 1.15 * b.ys[-1]:
        mid = (top + low) / 2
        return (16, mid + 2, 404, top), (16, low, 404, mid - 2)
    return (16, low, 208, top), (212, low, 404, top)


def drawing(b, s):
    X, Y, f = b.xs, b.ys, s.found
    pad = .17 * max(X[-1] * .5, Y[-1])
    window = (-pad, -pad, X[-1] + pad * .8, Y[-1] + pad)
    # Plans.
    sheet = uei.sheet("Floor plans")
    first, second = _boxes(b)
    v = sheet.view("Ground floor", window, first)
    _grid(v, b, s, out=max(s.c.values()) / 2000)
    v.rect(0, 0, X[-1], Y[-1], layer="thin", part="Outside walls")
    _columns(v, b, s, 0)
    _stairs(v, b, s)
    for z in b.zones:
        if z[0] == 0:
            v.text((X[z[1]] + X[z[2]]) / 2, (Y[z[3]] + Y[z[4]]) / 2, "Open space without columns", size=2.3, anchor="middle")
            v.text((X[z[1]] + X[z[2]]) / 2, (Y[z[3]] + Y[z[4]]) / 2, f"{X[z[2]] - X[z[1]]:.1f} × {Y[z[4]] - Y[z[3]]:.1f} m, {s.clear_open():.2f} m high", size=2, anchor="middle", dy=-5)
    v = sheet.view("Beams and slab of the first floor" if s.n > 1 else "Beams and slab of the roof", window, second)
    _grid(v, b, s, out=max(s.c.values()) / 2000)
    named = set()
    v.rect(0, 0, X[-1], Y[-1], layer="outline", part="Slab")
    for r in sorted((r for r in s.runs if r["k"] == 1), key=lambda r: -r["L"]):
        w = s.w[r["group"]] / 1000
        at = X if r["axis"] == 0 else Y
        c = (Y if r["axis"] == 0 else X)[r["c"]]
        p, q = at[r["from"]], at[r["to"]]
        v.rect(*((p, c - w / 2, q - p, w) if r["axis"] == 0 else (c - w / 2, p, w, q - p)), layer="thin", part=s.NAMES[r["group"]])
        edge = r["c"] in (0, len(Y if r["axis"] == 0 else X) - 1)
        if r["group"] not in named and not (edge and any(o["group"] == r["group"] and o["k"] == 1 and o["c"] not in (0, len(Y if o["axis"] == 0 else X) - 1) for o in s.runs)):
            named.add(r["group"])
            e = max(range(r["from"], r["to"]), key=lambda e: round(at[e + 1] - at[e], 3))
            m = (at[e] + at[e + 1]) / 2
            words = f"{s.TAGS[r['group']]}, {s.w[r['group']]:.0f} × {s.h[r['group']]:.0f}"
            size = KEYS.get("Depth of the beams over the open space" if r["group"].startswith("main") else "Beam depth" if r["group"] in "xy" else "")
            if r["axis"] == 0:
                v.text(m, c + w / 2, words, size=2, dy=1.4, anchor="middle", input=size, part=s.NAMES[r["group"]])
            else:
                v.text(c - w / 2, m, words, size=2, dx=-1.4, anchor="middle", turn=90, input=size, part=s.NAMES[r["group"]])
    _columns(v, b, s, 0)
    i = len(X) - 2 if not (b.well and b.well[1] == len(X) - 1) else max(len(X) - 3, 0)
    v.text((X[i] + X[i + 1]) / 2, (Y[0] + Y[1]) / 2, f"Slab {s.slab:.0f} mm", size=2, anchor="middle", input=KEYS.get("Slab thickness"), part="Slab")
    for g in s.groups:
        sheet.note(f"{s.TAGS[g]}: {s.NAMES[g].lower()}, width × depth in mm")
    sheet.done("floor_plans")

    # A section through the open space, or through the middle.
    if b.zones:
        z = b.zones[0]
        axis = s.main if s.main is not None else 0
        line = (z[3] + 1 if axis == 0 else z[1] + 1)
    else:
        axis, line = 0, len(Y) // 2
    at, n = (X, len(X)) if axis == 0 else (Y, len(Y))
    H, deep = b.zs[-1], (f["deep"] if f else .8)
    sheet = uei.sheet("Section through the building")
    side = .13 * max(at[-1], H * 1.4)
    v = sheet.view(f"Section along grid line {(line + 1) if axis else 'ABCDEFGHJKLMNPQRSTUVWXYZ'[line % 24]}", (-side, -deep - .12 * H, at[-1] + side, H + .1 * H), (16, 32, 404, 284))
    if f and f["kind"] == "raft":
        v.rect(-f["out"], -deep, at[-1] + 2 * f["out"], f["t"] / 1000, layer="steel", part="Raft")
    v.line(-side * .8, 0, at[-1] + side * .8, 0, layer="thin")
    for e in range(n):
        for k in range(s.n):
            i, j = (e, line) if axis == 0 else (line, e)
            if s.col[i, j, k]:
                c = s.size_of(i, j) / 1000
                low = -deep + (f["pads"][i, j]["t"] if f["kind"] == "pads" else f["t"]) / 1000 if k == 0 and f else b.zs[k]
                v.rect(at[e] - c / 2, low, c, b.zs[k + 1] - s.slab / 1000 - low, layer="steel", part="Columns")
                if k == 0 and f and f["kind"] == "pads":
                    p = f["pads"][i, j]
                    v.rect(at[e] - p["B"] / 2, -deep, p["B"], p["t"] / 1000, layer="steel", part="Footings")
    for r in s.runs:
        if r["axis"] == axis and r["c"] == line:
            h, top = s.h[r["group"]] / 1000, b.zs[r["k"]]
            ends = [s.size_of(*((e, line) if axis == 0 else (line, e))) / 2000 if s.col[(e, line, r["k"] - 1) if axis == 0 else (line, e, r["k"] - 1)] else 0 for e in (r["from"], r["to"])]
            v.rect(at[r["from"]] + ends[0], top - h, r["L"] - sum(ends), h - s.slab / 1000, layer="steel", part=s.NAMES[r["group"]])
    for k in range(1, s.n + 1):
        ends = [s.size_of(*((e, line) if axis == 0 else (line, e))) / 2000 for e in (0, n - 1)]
        v.rect(-ends[0], b.zs[k] - s.slab / 1000, at[-1] + sum(ends), s.slab / 1000, layer="steel", part="Slabs")
        key = KEYS.get("Storey height") or KEYS.get(f"Storey height, {['first', 'second', 'third', 'fourth', 'fifth', 'sixth'][min(b.names.get('Storey height', [0] * 99)[k - 1], 5)]} size")
        v.dim((at[-1], b.zs[k - 1]), (at[-1], b.zs[k]), -14, f"{b.hs[k - 1]:.2f} m", input=key)
        v.text(0, b.zs[k], f"+{b.zs[k]:.2f}", dx=-5, dy=-1.2, size=2.3, anchor="end")
    v.text(0, 0, "0.00", dx=-5, dy=-1.2, size=2.3, anchor="end")
    for e in range(n - 1):
        v.dim((at[e], H), (at[e + 1], H), 6, f"{at[e + 1] - at[e]:.2f} m")
    for z in b.zones:
        lo, hi = (z[1], z[2]) if axis == 0 else (z[3], z[4])
        a, c = (z[3], z[4]) if axis == 0 else (z[1], z[2])
        if a < line < c:
            h = max(s.h[r["group"]] for r in s.runs if r["k"] == z[0] + 1 and r["axis"] == axis and r["c"] == line and r["long"]) / 1000
            x = at[lo] + .3 * (at[hi] - at[lo])
            v.dim((x, b.zs[z[0]]), (x, b.zs[z[0] + 1] - h), -1, f"Clear {b.hs[z[0]] - h:.2f} m")
    if f:
        first = f["pads"][(0, line) if axis == 0 else (line, 0)] if f["kind"] == "pads" else {"B": 2 * f["out"], "t": f["t"]}
        v.dim((at[0] - first["B"] / 2, -deep), (at[0] - first["B"] / 2, -deep + first["t"] / 1000), 5, f"{first['t']:.0f}", input=KEYS.get("Foundation thickness"))
        v.text(at[-1] / 2, -deep, "Raft" if f["kind"] == "raft" else "Footings", dy=-5, size=2.3, anchor="middle")
    if b.water is not None and b.water < deep + .1 * H:
        v.line(-side * .8, -b.water, at[-1] + side * .8, -b.water, layer="hidden")
        v.text(at[-1] + side * .8, -b.water, "Groundwater", dy=-4.4, size=2, anchor="end")
    sheet.done("section")

    if f:
        sheet = uei.sheet("Foundation plan")
        out = f["out"] if f["kind"] == "raft" else max(p["B"] for p in f["pads"].values()) / 2
        more = .12 * max(X[-1], Y[-1])
        v = sheet.view("Raft" if f["kind"] == "raft" else "Footings", (-out - more, -out - more, X[-1] + out + more * .8, Y[-1] + out + more * .6), (16, 44, 404, 282))
        _grid(v, b, s, out=out)
        if f["kind"] == "raft":
            v.rect(-out, -out, X[-1] + 2 * out, Y[-1] + 2 * out, layer="steel", part="Raft")
            v.dim((-out, -out), (0, -out), -6.5, f"{out:.2f} m")
            names, q = {"x": "along the length", "y": "across"}, f["steel_of"]
            for side in ("bottom", "top"):
                sheet.note(f"Everywhere at the {side}: {mat(q['x', side]['basic'])}" + (" both ways" if q["x", side]["basic"] == q["y", side]["basic"] else f" along the length, {mat(q['y', side]['basic'])} across"))
            more = [(way, side) for (way, side), w in q.items() if w["extra"]]
            for (way, side), tag in zip(more, "abcd"):
                sheet.note(f"{tag}: {q[way, side]['extra']} mm bars every {q[way, side]['basic'][1]} mm more at the {side}, {names[way]}")
                spots, count = label(q[way, side]["where"])
                for n in range(1, min(count, 40) + 1):
                    e, g = np.nonzero(spots == n)
                    box = f["X"][e.min()], f["Y"][g.min()], f["X"][e.max() + 1], f["Y"][g.max() + 1]
                    v.rect(box[0], box[1], box[2] - box[0], box[3] - box[1], layer="hidden", part=f"More bars, {tag}")
                    v.text(*((box[0], box[3]) if side == "bottom" else (box[2], box[1])), tag, size=2, dx=1 if side == "bottom" else -3.4, dy=-4 if side == "bottom" else 1)
        else:
            seen = {}
            for (i, j), p in f["pads"].items():
                v.rect(X[i] - p["B"] / 2, Y[j] - p["B"] / 2, p["B"], p["B"], layer="steel", part="Footings")
                seen.setdefault((round(p["B"], 1), p["t"], p["bars"]), len(seen) + 1)
                v.text(X[i] + p["B"] / 2, Y[j] + p["B"] / 2, f"F{seen[round(p['B'], 1), p['t'], p['bars']]}", dx=1, dy=-5, size=2)
            for (B, t, bars), q in list(seen.items())[:5]:
                sheet.note(f"F{q}: {B:.1f} × {B:.1f} m, {t:.0f} mm thick, {mat(bars)} both ways")
        _columns(v, b, s, 0)
        sheet.done("foundation")
    _details(b, s)


def _details(b, s):
    """Cross sections with every bar."""
    cells = [("beam", g) for g in s.groups] + [("column", k) for k in s.pillars] + [("slab", 0)] + ([("stairs", 0)] if s.stair else []) + ([("raft", 0)] if s.found else [])
    per = 5
    for page in range(0, len(cells), 2 * per):
        part = cells[page:page + 2 * per]
        rows, across = (1 if len(part) <= 3 else 2), per if len(part) > 6 else max(2, math.ceil(len(part) / (1 if len(part) <= 3 else 2)))
        sheet = uei.sheet("Reinforcement" + (f", sheet {page // (2 * per) + 1}" if len(cells) > 2 * per else ""))
        W, T = 392 / across, 250 / rows
        for n, (kind, which) in enumerate(part):
            x0, y1 = 14 + (n % across) * W, 284 - (n // across) * T
            box = (x0, y1 - T + 34, x0 + W - 2, y1 - 2)
            lines = []
            if kind == "beam":
                r, name = s.beams[which], f"{s.TAGS[which]}, {s.NAMES[which].lower()}"
                w, h = r["w"], r["h"]
                v = sheet.view("", (-.35 * max(w, h * .6), -.18 * h, w + .25 * max(w, h * .6), 1.12 * h), box)
                v.rect(0, 0, w, h, layer="steel", part=s.NAMES[which])
                c, k = b.cover, r["links"][0]
                v.rect(c, c, w - 2 * c, h - 2 * c, layer="outline", part="Links")
                for side in ("bottom", "top"):
                    _put(v, r[side]["bars"], w, h, c + k, side == "top")
                v.dim((0, 0), (w, 0), -5, f"{w:.0f}", input=KEYS.get("Beam width") if which in "xy" else None)
                v.dim((0, 0), (0, h), 5, f"{h:.0f}", input=KEYS.get("Depth of the beams over the open space" if which.startswith("main") else "Beam depth" if which in "xy" else ""))
                lines = [f"Top, over columns: {r['top']['bars'][0]} × {r['top']['bars'][1]} mm", f"Bottom: {r['bottom']['bars'][0]} × {r['bottom']['bars'][1]} mm", f"Links: {k} mm, {r['links'][1]} legs, every {r['links'][2]}"]
            elif kind == "column":
                p, name = s.pillars[which], "Columns beside the open space" if which else "Columns"
                c, edge = p["c"], b.cover + p["ties"][0]
                v = sheet.view("", (-.3 * c, -.2 * c, 1.2 * c, 1.15 * c), box)
                v.rect(0, 0, c, c, layer="steel", part=name)
                v.rect(b.cover, b.cover, c - 2 * b.cover, c - 2 * b.cover, layer="outline", part="Ties")
                side = p["count"] // 4 + 1
                place = np.linspace(edge + p["bar"] / 2, c - edge - p["bar"] / 2, side)
                for a in place:
                    for q in place:
                        if a in (place[0], place[-1]) or q in (place[0], place[-1]):
                            v.circle(a, q, p["bar"] / 2, layer="steel", fill="ink", part="Bars")
                v.dim((0, 0), (c, 0), -5, f"{c:.0f}", input=KEYS.get("Column size"))
                v.dim((0, 0), (0, c), 5, f"{c:.0f}", input=KEYS.get("Column size"))
                lines = [f"{p['count']} × {p['bar']} mm", f"Ties: {p['ties'][0]} mm every {p['ties'][1]}", "Closer at both ends"]
            elif kind in ("slab", "raft"):
                if kind == "slab":
                    name, h, top, low, other, cover = "Slab over a beam", s.slab, s.slabs["top"], s.slabs["low"], s.slabs["other"], s.slab - s.slabs["d"] - 6
                    lines = [f"Top, over beams: {top[0]} mm every {top[1]}", f"Bottom, short way: {low[0]} mm every {low[1]}", f"Bottom, long way: {other[0]} mm every {other[1]}"]
                    key = KEYS.get("Slab thickness")
                else:
                    f = s.found
                    h, key = f["t"], KEYS.get("Foundation thickness")
                    if f["kind"] == "raft":
                        name, low, top, cover = "Raft", f["steel_of"]["x", "bottom"]["basic"], f["steel_of"]["x", "top"]["basic"], 50
                    else:
                        name, cover = "Footing", 50
                        low = max((p["bars"] for p in f["pads"].values()), key=lambda m: m[2])
                        top = None
                    other = low
                    lines = ([f"Top, both ways: {top[0]} mm every {top[1]}"] if top else []) + [f"Bottom, both ways: {low[0]} mm every {low[1]}", "More under heavy columns" if f["kind"] == "raft" and any(v["extra"] for v in f["steel_of"].values()) else ""]
                L = 1000
                v = sheet.view("", (-.3 * L, -.35 * L, 1.12 * L, max(h, 500) + .1 * L), box)
                v.rect(0, 0, L, h, layer="steel", part=name)
                v.line(30, cover + low[0] / 2, L - 30, cover + low[0] / 2, layer="steel", part="Bottom steel")
                for a in np.arange(other[1] / 2, L, other[1]):
                    v.circle(a, cover + low[0] + other[0] / 2, other[0] / 2, layer="steel", fill="ink", part="Bottom steel")
                if top:
                    v.line(30, h - cover - top[0] / 2, L - 30, h - cover - top[0] / 2, layer="steel", part="Top steel")
                    for a in np.arange(top[1] / 2, L, top[1]):
                        v.circle(a, h - cover - 1.5 * top[0], top[0] / 2, layer="steel", fill="ink", part="Top steel")
                v.dim((0, 0), (0, h), 5, f"{h:.0f}", input=key)
                v.dim((0, 0), (L, 0), -5, "1 m strip")
            else:
                t, name = s.stair, "Stairs"
                n_, g, q = t["steps"] // 2, t["going"] / 1000, t["rise"] / 1000
                land, thick = t["landing"], t["t"] / 1000
                L, high = t["span"], n_ * q
                v = sheet.view("", (-.1 * L, -.22 * L, 1.06 * L, high + .12 * L), box)
                pts = [(0, 0), (land, 0)]
                for e in range(n_):
                    pts += [(land + e * g, (e + 1) * q), (land + min(e + 1, n_ - 1) * g, (e + 1) * q)]
                slope = math.atan2(q, g)
                drop = thick / math.cos(slope)
                end = land + (n_ - 1) * g
                turn = (thick - drop) / math.tan(slope) if slope else 0
                pts += [(L, high), (L, high - thick), (end + turn + g, high - thick), (land + turn + g, -thick), (0, -thick)]
                v.poly(pts, layer="steel", part="Stairs")
                v.dim((0, -thick), (L, -thick), -5, f"{L:.2f} m")
                v.dim((land, 0), (0, 0), -5, f"{land:.2f} m")
                lines = [f"{t['steps']} steps of {t['rise']:.0f} × {t['going']:.0f} mm a floor", f"Slab {t['t']:.0f} mm, flights {t['width']:.2f} m wide", f"Bottom: {t['bars'][0]} mm every {t['bars'][1]}"]
            low = y1 - T + 28
            size = min(2.5, (W - 6) / 1.02 / max(len(name), 1)) if len(name) * 2.55 > W - 6 else 2.5
            sheet.text(x0 + W / 2, low, name[0].upper() + name[1:], max(1.7, size), "middle", bold=True)
            for e, words in enumerate(w for w in lines if w):
                sheet.text(x0 + W / 2, low - 5.6 - 5.2 * e, words, 1.9 if len(words) * 1.95 < W else 1.6, "middle")
        sheet.note(f"Sizes in mm. Cover to the links {b.cover:.0f} mm")
        sheet.done(f"reinforcement_{page // (2 * per) + 1}")


def _put(v, bars, w, h, edge, top):
    """The bars of one side of a beam."""
    n, d, rows = bars
    gap = max(d, 25)
    most = math.ceil(n / rows) if rows == 1 else int((w - 2 * edge + gap) // (d + gap))
    left = n
    for k in range(rows):
        here = min(left, most)
        left -= here
        y = edge + d / 2 + k * (d + gap)
        for x in (np.linspace(edge + d / 2, w - edge - d / 2, here) if here > 1 else [w / 2]):
            v.circle(x, h - y if top else y, d / 2, layer="steel", fill="ink", part="Top bars" if top else "Bottom bars")


def show(b, s):
    """The whole building in 3D, coloured by how hard each part works, moving under everyday load and wind."""
    P, quads, val, dis = [], [], [], []
    mix = np.array([1, 1, 1, 1 if b.wind else 0, 0, 0, 0], float)
    u = (s.u @ mix).reshape(-1, 6)
    lines, posts = {}, {v: q for q, v in s.posts.items()}
    for r in s.runs:
        for rod in r["rods"]:
            lines[rod] = s.beams[r["group"]]
    for n, (a, e, w, h, kind) in enumerate(s.rods):
        R, f = s.parts["R"][n], s.design[:, n]
        if kind == "beam":
            g = lines[n]
            work = []
            for c, sign in ((4, 1), (10, -1)):
                m = f[:, c] * sign
                work.append(max(m.max() / g["bottom"]["MR"], min(-m.min() / g["top"]["MR"], g["use"]), 0) * 100)
            z0, z1 = -h, 0.0
        else:
            i, j, _ = posts[n]
            p = s.pillars[bool(s.near[i, j])]
            work = [max(float((-f[:, 0] if c == 4 else f[:, 6]).max()) / p["NR"], float(np.hypot(f[:, c], f[:, c + 1]).max()) / max(p["MR"], 1e-9) * .9) * 100 for c in (4, 10)]
            work = [min(v, p["use"] * 100) for v in work]
            z0, z1 = -h / 2, h / 2
        go_on = kind == "beam" and n % CUTS  # This piece begins where the last one ended, so they share their corners.
        base = len(P) - 4 * bool(go_on)
        for end, used in list(zip((a, e), work))[bool(go_on):]:
            for y, z in ((-w / 2, z0), (w / 2, z0), (w / 2, z1), (-w / 2, z1)):
                P.append(s.nodes[end] + R[1] * y + R[2] * z)
                val.append(round(float(used), 1))
                dis.append(np.round(u[end][:3], 6))
        quads += [(base + q, base + (q + 1) % 4, base + 4 + (q + 1) % 4, base + 4 + q) for q in range(4)]
        if kind == "column":
            quads += [(base, base + 1, base + 2, base + 3)]
    beam = {(r["axis"], r["from"] + t // CUTS, r["c"], r["k"], t % CUTS): s.rods[rod] for r in s.runs for t, rod in enumerate(r["rods"])}
    line = lambda axis, e, c, k: np.array([u[beam[axis, e, c, k, 0][0]][:3]] + [u[beam[axis, e, c, k, t][1]][:3] for t in range(CUTS)])
    q, place = s.slabs, np.linspace(0, 1, CUTS + 1)
    hill = np.outer(np.sin(np.pi * place), np.sin(np.pi * place))
    most = max((1.35 * s.dead(k) + 1.5 * s.imposed(i, j, k)) * min(lx, ly) ** 2 for k in range(1, s.n + 1) for i, j, lx, ly in s.panels())
    for k in range(1, s.n + 1):  # The slabs, which hang between the beams.
        for i, j, lx, ly in s.panels():
            base, share = len(P), (1.35 * s.dead(k) + 1.5 * s.imposed(i, j, k)) * min(lx, ly) ** 2 / most
            south, north, west, east = line(0, i, j, k), line(0, i, j + 1, k), line(1, j, i, k), line(1, j, i + 1, k)
            top, low = q["Mtop"] / q["MRtop"], q["Mlow"] / q["MRlow"]
            for a, x in enumerate(place):
                for c, y in enumerate(place):
                    P.append(np.array([b.xs[i] + lx * x, b.ys[j] + ly * y, b.zs[k] + .01]))
                    val.append(round(float(abs((top + low) * hill[a, c] - top)) * share * 100, 1))
                    move = (1 - y) * south[a] + y * north[a] + (1 - x) * west[c] + x * east[c] - ((1 - x) * (1 - y) * south[0] + x * (1 - y) * south[-1] + (1 - x) * y * north[0] + x * y * north[-1])
                    dis.append(np.round(move, 6))
            m = CUTS + 1
            quads += [(base + a * m + c, base + (a + 1) * m + c, base + (a + 1) * m + c + 1, base + a * m + c + 1) for a in range(CUTS) for c in range(CUTS)]
    f = s.found
    if f and f["kind"] == "raft":
        use = np.max([f["need"][w] / f["steel_of"][w]["MR"] for w in f["need"]], axis=0)
        X, Y, base = f["X"], f["Y"], len(P)
        for a, x in enumerate(X):
            for c, y in enumerate(Y):
                P.append(np.array([x, y, 0.0]))
                val.append(round(float(use[max(a - 1, 0):a + 1, max(c - 1, 0):c + 1].mean()) * 100, 1))
                dis.append(np.zeros(3))
        m = len(Y)
        quads += [(base + a * m + c, base + (a + 1) * m + c, base + (a + 1) * m + c + 1, base + a * m + c + 1) for a in range(len(X) - 1) for c in range(m - 1)]
        blocks = [(X[0], Y[0], X[-1], Y[-1], f["t"], 0.0)]
    else:
        blocks = [(b.xs[i] - p["B"] / 2, b.ys[j] - p["B"] / 2, b.xs[i] + p["B"] / 2, b.ys[j] + p["B"] / 2, p["t"], p["M"] / p["MR"] * 100) for (i, j), p in f["pads"].items()] if f else []
    for x0, y0, x1, y1, t, used in blocks:
        base = len(P)
        for z in (-.005, -t / 1000):
            for x, y in ((x0, y0), (x1, y0), (x1, y1), (x0, y1)):
                P.append(np.array([x, y, z]))
                val.append(round(float(used), 1))
                dis.append(np.zeros(3))
        quads += [(base, base + 1, base + 2, base + 3), (base + 4, base + 5, base + 6, base + 7)] + [(base + n, base + (n + 1) % 4, base + 4 + (n + 1) % 4, base + 4 + n) for n in range(4)]
    uei.mesh("The building under load", P, quads=quads, values=val, displacement=dis, unit="% of strength used")
    if f and f["kind"] == "raft":
        uei.heatmap("Largest pressure below the raft", f["X"], f["Y"], np.asarray(f["pressure"]).T, unit="kPa", x_label="Along the length, m", y_label="Across, m")
    g = max(s.beams, key=lambda g: (g.startswith("main"), s.beams[g]["use"]))
    run = max((r for r in s.runs if r["group"] == g), key=lambda r: np.abs(s.design[:, r["rods"]][:, :, [4, 10]]).max())
    F = s.design[:, run["rods"]]
    M = np.concatenate([F[:, :, 4], -F[:, -1:, 10]], axis=1)
    x = np.concatenate([[0], np.cumsum(s.parts["L"][run["rods"]])])
    uei.plot(f"Bending moment in the hardest-working beam ({s.NAMES[g].lower()})", x, {"Largest, all combinations": M.max(axis=0), "Smallest, all combinations": M.min(axis=0)}, "Distance along the beam, m", "kNm")
    V = np.concatenate([F[:, :, 2], -F[:, -1:, 8]], axis=1)
    uei.plot("Shear in the same beam", x, {"Largest, all combinations": V.max(axis=0), "Smallest, all combinations": V.min(axis=0)}, "Distance along the beam, m", "kN")
