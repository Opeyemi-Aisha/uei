"""What a concrete building shows on the page: results, checks, tables, drawings and the 3D model. See buildings.py."""
import math

import numpy as np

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
