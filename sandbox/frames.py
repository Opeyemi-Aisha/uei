"""Steel beams and frames: analysis, a CalculiX cross-check, Eurocode 3 member checks, sizing, drawings and 3D view.
Units are N, m, Pa. x runs along, z is up, y is out of the page."""
import math

import numpy as np

import uei

# h, b, web, flange, root radius in mm (EN 10365).
_ROLLED = {
    "IPE": """80 80 46 3.8 5.2 5;100 100 55 4.1 5.7 7;120 120 64 4.4 6.3 7;140 140 73 4.7 6.9 7;160 160 82 5 7.4 9;180 180 91 5.3 8 9;200 200 100 5.6 8.5 12;220 220 110 5.9 9.2 12;240 240 120 6.2 9.8 15;270 270 135 6.6 10.2 15;300 300 150 7.1 10.7 15;330 330 160 7.5 11.5 18;360 360 170 8 12.7 18;400 400 180 8.6 13.5 21;450 450 190 9.4 14.6 21;500 500 200 10.2 16 21;550 550 210 11.1 17.2 24;600 600 220 12 19 24""",
    "HEA": """100 96 100 5 8 12;120 114 120 5 8 12;140 133 140 5.5 8.5 12;160 152 160 6 9 15;180 171 180 6 9.5 15;200 190 200 6.5 10 18;220 210 220 7 11 18;240 230 240 7.5 12 21;260 250 260 7.5 12.5 24;280 270 280 8 13 24;300 290 300 8.5 14 27;320 310 300 9 15.5 27;340 330 300 9.5 16.5 27;360 350 300 10 17.5 27;400 390 300 11 19 27;450 440 300 11.5 21 27;500 490 300 12 23 27""",
    "HEB": """100 100 100 6 10 12;120 120 120 6.5 11 12;140 140 140 7 12 12;160 160 160 8 13 15;180 180 180 8.5 14 15;200 200 200 9 15 18;220 220 220 9.5 16 18;240 240 240 10 17 21;260 260 260 10 17.5 24;280 280 280 10.5 18 24;300 300 300 11 19 27;320 320 300 11.5 20.5 27;340 340 300 12 21.5 27;360 360 300 12.5 22.5 27;400 400 300 13.5 24 27;450 450 300 14 26 27;500 500 300 14.5 28 27""",
}
STRENGTH = {"S235": 235e6, "S275": 275e6, "S355": 355e6}
G_RATIO, DENSITY, GRAVITY = 1 / 2.6, 7850.0, 9.81


class Section:
    """One cross-section. Iy, Wy are for bending in the upright direction, Iz, Wz for sideways."""

    def __init__(self, name):
        self.name = name = " ".join(str(name).upper().replace("X", "x").split())
        parts = name.split()
        if parts[0] in _ROLLED:
            row = next((r.split() for r in _ROLLED[parts[0]].split(";") if r.split()[0] == parts[-1]), None)
            uei._need(row, f"{name} is not a known section. {parts[0]} sizes: {', '.join(r.split()[0] for r in _ROLLED[parts[0]].split(';'))}")
            h, b, tw, tf, r = (float(v) / 1000 for v in row[1:])
            self.kind, self.h, self.b, self.tw, self.tf, self.r = "I", h, b, tw, tf, r
            hw, fil = h - 2 * tf, (4 - math.pi) * r * r
            self.A = 2 * b * tf + hw * tw + fil
            c = hw / 2 - r * (10 - 3 * math.pi) / (12 - 3 * math.pi)  # Centre of a root fillet, from mid-height.
            self.Iy = b * h ** 3 / 12 - (b - tw) * hw ** 3 / 12 + 4 * ((1 / 3 - math.pi / 16 - 1 / (9 * (4 - math.pi))) * r ** 4 + fil / 4 * c ** 2)
            cz = tw / 2 + r * (10 - 3 * math.pi) / (12 - 3 * math.pi)
            self.Iz = 2 * tf * b ** 3 / 12 + hw * tw ** 3 / 12 + 4 * ((1 / 3 - math.pi / 16 - 1 / (9 * (4 - math.pi))) * r ** 4 + fil / 4 * cz ** 2)
            self.Wpy = tw * h * h / 4 + (b - tw) * (h - tf) * tf + (4 - math.pi) / 2 * r * r * (h - 2 * tf) + (3 * math.pi - 10) / 3 * r ** 3
            self.Wpz = b * b * tf / 2 + (h - 2 * tf) / 4 * tw * tw + r ** 3 * (10 / 3 - math.pi) + (2 - math.pi / 2) * tw * r * r
            self.It = 2 / 3 * (b - 0.63 * tf) * tf ** 3 + (h - 2 * tf) * tw ** 3 / 3 + 2 * (tw / tf) * (0.145 + 0.1 * r / tf) * (((r + tw / 2) ** 2 + (r + tf) ** 2 - r * r) / (2 * r + tf)) ** 4
            self.Iw = tf * b ** 3 * (h - tf) ** 2 / 24
            self.Av = max(self.A - 2 * b * tf + (tw + 2 * r) * tf, hw * tw)
            self.slender = ((b - tw - 2 * r) / 2 / tf, (hw - 2 * r) / tw)
            self.curves = (0.21, 0.34) if h / b > 1.2 else (0.34, 0.49)
        elif parts[0] in ("SHS", "RHS", "CHS"):
            d = [float(v) / 1000 for v in parts[1].split("x")]
            if parts[0] == "CHS":
                D, t = d
                self.kind, self.h, self.b, self.tw = "O", D, D, t
                i = D - 2 * t
                self.A, self.Iy = math.pi / 4 * (D * D - i * i), math.pi / 64 * (D ** 4 - i ** 4)
                self.Iz, self.It, self.Wpy = self.Iy, 2 * self.Iy, (D ** 3 - i ** 3) / 6
                self.Wpz, self.Av, self.slender = self.Wpy, 2 * self.A / math.pi, (0, D / t)
            else:
                h, b, t = (d[0], d[0], d[1]) if len(d) == 2 else d
                self.kind, self.h, self.b, self.tw = "B", h, b, t
                H, B = h - 2 * t, b - 2 * t
                self.A = b * h - B * H
                self.Iy, self.Iz = (b * h ** 3 - B * H ** 3) / 12, (h * b ** 3 - H * B ** 3) / 12
                self.Wpy, self.Wpz = (b * h * h - B * H * H) / 4, (h * b * b - H * B * B) / 4
                self.It = 4 * ((b - t) * (h - t)) ** 2 * t / (2 * (b + h - 2 * t))
                self.Av, self.slender = self.A * h / (b + h), (0, max(h, b) / t - 3)
            self.tf, self.r, self.Iw, self.curves = self.tw, 0, 0, (0.49, 0.49)
        else:
            raise ValueError(f"{name} is not a known section. Use IPE, HEA or HEB with a size, or SHS 100x5, RHS 200x100x6, CHS 114.3x5")
        self.Wy, self.Wz, self.mass = 2 * self.Iy / self.h, 2 * self.Iz / self.b, self.A * DENSITY

    def grade(self, fy, pressed):
        """Eurocode 3 class of the cross-section, 1 to 4. pressed: True when the member is mainly compressed."""
        e, (flange, web) = math.sqrt(235e6 / fy), self.slender
        if self.kind == "O":
            limits = [(50 * e * e, 1), (70 * e * e, 2), (90 * e * e, 3)]
            return next((c for v, c in limits if web <= v), 4)
        webs = [(33 * e, 1), (38 * e, 2), (42 * e, 3)] if pressed or self.kind == "B" else [(72 * e, 1), (83 * e, 2), (124 * e, 3)]
        a = next((c for v, c in webs if web <= v), 4)
        b = next((c for v, c in [(9 * e, 1), (10 * e, 2), (14 * e, 3)] if flange <= v), 4)
        return max(a, b)


