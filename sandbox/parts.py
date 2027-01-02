"""Ready-made design engine for solid parts: brackets, plates, lugs, hooks, housings, shafts under load.

The shape is built in Gmsh, and stress and movement are worked out in CalculiX with second-order solid elements.
Everything is in m, N, Pa and kg. Faces are chosen by where they are, the way a person clicks on them.
"""
import math
import re

import numpy as np

import uei

STEEL = {"S235": 235e6, "S275": 275e6, "S355": 355e6}


def _gmsh():
    import gmsh
    if not gmsh.isInitialized():
        gmsh.initialize(interruptible=False)
        gmsh.option.setNumber("General.Terminal", 0)
    return gmsh


class Part:
    def __init__(self, material="S275", E=210e9, nu=0.3, density=7850.0, strength=None):
        uei._need(strength or material in STEEL, f"give strength= in Pa for {material}. Known steels: {', '.join(STEEL)}")
        self.material, self.E, self.nu, self.density, self.strength = material, E, nu, density, strength or STEEL[material]
        self.solids, self.cuts, self.rounds, self.fixed, self.loads = [], [], [], [], []
        self.result = None

    # ---------- The shape ----------

    def box(self, corner, size):
        """A block, from its lowest corner and its size (dx, dy, dz)."""
        self.solids.append(("box", tuple(corner), tuple(size)))
        return self

    def cylinder(self, start, axis, radius):
        """A round bar. axis is the vector from one end to the other."""
        self.solids.append(("cylinder", tuple(start), tuple(axis), radius))
        return self

    def plate(self, points, thickness, plane="xz", at=0.0):
        """A flat plate of any outline. points are 2D in the plane, thickness goes along the third axis from at."""
        self.solids.append(("plate", [tuple(p) for p in points], thickness, plane, at))
        return self

    def hole(self, start, axis, radius):
        """A round hole. Start outside the part and let axis reach through it."""
        self.cuts.append(("cylinder", tuple(start), tuple(axis), radius))
        return self

    def pocket(self, corner, size):
        """Remove a block."""
        self.cuts.append(("box", tuple(corner), tuple(size)))
        return self

    def round_edge(self, near, radius):
        """Round the edge closest to a point. Use it at inside corners, where a sharp corner would give endless stress."""
        self.rounds.append((tuple(near), radius))
        return self

    # ---------- What holds it and what loads it ----------

    def fix(self, where, within=None):
        """Hold a face still. where is a plane such as "x=0". within=((x0, y0, z0), (x1, y1, z1)) takes only the part inside that box.
        where=None with within takes every surface in the box, such as the inside of a bolt hole."""
        self.fixed.append((where, within))
        return self

    def force(self, where, vector, within=None):
        """Spread a force (Fx, Fy, Fz) in N evenly over a face, chosen in the same way."""
        self.loads.append((where, within, np.array(vector, float)))
        return self

    def _solid(self, occ, s):
        if s[0] == "box":
            uei._need(min(s[2]) > 0, "a box needs sizes above zero")
            return (3, occ.addBox(*s[1], *s[2]))
        if s[0] == "cylinder":
            return (3, occ.addCylinder(*s[1], *s[2], s[3]))
        _, points, thick, plane, at = s
        uei._need(plane in ("xy", "xz", "yz"), 'plane must be "xy", "xz" or "yz"')
        put = {"xy": lambda a, b: (a, b, at), "xz": lambda a, b: (a, at, b), "yz": lambda a, b: (at, a, b)}[plane]
        push = {"xy": (0, 0, thick), "xz": (0, thick, 0), "yz": (thick, 0, 0)}[plane]
        tags = [occ.addPoint(*put(*p)) for p in points]
        edges = [occ.addLine(a, b) for a, b in zip(tags, tags[1:] + tags[:1])]
        face = occ.addPlaneSurface([occ.addCurveLoop(edges)])
        return next(e for e in occ.extrude([(2, face)], *push) if e[0] == 3)

    def _build(self):
        uei._need(self.solids, "the part has no shape yet")
        gmsh = _gmsh()
        gmsh.clear()
        occ = gmsh.model.occ
        body = [self._solid(occ, s) for s in self.solids]
        if len(body) > 1:
            body = occ.fuse(body[:1], body[1:])[0]
        occ.synchronize()
        uei._need(len(gmsh.model.getEntities(3)) == 1, "the pieces do not touch, so this is not one part. Let them overlap a little")
        for near, radius in self.rounds:
            edges = [e for _, e in gmsh.model.getEntities(1)]
            away = []
            for e in edges:
                try:
                    q = gmsh.model.getClosestPoint(1, e, list(near))[0]
                    away.append(math.dist(q[:3], near))
                except Exception:
                    away.append(1e9)
            try:
                body = occ.fillet([t for _, t in gmsh.model.getEntities(3)], [edges[int(np.argmin(away))]], [radius])
                occ.synchronize()
            except Exception:
                raise ValueError(f"the edge near {near} cannot be rounded with {radius * 1000:.3g} mm. Use a smaller radius, or a point in the middle of the edge") from None
        if self.cuts:
            occ.cut(gmsh.model.getEntities(3), [self._solid(occ, s) for s in self.cuts])
            occ.synchronize()
        uei._need(len(gmsh.model.getEntities(3)) == 1, "the holes cut the part into separate pieces")
        self.volume = occ.getMass(3, gmsh.model.getEntities(3)[0][1])
        self.mass = self.volume * self.density
        b = np.array(gmsh.model.getBoundingBox(-1, -1)).reshape(2, 3)
        self.low, self.high = b[0], b[1]
        self.edges = []
        for _, e in gmsh.model.getEntities(1):
            lo, hi = gmsh.model.getParametrizationBounds(1, e)
            straight = gmsh.model.getType(1, e) == "Line"
            t = np.linspace(lo[0], hi[0], 2 if straight else 25)
            self.edges.append(np.array(gmsh.model.getValue(1, e, t)).reshape(-1, 3))
        self._round_shapes()
        return gmsh

    def _round_shapes(self):
        """Give round holes and bars the two side lines a drawing needs, in place of the single seam the modeller keeps."""
        self.sides = []
        for dash, items in ((False, self.solids), (True, self.cuts)):
            for s in items:
                if s[0] != "cylinder":
                    continue
                start, u, r = np.array(s[1], float), np.array(s[2], float), s[3]
                u = u / np.linalg.norm(u)
                off = lambda q: np.linalg.norm((q - start) - ((q - start) @ u)[:, None] * u, axis=1)
                on = [e for e in self.edges if np.all(np.abs(off(e) - r) < 1e-6 + r * 1e-4)]
                if not on:
                    continue
                self.edges = [e for e in self.edges if not (len(e) == 2 and any(e is o for o in on))]
                t = [float((q - start) @ u) for e in on for q in e]
                self.sides.append((start + u * min(t), start + u * max(t), u, r, dash))

    # ---------- The simulation ----------

    def _pick(self, tri, where, within, what):
        """Rows of the surface triangles on one face."""
        centre, slack = self._xyz[tri[:, :3]].mean(1), 1e-5 + 1e-4 * float(np.max(self.high - self.low))
        ok = np.ones(len(tri), bool)
        if where is not None:
            m = re.fullmatch(r"\s*([xyz])\s*=\s*([-+.\deE]+)\s*", str(where))
            uei._need(m, f'{what}: write the face as a plane, such as "x=0" or "z=0.01", not {where!r}')
            axis = "xyz".index(m[1])
            ok &= (np.abs(self._xyz[tri[:, :3]][:, :, axis] - float(m[2])) < slack).all(1)
        if within is not None:
            a, b = np.minimum(*within), np.maximum(*within)
            inside = ok & ((centre >= a - slack) & (centre <= b + slack)).all(1)
            if ok.any() and not inside.any() and where is not None:  # A very small area can fall between elements: take the closest one.
                away = np.linalg.norm(np.clip(centre, a, b) - centre, axis=1)
                away[~ok] = np.inf
                if away.min() < 2 * float(np.linalg.norm(self._xyz[tri[away.argmin(), 1]] - self._xyz[tri[away.argmin(), 0]])):
                    inside[away <= away.min() * 1.001] = True
            ok = inside
        uei._need(ok.any(), f"{what}: the part has no surface at {where or 'that box'}{' inside that box' if where and within else ''}. It reaches from {np.round(self.low, 4).tolist()} to {np.round(self.high, 4).tolist()} m")
        return ok

    def solve(self, size=None, name="part", rough=1.0):
        """Simulate it. size is the element size in m, chosen for you when left out."""
        uei._need(self.fixed, "nothing holds the part. Use fix")
        uei._need(self.loads, "nothing loads the part. Use force")
        gmsh = self._build()
        span = float(np.max(self.high - self.low))
        size = size or rough * max((self.volume / 2200) ** (1 / 3) * 1.6, span / 60)
        gmsh.option.setNumber("Mesh.MeshSizeMax", size)
        gmsh.option.setNumber("Mesh.MeshSizeMin", size / 6)
        gmsh.option.setNumber("Mesh.MeshSizeFromCurvature", 12)
        gmsh.model.mesh.generate(3)
        gmsh.option.setNumber("Mesh.SecondOrderLinear", 0)
        gmsh.model.mesh.setOrder(2)
        bent = lambda: min(gmsh.model.mesh.getElementQualities(gmsh.model.mesh.getElementsByType(11)[0], "minDetJac")) <= 0
        if bent():  # Following tight curves can turn an element inside out. Straight edges are then the safe choice.
            gmsh.model.mesh.setOrder(1)
            gmsh.option.setNumber("Mesh.SecondOrderLinear", 1)
            gmsh.model.mesh.setOrder(2)
        tags, xyz, _ = gmsh.model.mesh.getNodes()
        uei._need(len(tags) < 60000, f"this mesh has {len(tags)} nodes, which is too many. Give a larger size than {size:.4g}")
        row = np.zeros(int(tags.max()) + 1, int)
        row[tags] = np.arange(len(tags))
        self._xyz = xyz.reshape(-1, 3)
        found = gmsh.model.mesh.getElementsByType(9)[1]
        tri = row[np.asarray(found, int)].reshape(-1, 6)
        p = self._xyz[tri[:, :3]]
        area = np.linalg.norm(np.cross(p[:, 1] - p[:, 0], p[:, 2] - p[:, 0]), axis=1) / 2
        held = np.unique(np.concatenate([tri[self._pick(tri, w, box, "fix")].ravel() for w, box in self.fixed]))
        push = np.zeros((len(tags), 3))
        for w, box, vector in self.loads:
            on = self._pick(tri, w, box, "force")
            for mid in (3, 4, 5):  # On a six-node triangle an even load acts on the middle nodes only.
                np.add.at(push, tri[on, mid], (area[on] / area[on].sum() / 3)[:, None] * vector)
        total = push.sum(0)
        lines = [f"{tags[n]},{k + 1},{push[n, k]:.9g}" for n in np.flatnonzero(np.abs(push).sum(1)) for k in range(3) if push[n, k]]
        deck = uei.gmsh_deck() + "*NSET, NSET=HELD\n" + "\n".join(str(tags[n]) for n in held) + f"""
*MATERIAL, NAME=M
*ELASTIC
{self.E:.6g},{self.nu}
*SOLID SECTION, ELSET=EALL, MATERIAL=M
*STEP
*STATIC
*BOUNDARY
HELD,1,3
*CLOAD
""" + "\n".join(lines) + "\n*NODE FILE\nU,RF\n*EL FILE\nS\n*END STEP\n"
        r = self.result = uei.calculix(deck, name)
        self.stress_map, self.move = r.von_mises(), r.last("DISP")
        place = {int(n): i for i, n in enumerate(r.ids)}
        grip = np.array([place[int(tags[n])] for n in held if int(tags[n]) in place])
        # Where a face is held perfectly still the calculated stress grows without end, so that narrow strip is reported apart.
        from scipy.spatial import cKDTree
        near = cKDTree(r.xyz[grip]).query(r.xyz)[0] < 0.75 * size
        free = np.where(near, 0, np.nan_to_num(self.stress_map))
        self.size, self.stress, self.stress_at = size, float(free.max()), r.xyz[int(free.argmax())]
        self.stress_grip = float(np.nan_to_num(self.stress_map)[near].max()) if near.any() else 0.0
        self.movement = float(np.nanmax(np.linalg.norm(self.move, axis=1)))
        self.safety = self.strength / max(self.stress, 1e-9)
        self.reaction = r.last("FORC")[grip].sum(0)
        self.push, self.nodes = total, len(tags)
        return self

    # ---------- Showing it ----------

    def report(self, safety=1.5, movement=None, refine=True):
        """Results, checks and assumptions. safety is the factor wanted on yield, movement the largest movement allowed in m."""
        uei._need(self.result, "call solve first")
        if getattr(self, "plate", None):
            uei.result("Plate thickness", self.plate, "mm")
        uei.result("Highest stress", round(self.stress / 1e6, 1), "MPa")
        uei.result("Safety factor", round(self.safety, 2))
        uei.result("Largest movement", float(f"{self.movement * 1000:.3g}"), "mm")
        uei.result("Mass", float(f"{self.mass:.3g}"), "kg")
        uei.check("Strong enough", self.safety >= safety, f"{self.stress / 1e6:.0f} MPa against a yield strength of {self.strength / 1e6:.0f} MPa gives a factor of {self.safety:.2f}, and {safety:g} is wanted")
        if movement:
            uei.check("Stiff enough", self.movement <= movement, f"It moves {self.movement * 1000:.3g} mm, limit {movement * 1000:.3g} mm")
        off = float(np.linalg.norm(self.reaction + self.push) / np.linalg.norm(self.push))
        uei.check("The support carries the whole load", off < 0.01, f"The held face pushes back with {np.linalg.norm(self.reaction):.4g} N against {np.linalg.norm(self.push):.4g} N of load")
        if refine:
            fine, rough = (self.movement, self.stress), getattr(self, "rough", None)
            if not rough:  # A search for the lightest part has already tried this one with larger elements.
                keep = {k: v for k, v in self.__dict__.items()}
                try:
                    self.solve(self.size * 1.4, name="coarser_mesh")
                    rough = (self.movement, self.stress)
                finally:
                    self.__dict__.update(keep)
            d = [abs(a - b) / a for a, b in zip(fine, rough)]
            uei.check("The answer does not depend on the mesh", d[0] < 0.05 and d[1] < 0.15, f"With larger elements the movement changes by {d[0]:.1%} and the highest stress by {d[1]:.1%}. Limits 5% and 15%")
        uei.step("Safety factor", "yield strength / highest von Mises stress", round(self.safety, 2))
        uei.step("Mass", "volume × density", float(f"{self.mass:.3g}"), "kg")
        uei.step("Simulation", "second-order solid elements, small movements, elastic material", f"{self.nodes:,} nodes")
        uei.assume(f"{self.material}: stiffness {self.E / 1e9:.0f} GPa, yield strength {self.strength / 1e6:.0f} MPa, density {self.density:.0f} kg/m³")
        uei.assume("The held face cannot move at all. Bolts, welds, the wall behind it, fatigue and impact are not included")
        if self.stress_grip > self.stress * 1.05:
            uei.assume(f"Right at the edge of the held face the simulation shows {self.stress_grip / 1e6:.0f} MPa. That comes from holding it perfectly still, so it is not counted, but the real fastening needs its own check")

    def show(self, title="Stress in the part"):
        """The part in 3D, coloured by stress and bent the way it moves."""
        uei._need(self.result, "call solve first")
        self.result.show(title, values=np.minimum(np.nan_to_num(self.stress_map), max(self.stress, 1.0)) / 1e6, unit="MPa", displacement=self.move)

    def drawing(self, title="Part", inputs=None, note=None, sizes=()):
        """Front, top and side views with the overall sizes. inputs={"x": key, "y": key, "z": key} makes those sizes editable.
        The front view looks at the outline of the first plate, or along y when there is none.
        sizes adds dimensions to it: [((x, y, z), (x, y, z), "input key or None"), ...]."""
        if not hasattr(self, "edges"):
            self._build()
        inputs = dict(inputs or {})
        size = np.maximum(self.high - self.low, 1e-6)
        A, B = {"xy": (0, 1), "xz": (0, 2), "yz": (1, 2)}[next((i[3] for i in self.solids if i[0] == "plate"), "xz")]
        C = 3 - A - B
        extra = []
        for p, q, key in sizes:
            p, q = [np.array([e[A], e[B]] if len(e) == 3 else e, float) for e in (p, q)]
            axis = next((n for k, n in ((0, A), (1, B)) if abs(abs(p[k] - q[k]) - size[n]) < 1e-6 and abs(p[1 - k] - q[1 - k]) < 1e-6), None)
            if axis is None:
                extra.append((p, q, key))
            elif key:
                inputs.setdefault("xyz"[axis], key)
        s = uei.sheet(title)
        gap = 34
        scale = min((392 - gap * 3) / (size[A] + size[C]), (262 - gap * 3) / (size[B] + size[C]))
        scale = min(scale, 0.62 * 262 / size[B], 0.62 * 392 / size[A])
        if uei.BRAND == "Nucle":  # A usual scale, such as 1:10.
            from sheets import SCALES
            ratio = next((n for n in SCALES if 1000 / n <= scale * 1.0001), SCALES[-1])
            scale = 1000 / ratio
            s.scales.append(f"1:{ratio:g}" if ratio >= 1 else f"{1 / ratio:g}:1")
        w, d, h = size[A] * scale, size[C] * scale, size[B] * scale
        left, low = 14 + gap, 34 + gap
        if (d + low + gap + h) < 240:
            low += (240 - (d + low + gap + h)) / 2
        views = [("Front", A, B, left, low + d + gap), ("Top", A, C, left, low), ("Side", C, B, left + w + gap * 1.5, low + d + gap)]
        for name, a, b, x0, y0 in views:
            seen = set()
            for e in self.edges:
                pts = [(x0 + (p[a] - self.low[a]) * scale, y0 + (p[b] - self.low[b]) * scale) for p in e]
                ends = tuple(sorted((tuple(np.round(pts[0], 1)), tuple(np.round(pts[-1], 1)))))
                mark = (ends, tuple(np.round(pts[len(pts) // 2], 1)))
                if mark in seen or max(math.dist(pts[0], q) for q in pts) < 0.05:
                    continue
                seen.add(mark)
                flat = np.ptp(np.array(pts), axis=0)
                if len(pts) > 2 and flat.min() < 0.02:  # A circle seen from its edge is a line.
                    pts = [min(pts), max(pts)]
                s.poly(pts, closed=False, part="hole" if any(dash and np.all(np.abs(np.linalg.norm((e - c) - ((e - c) @ u)[:, None] * u, axis=1) - r) < 1e-6 + r * 1e-4) for c, _, u, r, dash in self.sides) else None)
            for p, q, u, r, dash in self.sides:
                along, across = np.array([u[a], u[b]]), np.array([-u[b], u[a]])
                if np.linalg.norm(along) > 0.999:
                    for k in (-r, r):
                        s.poly([(x0 + (e[a] - self.low[a] + across[0] * k) * scale, y0 + (e[b] - self.low[b] + across[1] * k) * scale) for e in (p, q)], "hidden" if dash else "outline", closed=False, part="hole" if dash else None)
            sizes_here = {}
            for p, q, u, r, dash in self.sides:
                if uei.BRAND == "Nucle" and abs(u[a]) + abs(u[b]) < 1e-6:  # Center lines through everything round.
                    cx, cy, far = x0 + (p[a] - self.low[a]) * scale, y0 + (p[b] - self.low[b]) * scale, r * scale + 2.5
                    s.line(cx - far, cy, cx + far, cy, layer="center")
                    s.line(cx, cy - far, cx, cy + far, layer="center")
                if dash and abs(u[a]) + abs(u[b]) < 1e-6:
                    sizes_here.setdefault(round(r, 6), []).append(p)
            for k, (r, at) in enumerate(sizes_here.items()):  # Name each hole size once, beside the lowest hole.
                x, y = min(((x0 + (c[a] - self.low[a]) * scale, y0 + (c[b] - self.low[b]) * scale) for c in at), key=lambda c: (c[1], -c[0]))
                edge = x0 + size[a] * scale
                s.line(x + r * scale * .75, y - r * scale * .75, edge + 5, y - r * scale * .75 - 4 - 7 * k, layer="dim")
                s.text(edge + 6, y - r * scale * .75 - 5 - 7 * k, (f"{len(at)} × " if len(at) > 1 else "") + f"Ø{r * 2000:.4g}", 3, layer="dim", part="hole size")
            s.place(name, (x0 - gap / 2, y0 - gap / 2, x0 + size[a] * scale + gap / 2, y0 + size[b] * scale + gap / 2), x0 - self.low[a] * scale, y0 - self.low[b] * scale, scale, ("xyz"[a], "xyz"[b]))
            s.text(x0 + size[a] * scale / 2, y0 + size[b] * scale + 7, name, size=3, anchor="middle", bold=True)
        mm = lambda v: f"{v * 1000:.4g}"
        x0, y0 = views[0][3], views[0][4]
        s.dim((x0, y0), (x0 + w, y0), -9, mm(size[A]), input=inputs.get("xyz"[A]))
        s.dim((x0, y0), (x0, y0 + h), 11, mm(size[B]), input=inputs.get("xyz"[B]))
        middle = np.array([x0 + w / 2, y0 + h / 2])
        for p, q, key in extra:
            u, v = [np.array([x0 + (e[0] - self.low[A]) * scale, y0 + (e[1] - self.low[B]) * scale]) for e in (p, q)]
            left_of = np.array([-(v - u)[1], (v - u)[0]])
            s.dim(tuple(u), tuple(v), 6 if left_of @ ((u + v) / 2 - middle) >= 0 else -6, mm(math.dist(p, q)), input=key)
        x1, y1 = views[1][3], views[1][4]
        s.dim((x1, y1), (x1, y1 + d), 11, mm(size[C]), input=inputs.get("xyz"[C]))
        s.note(note or f"Sizes in mm. {self.material}, " + (f"{self.plate:g} mm plate, " if getattr(self, "plate", None) else "") + f"{self.mass:.3g} kg.")
        s.done()


PLATES = (3, 4, 5, 6, 8, 10, 12, 15, 16, 18, 20, 22, 25, 30, 35, 40, 50, 60)  # Usual steel plate thicknesses in mm.


def lightest(build, options=PLATES, safety=1.5, movement=None):
    """The first option that is safe, from a list that goes from weakest to strongest. build(option) gives a Part with its loads.
    Left out, options are the usual plate thicknesses in mm.
    It halves the list each time, so a long list needs only a few simulations."""
    if callable(options):  # Designs saved earlier give the list first.
        build, options = options, build
    usual = tuple(options) == PLATES
    if usual:  # The person can always choose the thickness themselves.
        made = next((i for i in uei._inputs if i["key"] == "plate_thickness"), None)
        chosen = made["value"] if made else uei.input("Plate thickness", "Automatic", "mm", choices=["Automatic", *PLATES], group="Sizes")
        if chosen in PLATES:
            options = [chosen]
    options, done = list(options), {}
    uei._need(options, "give at least one option")

    def good(i):
        if i not in done:
            done[i] = build(options[i]).solve(name="trial", rough=1.4)
        return done[i].safety >= safety and (not movement or done[i].movement <= movement)
    low, high = 0, len(options) - 1
    sizes = options if all(isinstance(o, (int, float)) and o > 0 for o in options) else None
    guess = high // 2
    while low < high:
        guess = min(max(guess, low), high - 1)
        low, high, last = (low, guess, guess) if good(guess) else (guess + 1, high, guess)
        guess = (low + high) // 2
        if sizes:  # Stress falls with the square of a thickness and movement with its cube, which tells where to look next.
            need = sizes[last] * max((safety / done[last].safety) ** .5, (done[last].movement / movement) ** (1 / 3) if movement else 0)
            guess = next((i for i, o in enumerate(sizes) if o >= need * .995), high)
    # The trials use larger elements to be quick. The chosen size is simulated properly, and moves up if that shows it is not safe.
    while True:
        rough = done.get(low)
        done[low] = build(options[low]).solve()
        done[low].rough = (rough.movement, rough.stress) if rough else None
        if low == len(options) - 1 or good(low):
            break
        low += 1
    uei.table("Sizes simulated", ["Option", "Mass, kg", "Stress, MPa", "Safety factor", "Movement, mm"], [[str(options[i]), round(p.mass, 3), round(p.stress / 1e6, 1), round(p.safety, 2), float(f"{p.movement * 1000:.3g}")] for i, p in sorted(done.items())])
    done[low].option = options[low]
    done[low].plate = options[low] if usual else None
    return done[low]