def sizes(family):
    """All sections of IPE, HEA or HEB, lightest first."""
    return sorted((f"{family} {r.split()[0]}" for r in _ROLLED[family].split(";")), key=lambda n: Section(n).mass)


class Frame:
    def __init__(self, steel="S275", E=210e9, flat=True):
        uei._need(steel in STRENGTH, f"steel must be one of {', '.join(STRENGTH)}")
        self.steel, self.fy, self.E, self.flat = steel, STRENGTH[steel], E, flat
        self.nodes, self.members, self.supports, self.loads = {}, {}, {}, []

    def node(self, name, x, z=0.0, y=0.0):
        self.nodes[name] = np.array([x, y, z], float)

    def member(self, name, start, end, section, kind="beam", restraint=None, group=None):
        """kind "beam" bends, "tie" only pushes and pulls. restraint: distance between points held sideways, default the full length.
        group: members that get the same size."""
        uei._need(start in self.nodes and end in self.nodes, f"member {name} uses a node that does not exist")
        length = float(np.linalg.norm(self.nodes[end] - self.nodes[start]))
        uei._need(length > 1e-6, f"member {name} has no length")
        self.members[name] = {"a": start, "b": end, "section": Section(section), "kind": kind, "L": length, "restraint": min(restraint or length, length), "group": group or name}

    def support(self, node, kind="pin"):
        """kind: "fixed", "pin", or "roller" (held up, free to slide)."""
        uei._need(node in self.nodes and kind in ("fixed", "pin", "roller"), 'support needs a node and "fixed", "pin" or "roller"')
        self.supports[node] = kind

    def member_load(self, member, down=0.0, sideways=0.0, case="imposed"):
        """Spread load in N/m of member length. down is positive downwards, sideways is positive along x."""
        uei._need(member in self.members, f"there is no member {member}")
        self.loads.append(("member", member, np.array([sideways, 0, -down], float), case))

    def node_load(self, node, down=0.0, sideways=0.0, case="imposed"):
        """Point load in N at a node."""
        uei._need(node in self.nodes, f"there is no node {node}")
        self.loads.append(("node", node, np.array([sideways, 0, -down], float), case))

    # ---------- Analysis ----------

    def _axes(self, m):
        x = (self.nodes[m["b"]] - self.nodes[m["a"]]) / m["L"]
        up = np.array([1.0, 0, 0]) if abs(x[2]) > 0.999 else np.array([0, 0, 1.0])
        y = np.cross(up, x)
        y /= np.linalg.norm(y)
        return np.array([x, y, np.cross(x, y)])  # Along, sideways, upright.

    def _stiffness(self, m, N=0.0):
        s, L, E, G = m["section"], m["L"], self.E, self.E * G_RATIO
        k, g = np.zeros((12, 12)), np.zeros((12, 12))
        k[np.ix_([0, 6], [0, 6])] += E * s.A / L * np.array([[1, -1], [-1, 1]])
        if m["kind"] == "beam":
            k[np.ix_([3, 9], [3, 9])] += G * s.It / L * np.array([[1, -1], [-1, 1]])
            for I, d, sign in ((s.Iy, [2, 4, 8, 10], -1), (s.Iz, [1, 5, 7, 11], 1)):
                a = sign * L
                k[np.ix_(d, d)] += E * I / L ** 3 * np.array([[12, 6 * a, -12, 6 * a], [6 * a, 4 * L * L, -6 * a, 2 * L * L], [-12, -6 * a, 12, -6 * a], [6 * a, 2 * L * L, -6 * a, 4 * L * L]])
                g[np.ix_(d, d)] += N / (30 * L) * np.array([[36, 3 * a, -36, 3 * a], [3 * a, 4 * L * L, -3 * a, -L * L], [-36, -3 * a, 36, -3 * a], [3 * a, -L * L, -3 * a, 4 * L * L]])
        return k, g

    def _analyse(self, factors, buckling=False):
        names = list(self.nodes)
        at = {n: 6 * i for i, n in enumerate(names)}
        size = 6 * len(names)
        K, F, held = np.zeros((size, size)), np.zeros(size), set()
        kept = {}
        for name, m in self.members.items():
            T = np.kron(np.eye(4), self._axes(m))
            q = sum((v * factors.get(c, 0) for k, n, v, c in self.loads if k == "member" and n == name), np.zeros(3))
            q = q + np.array([0, 0, -m["section"].mass * GRAVITY]) * factors.get("permanent", 0)
            local, L = self._axes(m) @ q, m["L"]
            f = np.zeros(12)
            f[[0, 6]], f[[1, 7]], f[[2, 8]] = local[0] * L / 2, local[1] * L / 2, local[2] * L / 2
            if m["kind"] == "beam":
                f[[4, 10]] = -local[2] * L * L / 12, local[2] * L * L / 12
                f[[5, 11]] = local[1] * L * L / 12, -local[1] * L * L / 12
            d = [at[m["a"]] + i for i in range(6)] + [at[m["b"]] + i for i in range(6)]
            k, _ = self._stiffness(m)
            K[np.ix_(d, d)] += T.T @ k @ T
            F[d] += T.T @ f
            kept[name] = (T, k, f, d, local)
        for k, n, v, c in self.loads:
            if k == "node":
                F[at[n]:at[n] + 3] += v * factors.get(c, 0)
        bends = {n for m in self.members.values() if m["kind"] == "beam" for n in (m["a"], m["b"])}
        for n in names:
            kind = self.supports.get(n)
            held |= {at[n] + i for i in {"fixed": range(6), "pin": range(3), "roller": (1, 2)}.get(kind, ())}
            held |= {at[n] + i for i in ((1, 3, 5) if self.flat else ())}
            if n not in bends:
                held |= {at[n] + i for i in (3, 4, 5)}
        free = [i for i in range(size) if i not in held]
        uei._need(any(k in ("fixed", "pin") for k in self.supports.values()), "the frame can slide away. Give it at least one fixed or pin support")
        small = K[np.ix_(free, free)]
        scale = np.sqrt(np.abs(np.diag(small)).clip(1e-9))
        uei._need(np.linalg.cond(small / np.outer(scale, scale)) < 1e13, "the frame is a mechanism: it can move without resistance. Add supports, bracing or stiff joints")
        u = np.zeros(size)
        u[free] = np.linalg.solve(small, F[free])
        ends = {n: k @ T @ u[d] - f for n, (T, k, f, d, _) in kept.items()}
        reactions = K @ u - F
        factor = math.inf
        if buckling:
            Kg = np.zeros((size, size))
            for n, m in self.members.items():
                T, _, _, d, _ = kept[n]
                Kg[np.ix_(d, d)] += T.T @ self._stiffness(m, ends[n][6])[1] @ T
            if np.abs(Kg).max() > 0:
                values = np.linalg.eigvals(np.linalg.solve(small, -Kg[np.ix_(free, free)]))
                top = max((v.real for v in values if abs(v.imag) < 1e-9), default=0)
                factor = 1 / top if top > 1e-9 else math.inf
        return u, ends, reactions, kept, at, factor

    def _split(self, parts=12):
        """The same frame with members cut into short pieces, so CalculiX and the stability check see their curved shape."""
        fine = Frame(self.steel, self.E, self.flat)
        fine.nodes, fine.supports = dict(self.nodes), dict(self.supports)
        for name, m in self.members.items():
            n = parts if m["kind"] == "beam" else 1
            points = [m["a"]] + [f"{name}~{i}" for i in range(1, n)] + [m["b"]]
            for i in range(1, n):
                fine.nodes[points[i]] = self.nodes[m["a"]] + (self.nodes[m["b"]] - self.nodes[m["a"]]) * i / n
            for i in range(n):
                fine.member(f"{name}#{i}", points[i], points[i + 1], m["section"].name, m["kind"])
            for k, who, v, c in self.loads:
                if k == "member" and who == name:
                    fine.loads += [("member", f"{name}#{i}", v, c) for i in range(n)]
        fine.loads += [x for x in self.loads if x[0] == "node"]
        return fine

    def _calculix(self, factors):
        """Displacement of every original node and member quarter point, from CalculiX."""
        fine = self._split(12)
        names = list(fine.nodes)
        num = {n: i + 1 for i, n in enumerate(names)}
        deck = ["*NODE, NSET=NALL"] + [f"{num[n]},{p[0]:.8g},{p[1]:.8g},{p[2]:.8g}" for n, p in fine.nodes.items()]
        groups, force = {}, {n: np.zeros(3) for n in names}
        for i, (name, m) in enumerate(fine.members.items(), 1):
            axis = fine._axes(m)[2]
            groups.setdefault((m["kind"], m["section"].name, tuple(np.round(axis, 6))), []).append((i, m))
            q = sum((v * factors.get(c, 0) for k, n, v, c in fine.loads if k == "member" and n == name), np.zeros(3)) + np.array([0, 0, -m["section"].mass * GRAVITY]) * factors.get("permanent", 0)
            for end in (m["a"], m["b"]):
                force[end] += q * m["L"] / 2
        for k, n, v, c in fine.loads:
            if k == "node":
                force[n] += v * factors.get(c, 0)
        deck.append("*USER ELEMENT,TYPE=U1,NODES=2,INTEGRATION POINTS=2,MAXDOF=6")
        tail = ["*MATERIAL, NAME=STEEL", "*ELASTIC", f"{self.E:.6g}, 0.3"]
        for j, ((kind, sec, axis), rows) in enumerate(groups.items(), 1):
            s = rows[0][1]["section"]
            deck += [f"*ELEMENT, TYPE={'U1' if kind == 'beam' else 'T3D2'}, ELSET=G{j}"] + [f"{i},{num[m['a']]},{num[m['b']]}" for i, m in rows]
            if kind == "beam":
                tail += [f"*BEAM SECTION, ELSET=G{j}, MATERIAL=STEEL, SECTION=GENERAL", f"{s.A:.8g},{s.Iy:.8g},0.,{s.Iz:.8g},1.", ",".join(f"{v:.6g}" for v in axis)]
            else:
                tail += [f"*SOLID SECTION, ELSET=G{j}, MATERIAL=STEEL", f"{s.A:.8g}"]
        fixed = [f"{num[n]},{a},{b}" for n, k in fine.supports.items() for a, b in {"fixed": [(1, 6)], "pin": [(1, 3)], "roller": [(2, 3)]}[k]]
        bends = {n for m in fine.members.values() if m["kind"] == "beam" for n in (m["a"], m["b"])}
        if self.flat:
            fixed += [f"{num[n]},{d},{d}" for n in names for d in ((2, 4, 6) if n in bends else (2,))]
        deck += tail + ["*BOUNDARY"] + fixed + ["*STEP", "*STATIC", "*CLOAD"]
        deck += [f"{num[n]},{d + 1},{f[d]:.8g}" for n, f in force.items() for d in range(3) if abs(f[d]) > 1e-9] or ["1,3,0."]
        deck += ["*NODE PRINT, NSET=NALL", "U", "*NODE FILE", "U", "*END STEP", ""]
        text = uei.calculix("\n".join(deck), name="frame").dat
        found = {}
        for line in text.splitlines():
            cells = line.split()
            if len(cells) >= 4 and cells[0].isdigit():
                found[int(cells[0])] = np.array([float(v) for v in cells[1:4]])
        return {n: found[i] for n, i in num.items()}

    # ---------- Design ----------

    def solve(self, strength=None, service=None, deflection=250, sway=300):
        """Analyse and check. strength and service give the factor on each load case.
        deflection: allowed sag as span / this. sway: allowed sideways movement as height / this."""
        cases = {"permanent"} | {c for *_, c in self.loads}
        return FrameResult(self, strength or {c: 1.35 if c == "permanent" else 1.5 for c in cases}, service or {c: 1.0 for c in cases}, deflection, sway)

    def size(self, families="IPE", **options):
        """Find the lightest rolled section for each group that passes every check. families: one name, or a dict from group to name."""
        groups = {}
        for m in self.members.values():
            groups.setdefault(m["group"], []).append(m)
        lists = {g: sizes(families if isinstance(families, str) else families.get(g, "IPE")) for g in groups}
        place = {g: 0 for g in groups}

        def use():
            for g, members in groups.items():
                for m in members:
                    m["section"] = Section(lists[g][place[g]])
        for _ in range(80):
            use()
            r = self.solve(**options)
            worst = {g: max(max(r.members[n]["use"], r.members[n]["sag use"]) for n, m in self.members.items() if m["group"] == g) for g in groups}
            weak = [g for g in groups if worst[g] > 1]
            if not weak:
                if r.passes:
                    break
                weak = [max(groups, key=lambda g: (place[g] < len(lists[g]) - 1, worst[g]))]
            weak = [g for g in weak if place[g] < len(lists[g]) - 1]
            uei._need(weak, "no section in this family is strong enough. Use a heavier family, a stronger steel, or change the layout")
            for g in weak:
                place[g] += 1
        for g in groups:  # Step back down where a neighbour's growth made a member stronger than needed.
            while place[g] > 0:
                place[g] -= 1
                use()
                if not self.solve(**options).passes:
                    place[g] += 1
                    break
        use()
        return self.solve(**options)


class FrameResult:
    """members[name]: use (1.0 is full), reason, moment, shear, axial, sag, sag use. reactions, sway, stability, mass, passes."""

    def __init__(self, frame, strength, service, deflection, sway):
        self.frame, self.strength, self.service = frame, strength, service
        fine = frame._split(8)
        self.stability = fine._analyse(strength, buckling=True)[5]
        u, ends, reactions, kept, at, _ = frame._analyse(strength)
        us, ends_s, reactions_s, kept_s, _, _ = frame._analyse(service)
        self._u, self._us, self._at = u, us, at
        self.reactions = {n: {"up": float(reactions[at[n] + 2]), "sideways": float(reactions[at[n]]), "moment": float(reactions[at[n] + 4])} for n in frame.supports}
        self.members, self.lines = {}, {}
        for name, m in frame.members.items():
            s, L, N, M, V, f = m["section"], m["L"], *self._inside(m, ends[name], kept[name][4]), frame.fy
            t = np.linspace(0, 1, 41)
            sag = self._bend(m, kept_s[name], us)
            use, reason = self._check(m, s, f, N, M, V)
            line = sag[:, 2] - (sag[0, 2] * (1 - t) + sag[-1, 2] * t)
            flat = abs(frame._axes(m)[0][2]) < 0.5
            tip = not {m["a"], m["b"]} <= set(frame.supports) and self._cantilever(m)
            drop = float(np.abs(sag[:, 2]).max() if tip else np.abs(line).max()) if flat else 0.0
            limit = (2 * L if tip else L) / deflection
            self.members[name] = {"use": use, "reason": reason, "moment": float(np.abs(M).max()), "shear": float(np.abs(V).max()), "axial": float(N[np.abs(N).argmax()]), "sag": drop, "sag limit": limit, "sag use": drop / limit}
            self.lines[name] = {"x": t * L, "moment": M, "shear": V, "axial": N, "shape": sag}
        low = min(p[2] for p in frame.nodes.values())
        tall = [(abs(us[at[n]]), p[2] - low) for n, p in frame.nodes.items() if p[2] - low > 0.5]
        self.sway = max((d for d, _ in tall), default=0.0)
        self.sway_use = max((d / (h / sway) for d, h in tall), default=0.0)
        self.sway_limit = max((h for _, h in tall), default=0) / sway
        # The whole frame can drop further than any one member bends, as a roof ridge does.
        xs = sorted({round(float(frame.nodes[n][0]), 6) for n in frame.supports})
        gap = max((b - a for a, b in zip(xs, xs[1:])), default=0) or 2 * (max(p[0] for p in frame.nodes.values()) - min(p[0] for p in frame.nodes.values()))
        self.drop = max(0.0, max(float(-line["shape"][:, 2].min()) for line in self.lines.values()))
        self.drop_limit = max(gap, 1e-9) / deflection
        self.mass = sum(m["section"].mass * m["L"] for m in frame.members.values())
        self.passes = all(m["use"] <= 1 and m["sag use"] <= 1 for m in self.members.values()) and self.sway_use <= 1 and self.stability >= 3 and (self.drop <= self.drop_limit or gap < 0.01)

    def _cantilever(self, m):
        f = self.frame
        for tip, root in ((m["a"], m["b"]), (m["b"], m["a"])):
            if tip not in f.supports and sum(tip in (o["a"], o["b"]) for o in f.members.values()) == 1 and (f.supports.get(root) == "fixed" or sum(root in (o["a"], o["b"]) for o in f.members.values()) > 1):
                return True
        return False

    def _inside(self, m, e, q):
        x = np.linspace(0, m["L"], 41)
        N = -(e[0] + q[0] * x)
        if m["kind"] != "beam":
            return N, x * 0, x * 0
        V = e[2] + q[2] * x
        return N, e[4] + e[2] * x + q[2] * x * x / 2, V

    def _bend(self, m, kept, u):
        T, _, _, d, q = kept
        a, L, t = T @ u[d], m["L"], np.linspace(0, 1, 41)
        R = self.frame._axes(m)
        out = np.zeros((41, 3))
        out[:, 0] = a[0] * (1 - t) + a[6] * t
        if m["kind"] == "beam":
            h = (1 - 3 * t ** 2 + 2 * t ** 3, L * (t - 2 * t ** 2 + t ** 3), 3 * t ** 2 - 2 * t ** 3, L * (t ** 3 - t ** 2))
            bump = L ** 4 * t ** 2 * (1 - t) ** 2 / 24 / self.frame.E
            out[:, 2] = a[2] * h[0] - a[4] * h[1] + a[8] * h[2] - a[10] * h[3] + q[2] * bump / m["section"].Iy
            out[:, 1] = a[1] * h[0] + a[5] * h[1] + a[7] * h[2] + a[11] * h[3] + q[1] * bump / m["section"].Iz
        else:
            out[:, 1:3] = np.outer(1 - t, a[1:3]) + np.outer(t, a[7:9])
        return out @ R

    def _check(self, m, s, fy, N, M, V):
        """Eurocode 3 (EN 1993-1-1) member resistance, with safe-side choices where the code offers a refinement."""
        E, push, pull, bend, cut = self.frame.E, max(0, -N.min()), max(0, N.max()), np.abs(M).max(), np.abs(V).max()
        grade = s.grade(fy, push > 0.05 * s.A * fy)
        if grade == 4:
            return 9.99, "The section is too thin and would buckle locally"
        W = s.Wpy if grade < 3 else s.Wy
        reduce = lambda slim, a: min(1.0, 1 / ((p := 0.5 * (1 + a * (slim - 0.2) + slim ** 2)) + math.sqrt(max(p * p - slim * slim, 0))))
        slim = lambda I, L: math.sqrt(s.A * fy / (math.pi ** 2 * E * I / L ** 2))
        ly, lz = slim(s.Iy, m["L"]), slim(s.Iz, m["restraint"])
        xy, xz = reduce(ly, s.curves[0]), reduce(lz, s.curves[1])
        side = 1.0
        if s.kind == "I" and bend > 0:
            q = np.abs(np.interp([0, .25, .5, .75, 1], np.linspace(0, 1, len(M)), M)) if m["restraint"] > 0.99 * m["L"] else np.ones(5)
            c1 = min(2.5, 12.5 * q.max() / max(1e-9, 2.5 * q.max() + 3 * q[1] + 4 * q[2] + 3 * q[3]))
            L, G = m["restraint"], E * G_RATIO
            mcr = c1 * math.pi ** 2 * E * s.Iz / L ** 2 * math.sqrt(s.Iw / s.Iz + L ** 2 * G * s.It / (math.pi ** 2 * E * s.Iz))
            side = reduce(math.sqrt(W * fy / mcr), 0.21 if s.h / s.b <= 2 else 0.34)
        ny, nz = push / (xy * s.A * fy), push / (xz * s.A * fy)
        mb = bend / (side * W * fy)
        ky = min(1 + (ly - 0.2) * ny, 1 + 0.8 * ny) if ly > 0.2 else 1.0
        shear = cut / (s.Av * fy / math.sqrt(3))
        loss = 1 - (2 * shear - 1) ** 2 if 0.5 < shear < 1 else 1.0
        options = [(pull / (s.A * fy) + bend / (loss * W * fy), "Strength of the section"), (shear, "Shear"), (ny + ky * mb, "Buckling in the frame's plane" if ny > mb else "Bending with sideways twisting" if side < 0.999 else "Bending"), (nz + ky * mb if push else 0, "Buckling sideways" if nz > mb else "Bending together with push along the member")]
        share, reason = max(options, key=lambda o: o[0])
        return float(share), reason

    # ---------- What the person sees ----------

    def report(self):
        """Show the headline results, the checks (including the CalculiX comparison), the steps and a member table."""
        f = self.frame
        worst = max(self.members, key=lambda n: self.members[n]["use"])
        sag = max(self.members, key=lambda n: self.members[n]["sag use"])
        w = self.members[worst]
        uei.result("Steel weight", self.mass, "kg")
        uei.result("Hardest-working member", w["use"] * 100, "% used")
        uei.result("Largest drop under everyday load", self.drop * 1000, "mm")
        if self.sway_use > 0.01:
            uei.result("Sideways movement at the top", self.sway * 1000, "mm")
        uei.check("Every member is strong enough", w["use"] <= 1, f"{worst} ({f.members[worst]['section'].name}) is the critical one at {w['use']:.0%}: {w['reason'].lower()}")
        if self.members[sag]["sag"] > 0:
            m = self.members[sag]
            uei.check("Sag is within the limit", m["sag use"] <= 1 and self.drop <= self.drop_limit, f"{sag} bends {m['sag'] * 1000:.1f} mm, limit {m['sag limit'] * 1000:.1f} mm. The frame as a whole drops {self.drop * 1000:.1f} mm, limit {self.drop_limit * 1000:.1f} mm")
        if self.sway_use > 0.01:
            uei.check("Sideways movement is within the limit", self.sway_use <= 1, f"{self.sway * 1000:.1f} mm, limit {self.sway_limit * 1000:.1f} mm at the top")
        if math.isfinite(self.stability):
            uei.check("The frame is stable as a whole", self.stability >= 3, f"It would buckle at {self.stability:.1f} times the design load. Below 3 a more advanced analysis is needed" + ("" if self.stability >= 10 else ". Below 10, extra effects of movement should be checked"))
        if f.flat:
            other = f._calculix(self.service)
            mine = np.array([self._us[self._at[n]:self._at[n] + 3] for n in f.nodes] + [self.lines[k]["shape"][round(40 * i / 12) if i in (3, 6, 9) else 0] for k, m in f.members.items() if m["kind"] == "beam" for i in (6,)])
            theirs = np.array([other[n] for n in f.nodes] + [other[f"{k}~6"] for k, m in f.members.items() if m["kind"] == "beam"])
            top = np.abs(theirs).max()
            apart = float(np.abs(mine - theirs).max() / top) if top else 0
            uei.check("CalculiX agrees with the design calculation", apart < 0.05, f"Movements under everyday load differ by at most {apart:.1%} of the largest, {top * 1000:.2f} mm")
        down = sum(r["up"] for r in self.reactions.values())
        applied = sum(m["section"].mass * m["L"] * GRAVITY for m in f.members.values()) * self.strength.get("permanent", 0) - sum(v[2] * self.strength.get(c, 0) * (f.members[n]["L"] if k == "member" else 1) for k, n, v, c in f.loads)
        uei.check("Supports carry the whole load", abs(down - applied) <= 1e-6 * max(1, abs(applied)), f"{down / 1000:.2f} kN up against {applied / 1000:.2f} kN down")
        m = f.members[worst]
        uei.step(f"Largest moment in {worst}", "from the frame analysis", w["moment"] / 1000, "kN·m")
        uei.step(f"Largest shear in {worst}", "from the frame analysis", w["shear"] / 1000, "kN")
        uei.step(f"Bending strength of {m['section'].name}", "M = W × fy", (m["section"].Wpy if m["section"].grade(f.fy, False) < 3 else m["section"].Wy) * f.fy / 1000, "kN·m")
        uei.step("Share of strength used", "Eurocode 3, EN 1993-1-1 clauses 6.2 and 6.3", w["use"] * 100, "%")
        uei.table("Members", ["Member", "Section", "Length, m", "Weight, kg", "Moment, kN·m", "Shear, kN", "Axial, kN", "Used, %"], [[n, m["section"].name, m["L"], m["section"].mass * m["L"], self.members[n]["moment"] / 1000, self.members[n]["shear"] / 1000, self.members[n]["axial"] / 1000, self.members[n]["use"] * 100] for n, m in f.members.items()])
        uei.table("Support forces at design load", ["Support", "Type", "Up, kN", "Sideways, kN", "Moment, kN·m"], [[n, f.supports[n], r["up"] / 1000, r["sideways"] / 1000, r["moment"] / 1000] for n, r in self.reactions.items()])
        uei.assume(f"{f.steel} steel, E = {f.E / 1e9:.0f} GPa. Load factors at strength: " + ", ".join(f"{k} {v:g}" for k, v in self.strength.items()))
        uei.assume("Joints between beams are fully rigid unless a member is a tie. Connections, base plates and foundations are not designed here")

    def show(self, title="The frame under load"):
        """3D view, coloured by how hard each member works, moving under everyday load."""
        P, quads, val, dis = [], [], [], []
        for n, m in self.frame.members.items():
            s, R = m["section"], self.frame._axes(m)
            h, b, t = s.h / 2, s.b / 2, s.tw / 2
            if s.kind == "I":
                ring = [(-b, -h), (b, -h), (b, -h + s.tf), (t, -h + s.tf), (t, h - s.tf), (b, h - s.tf), (b, h), (-b, h), (-b, h - s.tf), (-t, h - s.tf), (-t, -h + s.tf), (-b, -h + s.tf)]
                caps = [(0, 1, 2, 11), (10, 3, 4, 9), (8, 5, 6, 7)]
            elif s.kind == "B":
                ring, caps = [(-b, -h), (b, -h), (b, h), (-b, h)], [(0, 1, 2, 3)]
            else:
                ring = [(b * math.cos(a), b * math.sin(a)) for a in np.linspace(0, 2 * math.pi, 17)[:-1]]
                caps = [(i, i + 1, 14 - i, 15 - i) for i in range(7)]
            cuts, base, k = 12, len(P), len(ring)
            for i in range(cuts + 1):
                j = round(40 * i / cuts)
                c = self.frame.nodes[m["a"]] + R[0] * m["L"] * i / cuts
                capacity = max(self.members[n]["moment"], 1e-9)
                local = self.members[n]["use"] * (abs(self.lines[n]["moment"][j]) / capacity if self.members[n]["moment"] > 1 else 1)
                for y, z in ring:
                    P.append(c + R[1] * y + R[2] * z)
                    val.append(local * 100)
                    dis.append(self.lines[n]["shape"][j])
            quads += [(base + i * k + a, base + i * k + (a + 1) % k, base + (i + 1) * k + (a + 1) % k, base + (i + 1) * k + a) for i in range(cuts) for a in range(k)]
            quads += [tuple(base + e * k + a for a in cap) for cap in caps for e in (0, cuts)]
        uei.mesh(title, P, quads=quads, values=val, displacement=dis, unit="% of strength used")

    def diagrams(self, member=None):
        """Bending moment, shear and sag along one member, or along the hardest-working one."""
        n = member or max(self.members, key=lambda k: self.members[k]["use"])
        line = self.lines[n]
        uei.plot(f"Bending moment in {n}", line["x"], {"Moment": line["moment"] / 1000}, "Distance along the member, m", "kN·m")
        uei.plot(f"Shear in {n}", line["x"], {"Shear": line["shear"] / 1000}, "Distance along the member, m", "kN")

    def drawing(self, title="Frame elevation", spans=(), heights=()):
        """Engineering drawing. spans and heights: [(node, node, input key), ...] for dimensions that can be edited on the drawing."""
        f = self.frame
        sheet = uei.sheet(title)
        pts = np.array([p for p in f.nodes.values()])
        lo, hi = pts.min(0), pts.max(0)
        wide, tall = hi[0] - lo[0], hi[2] - lo[2]
        pad = 0.16 * max(wide, tall, 1)
        v = sheet.view("Elevation", (lo[0] - pad, lo[2] - pad * 1.2, hi[0] + pad, hi[2] + pad * 1.3), box=(30, 34, 292, 276) if tall > 0.05 * wide else (22, 90, 292, 230), unit="m")
        big = max(wide, tall)
        for n, m in f.members.items():
            a, b, R = f.nodes[m["a"]], f.nodes[m["b"]], f._axes(m)
            half = max(m["section"].h / 2, 0.004 * big) if m["kind"] == "beam" else 0.003 * big
            up = R[2] * half
            v.poly([(p[0], p[2]) for p in (a + up, b + up, b - up, a - up)], layer="steel", fill="mint", part=n)
            if m["section"].kind == "I" and m["kind"] == "beam" and m["section"].tf / big * 255 > 0.25:
                for s in (1, -1):
                    e = R[2] * (half - m["section"].tf) * s
                    v.line((a + e)[0], (a + e)[2], (b + e)[0], (b + e)[2], layer="thin")
            mid = (a + b) / 2
            if len(f.members) > 8 and n != max((o for o, x in f.members.items() if x["section"].name == m["section"].name), key=lambda o: round(np.linalg.norm(f.nodes[f.members[o]["b"]] - f.nodes[f.members[o]["a"]]), 3)):
                continue  # Many members: name each size once, on the longest member that has it.
            level, lean = abs(R[0][2]) < 0.7, math.degrees(math.atan2(R[0][2], R[0][0]))
            lean = lean - 180 if lean > 90 else lean + 180 if lean < -90 else lean
            out = -1 if mid[0] < (lo[0] + hi[0]) / 2 + 1e-9 and len(f.members) > 1 else 1
            side = lambda gap: (math.sin(math.radians(lean)) * gap, -math.cos(math.radians(lean)) * gap)
            if level:
                dx, dy = side(half * v.scale + 5.4)
                v.text(mid[0], mid[2], f"{n}, {m['section'].name}" if len(f.members) < 9 else m["section"].name, size=2.4, dx=dx, dy=dy, anchor="middle", turn=lean, part=n)
            else:
                for k, words in enumerate((n, m["section"].name) if len(f.members) < 9 else (m["section"].name,)):
                    v.text(mid[0], mid[2], words, size=2.4, dx=-out * (2.5 + half * v.scale), dy=1 - 5.4 * k, anchor="start" if out < 0 else "end", part=n)
        for k, n, load, case in f.loads:
            if k == "member" and np.abs(load).max() > 0:
                m = f.members[n]
                a, b = f.nodes[m["a"]], f.nodes[m["b"]]
                d = load / np.linalg.norm(load)
                far = 0.07 * big + (0.05 * big if case == "permanent" else 0)
                if case != "permanent" or not any(o[1] == n and o[3] != "permanent" for o in f.loads):
                    top = [p - d * (far + m["section"].h / 2) for p in (a, b)]
                    v.line(top[0][0], top[0][2], top[1][0], top[1][2], layer="hot", part=f"load on {n}")
                    for t in np.linspace(0, 1, 9):
                        p = a + (b - a) * t
                        v.arrow(*(p - d * (far + m["section"].h / 2))[[0, 2]], *(p - d * m["section"].h / 2)[[0, 2]], layer="hot", head=1.6, part=f"load on {n}")
                    c = (top[0] + top[1]) / 2
                    total = [f"{o[3]} {np.linalg.norm(o[2]) / 1000:.3g}" for o in f.loads if o[0] == "member" and o[1] == n]
                    slope = math.degrees(math.atan2((b - a)[2], (b - a)[0]))
                    if abs(d[2]) > 0.5:
                        v.text(c[0], c[2], " + ".join(total) + " kN/m", size=2.3, dx=-math.sin(math.radians(slope)) * 2, dy=math.cos(math.radians(slope)) * 2, anchor="middle", layer="hot", turn=slope if abs(slope) < 80 else 0, part=f"load on {n}")
                    else:
                        v.text(c[0], c[2], " + ".join(total) + " kN/m", size=2.3, dx=-2 * np.sign(d[0]), anchor="middle", layer="hot", turn=90, part=f"load on {n}")
            elif k == "node":
                p, d = f.nodes[n], load / max(np.linalg.norm(load), 1e-9)
                q = p - d * 0.12 * big
                v.arrow(q[0], q[2], p[0], p[2], layer="hot", part=f"load on {n}")
                v.text(q[0], q[2], f"{np.linalg.norm(load) / 1000:.3g} kN", size=2.3, dy=1.5 if d[2] < -.5 else 3, anchor="middle", layer="hot", part=f"load on {n}")
        for n, kind in f.supports.items():
            v.support(f.nodes[n][0], f.nodes[n][2], kind)
        for a, b, key in spans:
            p, q = f.nodes[a], f.nodes[b]
            v.dim((p[0], lo[2]), (q[0], lo[2]), -24, f"{abs(q[0] - p[0]):.2f} m", input=key)
        for a, b, key in heights:
            p, q = f.nodes[a], f.nodes[b]
            v.dim((lo[0], min(p[2], q[2])), (lo[0], max(p[2], q[2])), 14 + (0.13 * big * v.scale if any(o[0] == "member" and abs(o[2][0]) > 0 for o in f.loads) else 0), f"{abs(q[2] - p[2]):.2f} m", input=key)
        seen = {}
        for m in f.members.values():
            seen.setdefault(m["section"].name, m["section"])
        for i, s in enumerate(list(seen.values())[:4]):
            size = max(s.h, s.b)
            c = sheet.view(s.name, (-size * .62, -size * .62, size * .62, size * .62), box=(300, 38 + i * 60, 406, 92 + i * 60))
            if s.kind == "I":
                h, b, t = s.h / 2, s.b / 2, s.tw / 2
                c.poly([(-b, -h), (b, -h), (b, -h + s.tf), (t, -h + s.tf), (t, h - s.tf), (b, h - s.tf), (b, h), (-b, h), (-b, h - s.tf), (-t, h - s.tf), (-t, -h + s.tf), (-b, -h + s.tf)], layer="steel", fill="sky")
            elif s.kind == "B":
                c.rect(-s.b / 2, -s.h / 2, s.b, s.h, layer="steel", fill="sky")
                c.rect(-s.b / 2 + s.tw, -s.h / 2 + s.tw, s.b - 2 * s.tw, s.h - 2 * s.tw, layer="steel", fill="paper")
            else:
                c.circle(0, 0, s.h / 2, layer="steel", fill="sky")
                c.circle(0, 0, s.h / 2 - s.tw, layer="steel", fill="paper")
            c.dim((-s.b / 2, -s.h / 2), (s.b / 2, -s.h / 2), -6, f"{s.b * 1000:.0f}")
            c.dim((s.b / 2, -s.h / 2), (s.b / 2, s.h / 2), -7, f"{s.h * 1000:.0f}")
        sheet.note(f"{f.steel} steel. Total {self.mass:.0f} kg. Loads shown are before safety factors.")
        sheet.done()
