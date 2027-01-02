"""Shell and tube heat exchanger design without phase change: Bell-Delaware on the shell side, Gnielinski in the tubes,
a baffle-by-baffle simulation as an independent check, drawings and a 3D view. Temperatures are in °C, everything else in SI."""
import math

import numpy as np

import uei

SHELLS = (0.205, 0.257, 0.307, 0.337, 0.387, 0.438, 0.489, 0.540, 0.591, 0.635, 0.686, 0.737, 0.787, 0.838, 0.889, 0.940, 0.991, 1.067, 1.143, 1.219, 1.372, 1.524)
PIPES = {0.0266: '1"', 0.0409: '1.5"', 0.0525: '2"', 0.0779: '3"', 0.1023: '4"', 0.1541: '6"', 0.2027: '8"', 0.2545: '10"', 0.3048: '12"', 0.3366: '14"', 0.3874: '16"', 0.4382: '18"', 0.489: '20"', 0.591: '24"'}


def properties(fluid, celsius, pressure):
    """Density, specific heat, viscosity and conductivity. fluid is a CoolProp name, or a dict with rho, cp, mu and k."""
    if isinstance(fluid, dict):
        uei._need(all(fluid.get(k, 0) > 0 for k in ("rho", "cp", "mu", "k")), "a fluid given by hand needs rho (kg/m³), cp (J/kg·K), mu (Pa·s) and k (W/m·K)")
        return {k: float(fluid[k]) for k in ("rho", "cp", "mu", "k")}
    from CoolProp.CoolProp import PhaseSI, PropsSI
    uei._touched.add("CoolProp")
    T = celsius + 273.15
    try:
        phase = PhaseSI("T", T, "P", pressure, fluid)
        out = {n: PropsSI(k, "T", T, "P", pressure, fluid) for n, k in (("rho", "D"), ("cp", "C"), ("mu", "V"), ("k", "L"))}
    except ValueError as error:
        raise ValueError(f"CoolProp could not give properties of {fluid} at {celsius:.0f} °C and {pressure / 1e5:.1f} bar: {error}") from None
    return {**out, "phase": phase}


class ShellAndTube:
    """hot and cold: {"fluid": name or properties, "flow": kg/s, "in": °C, "out": °C, "pressure": Pa}.
    Give three of the two outlets and two flows, or all four if they balance. hot_in_tubes chooses the tube side.
    shell_diameter=None finds the smallest standard shell that does the job."""

    def __init__(self, hot, cold, hot_in_tubes=False, tube_od=0.01905, tube_wall=0.00211, tube_length=4.88, tube_k=16.0, pitch_ratio=1.25, layout=30, tube_passes=2, shells=1,
                 baffle_cut=0.25, baffle_spacing=None, fouling_tubes=0.00018, fouling_shell=0.00018, max_drop_tubes=70e3, max_drop_shell=70e3, margin=0.10, shell_diameter=None,
                 design_pressure=None, stress=118e6, corrosion=0.003, roughness=4.6e-5, tube_material="stainless steel", shell_material="carbon steel"):
        uei._need(layout in (30, 45, 90), "layout must be 30 (triangular), 45 or 90 (square)")
        uei._need(tube_passes in (1, 2, 4, 6, 8), "tube_passes must be 1, 2, 4, 6 or 8")
        uei._need(tube_od > 2 * tube_wall > 0 and pitch_ratio >= 1.25, "the tubes need a sensible wall, and a pitch ratio of at least 1.25")
        uei._need(0.15 <= baffle_cut <= 0.45, "baffle_cut must be between 0.15 and 0.45")
        self.__dict__.update({k: v for k, v in locals().items() if k not in ("self", "hot", "cold")})
        self.hot, self.cold = ({"pressure": 5e5, **s} for s in (hot, cold))
        self._balance()
        self.pitch, self.di, self.shells = pitch_ratio * tube_od, tube_od - 2 * tube_wall, int(shells)
        inner, outer = (self.hot, self.cold) if hot_in_tubes else (self.cold, self.hot)
        self.inner, self.outer = inner, outer
        tried = []
        good = lambda: self.excess >= margin and self.drop_tubes <= max_drop_tubes and self.drop_shell <= max_drop_shell
        options = [baffle_spacing] if baffle_spacing else (0.4, 0.3, 0.55, 0.75, 1.0)  # As a share of the shell diameter.
        for D in ([shell_diameter] if shell_diameter else SHELLS):
            for share in options:
                try:
                    self._rate(D, share if baffle_spacing else share * D)
                except ValueError:  # Too small for these tubes. Impossible temperatures are caught below.
                    if D == (shell_diameter or SHELLS[-1]):
                        raise
                    break
                tried.append((D, self.excess, self.drop_tubes, self.drop_shell, self.spacing))
                if good():
                    break
            if tried and good():
                break
        else:
            if shell_diameter:  # The size is given, so keep the best spacing for it.
                near = max(tried, key=lambda t: (t[3] <= max_drop_shell, t[1]))
                self._rate(shell_diameter, near[4])
            else:
                best = max(tried, key=lambda t: t[1])
                raise ValueError(f"No standard shell up to {SHELLS[-1] * 1000:.0f} mm does this duty within the pressure limits. The closest has {best[1]:.0%} spare area, {best[2] / 1000:.0f} kPa in the tubes and {best[3] / 1000:.0f} kPa in the shell. Try longer tubes, more shells in series, or a different number of passes")
        self._simulate()

    def _balance(self):
        h, c = self.hot, self.cold
        for name, s in (("hot", h), ("cold", c)):
            if "fluid" not in s and all(k in s for k in ("rho", "cp", "mu", "k")):
                s["fluid"] = {k: s[k] for k in ("rho", "cp", "mu", "k")}  # The four properties may also stand directly in the stream.
            uei._need("fluid" in s and s.get("in") is not None, f'the {name} stream needs "fluid" and "in"')
        mean = lambda s: (s["in"] + (s["out"] if s.get("out") is not None else s["in"])) / 2
        for _ in range(30):  # Properties depend on the outlet that is being found.
            for s in (h, c):
                s["props"] = properties(s["fluid"], mean(s), s["pressure"])
            loads = {n: s["flow"] * s["props"]["cp"] * abs(s["in"] - s["out"]) if s.get("flow") and s.get("out") is not None else None for n, s in (("hot", h), ("cold", c))}
            known = [n for n in loads if loads[n] and not (h if n == "hot" else c).get("found")]
            uei._need(known, "give the flow and outlet temperature of at least one stream")
            Q = loads[known[0]]
            if len(known) == 2:
                uei._need(abs(loads["hot"] - loads["cold"]) < 0.03 * Q, f"the two streams do not balance: hot gives {loads['hot'] / 1000:.0f} kW but cold takes {loads['cold'] / 1000:.0f} kW. Leave out one flow or outlet")
                break
            o, sign = (c, 1) if known[0] == "hot" else (h, -1)
            uei._need(o.get("flow") or o.get("out") is not None, "the other stream needs a flow or an outlet temperature")
            before = o.get("out") if o.get("found") == "out" else o.get("flow")
            if o.get("found") == "flow" or (o.get("out") is not None and not o.get("found")):
                o["flow"], o["found"] = Q / (o["props"]["cp"] * abs(o["out"] - o["in"])), "flow"
            else:
                o["out"], o["found"] = o["in"] + sign * Q / (o["flow"] * o["props"]["cp"]), "out"
            if before is not None and abs((o["out"] if o["found"] == "out" else o["flow"]) - before) < 1e-7:
                break
        self.duty = Q
        uei._need(h["out"] < h["in"] and c["out"] > c["in"], "the hot stream must cool down and the cold stream must warm up")
        a, b = h["in"] - c["out"], h["out"] - c["in"]
        uei._need(a > 0 and b > 0, f"these temperatures are impossible: hot goes {h['in']:.0f} to {h['out']:.0f} °C while cold goes {c['in']:.0f} to {c['out']:.0f} °C")
        self.lmtd = (a + b) / 2 if abs(a - b) < 1e-6 else (a - b) / math.log(a / b)
        for s in (h, c):
            uei._need(s["props"].get("phase") not in ("twophase",), "one stream boils or condenses. This engine is only for streams that stay liquid or gas")
            if not isinstance(s["fluid"], dict):
                ends = {properties(s["fluid"], t, s["pressure"])["phase"].replace("supercritical_", "") for t in (s["in"], s["out"])}
                uei._need(not ({"liquid", "gas"} <= ends), "one stream changes between liquid and gas. This engine is only for streams that stay liquid or gas. Raise its pressure or use another method")

    def _correction(self):
        if self.tube_passes == 1:
            return 1.0
        h, c = self.hot, self.cold
        R, P, N = (h["in"] - h["out"]) / (c["out"] - c["in"]), (c["out"] - c["in"]) / (h["in"] - c["in"]), self.shells
        if abs(R - 1) < 1e-6:
            R = 1.000001
        W = ((1 - P * R) / (1 - P)) ** (1 / N)
        P1 = (1 - W) / (R - W)
        S = math.sqrt(R * R + 1)
        d = 2 - P1 * (R + 1 + S)
        uei._need(d > 0, f"{N} shell{'s' if N > 1 else ''} with {self.tube_passes} tube passes cannot reach these temperatures, whatever the area. Use more shells in series, one tube pass, or more cold flow")
        return S / (R - 1) * math.log((1 - P1) / (1 - P1 * R)) / math.log((2 - P1 * (R + 1 - S)) / d)

    def _tubes(self, bundle):
        """Real tube positions inside the bundle circle, with gaps for the pass partitions."""
        p, r = self.pitch, bundle / 2 - self.tube_od / 2
        gap = 0 if self.tube_passes == 1 else max(0.016, 0)
        up, across = {30: (p * math.sqrt(3) / 2, p), 90: (p, p), 45: (p / math.sqrt(2), p * math.sqrt(2))}[self.layout]
        out = []
        for side in (1, -1):
            k = 0
            while True:
                y = side * (k * up + (up / 2 if self.tube_passes == 1 else (gap + self.tube_od) / 2))
                if abs(y) > r:
                    break
                shift = across / 2 if (k % 2 if self.layout != 90 else 0) else 0
                n = int((r + across) / across) + 1
                for i in range(-n, n + 1):
                    x = i * across + shift
                    if x * x + y * y <= r * r and (self.tube_passes < 4 or abs(x) > (gap + self.tube_od) / 2):
                        out.append((x, y))
                k += 1
        n = self.tube_passes
        if n < 2:
            return [(x, y, 0) for x, y in out]
        top, low = sorted((t for t in out if t[1] > 0), key=lambda t: t[0]), sorted((t for t in out if t[1] < 0), key=lambda t: -t[0])
        size = lambda half: max(1, math.ceil(len(half) / (n / 2)))
        return [(x, y, min(n // 2 - 1, i // size(top))) for i, (x, y) in enumerate(top)] + [(x, y, n // 2 + min(n // 2 - 1, i // size(low))) for i, (x, y) in enumerate(low)]

    def _rate(self, D, spacing):
        from ht.conv_tube_bank import Nu_Zukauskas_Bejan, baffle_correction_Bell, baffle_leakage_Bell, bundle_bypassing_Bell, dP_Zukauskas
        self.D = D
        L, od, di, pt = self.tube_length, self.tube_od, self.di, self.pitch
        otl = D - (0.012 + 0.004 * D)
        self.tubes = self._tubes(otl)
        n = self.count = len(self.tubes)
        uei._need(n >= 2 * self.tube_passes, f"a {D * 1000:.0f} mm shell is too small for {self.tube_passes} tube passes")
        t, s = self.inner["props"], self.outer["props"]

        # Tube side
        area = n / self.tube_passes * math.pi / 4 * di * di
        v = self.v_tubes = self.inner["flow"] / t["rho"] / area
        Re, Pr = t["rho"] * v * di / t["mu"], t["cp"] * t["mu"] / t["k"]
        self.Re_tubes = Re
        if Re < 2300:
            f = 64 / Re
            Nu = 3.66 + 0.0668 * di / L * Re * Pr / (1 + 0.04 * (di / L * Re * Pr) ** (2 / 3))
        else:
            f = (-1.8 * math.log10((self.roughness / di / 3.7) ** 1.11 + 6.9 / Re)) ** -2
            fs = (0.79 * math.log(max(Re, 3000)) - 1.64) ** -2
            Nu = fs / 8 * (max(Re, 3000) - 1000) * Pr / (1 + 12.7 * math.sqrt(fs / 8) * (Pr ** (2 / 3) - 1)) * (1 + (di / L) ** (2 / 3))
        self.h_tubes = Nu * t["k"] / di
        nozzle = lambda flow, rho: next((d for d in PIPES if rho * (flow / rho / (math.pi / 4 * d * d)) ** 2 < 2200), max(PIPES))
        self.nozzle_tubes, self.nozzle_shell = nozzle(self.inner["flow"], t["rho"]), nozzle(self.outer["flow"], s["rho"])
        vn = self.inner["flow"] / t["rho"] / (math.pi / 4 * self.nozzle_tubes ** 2)
        self.drop_tubes = self.shells * ((f * L / di + 2.5) * self.tube_passes * t["rho"] * v * v / 2 + 1.5 * t["rho"] * vn * vn / 2)

        # Shell side, Bell-Delaware
        self.end = max(0.12, self.nozzle_shell * 1.6)
        spacing = min(max(spacing, 0.05), L)
        self.baffles = max(1, round((L - 2 * self.end) / spacing) + 1)
        B = self.spacing = (L - 2 * self.end) / max(1, self.baffles - 1) if self.baffles > 1 else L / 2
        ctl = otl - od
        flow_pitch = pt / math.sqrt(2) if self.layout == 45 else pt
        Sm = B * ((D - otl) + ctl / flow_pitch * (pt - od))
        G = self.outer["flow"] / Sm
        self.v_shell, self.Re_shell = G / s["rho"], od * G / s["mu"]
        along = {30: pt * math.sqrt(3) / 2, 45: pt / math.sqrt(2), 90: pt}[self.layout]
        normal = {30: pt, 45: pt * math.sqrt(2), 90: pt}[self.layout]
        cut = self.baffle_cut
        rows = max(1, D / along * (1 - 2 * cut))
        window_rows = 0.8 / along * (D * cut - (D - ctl) / 2)
        angle_c = 2 * math.acos(max(-1, min(1, D / ctl * (1 - 2 * cut))))
        in_window = angle_c / (2 * math.pi) - math.sin(angle_c) / (2 * math.pi)
        angle_s = 2 * math.acos(1 - 2 * cut)
        Ssb = 0.00436 * D * 1000 * (3.1 + 0.004 * D * 1000) * (2 * math.pi - angle_s) / (2 * math.pi) / 1e6 * 360 / 360 * 2
        Ssb = math.pi * D * (0.0031 + 0.004 * D) / 2 * (2 * math.pi - angle_s) / (2 * math.pi)
        Stb = math.pi / 4 * ((od + 0.0008) ** 2 - od ** 2) * n * (1 - in_window)
        bypass = B * (D - otl) / Sm
        strips = max(1, round(rows / 6))
        Prs = s["cp"] * s["mu"] / s["k"]
        ideal = Nu_Zukauskas_Bejan(Re=self.Re_shell, Pr=Prs, tube_rows=max(1, round(rows)), pitch_parallel=along, pitch_normal=normal) * s["k"] / od
        laminar = self.Re_shell < 100
        self.J = {"window": baffle_correction_Bell(1 - 2 * in_window), "leakage": baffle_leakage_Bell(Ssb, Stb, Sm), "bypass": bundle_bypassing_Bell(bypass, strips, rows, laminar)}
        self.h_shell = ideal * float(np.prod(list(self.J.values())))
        rlm, rs = (Ssb + Stb) / Sm, Ssb / (Ssb + Stb)
        Rl = math.exp(-1.33 * (1 + rs) * rlm ** (0.8 - 0.15 * (1 + rs)))
        Rb = math.exp(-(4.5 if laminar else 3.7) * bypass * max(0, 1 - (2 * strips / rows) ** (1 / 3)))
        cross = dP_Zukauskas(self.Re_shell, max(1, round(rows)), normal, along, od, s["rho"], self.v_shell)
        Sw = math.pi / 4 * D * D * (angle_s / (2 * math.pi) - math.sin(angle_s) / (2 * math.pi)) - n * in_window * math.pi / 4 * od * od
        mw = self.outer["flow"] / math.sqrt(Sm * max(Sw, 1e-6))
        window = (2 + 0.6 * window_rows) * mw * mw / (2 * s["rho"])
        vs = self.outer["flow"] / s["rho"] / (math.pi / 4 * self.nozzle_shell ** 2)
        Nb = self.baffles
        self.drop_shell = self.shells * (((Nb - 1) * cross * Rb + Nb * window) * Rl + 2 * cross * (1 + window_rows / rows) * Rb + 1.5 * s["rho"] * vs * vs / 2)

        # Whole exchanger
        wall = od * math.log(od / di) / (2 * self.tube_k)
        self.U_clean = 1 / (1 / self.h_shell + wall + od / di / self.h_tubes)
        self.U = 1 / (1 / self.U_clean + self.fouling_shell + self.fouling_tubes * od / di)
        self.F = self._correction()
        self.area = math.pi * od * (L - 0.05) * n * self.shells
        self.area_needed = self.duty / (self.U * self.F * self.lmtd)
        self.excess = self.area / self.area_needed - 1
        P = self.design_pressure or max(1.1 * self.outer["pressure"], self.outer["pressure"] + 1.75e5)
        self.shell_pressure = P
        calc = P * (D / 2 + self.corrosion) / (self.stress * 0.85 - 0.6 * P) + self.corrosion
        self.wall = next((t / 1000 for t in (6, 8, 10, 12, 14, 16, 18, 20, 22, 25, 28, 32, 36, 40, 50, 60, 80, 100) if t / 1000 >= max(calc, 0.0079)), calc)
        self.sheet_thick = max(0.025, od, 1.0 * (D / 2) * math.sqrt(P / self.stress))
        metal = math.pi * (D + self.wall) * self.wall * (L + 0.9) * 1.25 + 2 * self.sheet_thick * math.pi / 4 * (D + 0.12) ** 2 + Nb * 0.006 * math.pi / 4 * D * D * 0.55
        self.mass = self.shells * 7850 * (metal + n * math.pi / 4 * (od * od - di * di) * L)

    def _simulate(self):
        """March through every baffle space and tube pass with plain energy balances. LMTD and F are not used."""
        n, passes, cells = self.shells, self.tube_passes, max(40, 4 * (self.baffles + 1))
        out, ins = self.outer, self.inner
        Co, Ci = out["flow"] * out["props"]["cp"], ins["flow"] * ins["props"]["cp"]
        UA = self.U * self.area / n / cells / passes
        size = cells + passes * cells
        # Unknown temperatures: shell side cell by cell, then each pass. Several shells in series run against each other.
        A, b0 = np.zeros((n * size, n * size)), np.zeros(n * size)
        for k in range(n):
            o, tube = k * size, lambda p, i: k * size + cells * (p + 1) + i
            for i in range(cells):
                A[o + i, o + i] = Co + UA * passes / 2
                prev = o + i - 1 if i else (o - size + cells - 1 if k else None)
                if prev is None:
                    b0[o + i] += (Co - UA * passes / 2) * out["in"]
                else:
                    A[o + i, prev] -= Co - UA * passes / 2
                for p in range(passes):
                    forward = (p % 2 == 1) if passes > 1 else False  # The first pass starts at the shell outlet end.
                    j, back = tube(p, i), (i - 1 if forward else i + 1)
                    if 0 <= back < cells:
                        before = tube(p, back)
                    elif p:
                        before = tube(p - 1, i)
                    else:
                        before = (k + 1) * size + cells * passes + (cells - 1 if passes > 1 else 0) if k + 1 < n else None
                    for row, sign in ((o + i, -1),):
                        A[row, j] += sign * UA / 2
                        if before is None:
                            b0[row] -= sign * UA / 2 * ins["in"]
                        else:
                            A[row, before] += sign * UA / 2
                    A[j, j] += Ci + UA / 2
                    if before is None:
                        b0[j] += (Ci - UA / 2) * ins["in"]
                    else:
                        A[j, before] -= Ci - UA / 2
                    A[j, o + i] -= UA / 2
                    if prev is None:
                        b0[j] += UA / 2 * out["in"]
                    else:
                        A[j, prev] -= UA / 2
        T = np.linalg.solve(A, b0)
        last = n * size - size
        self.profile = {"shell": [T[k * size:k * size + cells] for k in range(n)], "tubes": [[T[k * size + cells * (p + 1):k * size + cells * (p + 2)] for p in range(passes)] for k in range(n)]}
        self.real_duty = Co * abs(out["in"] - T[last + cells - 1])
        self.real_out_shell = float(T[last + cells - 1])
        first = self.profile["tubes"][0][-1]
        self.real_out_tubes = float(first[-1] if passes > 1 and passes % 2 == 0 else first[0])

    # ---------- What the person sees ----------

    @property
    def passes(self):
        return self.excess >= 0 and self.drop_tubes <= self.max_drop_tubes and self.drop_shell <= self.max_drop_shell

    def _name(self, s):
        return s.get("name") or (s["fluid"] if isinstance(s["fluid"], str) else "Fluid")

    def report(self):
        h, c = self.hot, self.cold

        uei.result("Heat moved", self.duty / 1000, "kW")
        uei.result("Shell diameter", self.D * 1000, "mm")
        uei.result("Tubes", str(self.count * self.shells), f"of {self.tube_length:g} m")
        uei.result("Heat transfer area", self.area, "m²")
        uei.result("Spare area", self.excess * 100, "%")
        uei.result("Overall coefficient U", self.U, "W/m²·K")
        uei.check("There is enough area", self.excess >= 0, f"{self.area:.1f} m² is provided and {self.area_needed:.1f} m² is needed. That is {self.excess:.0%} spare" + (". That is far more than needed, because the next smaller shell would lose too much pressure. Shorter tubes or fewer tube passes would save money" if self.excess > 0.5 else ""))
        uei.check("Pressure drop in the tubes", self.drop_tubes <= self.max_drop_tubes, f"{self.drop_tubes / 1000:.1f} kPa, limit {self.max_drop_tubes / 1000:.0f} kPa")
        uei.check("Pressure drop in the shell", self.drop_shell <= self.max_drop_shell, f"{self.drop_shell / 1000:.1f} kPa, limit {self.max_drop_shell / 1000:.0f} kPa")
        liquid = self.inner["props"]["rho"] > 300
        good = 0.8 <= self.v_tubes <= 3 if liquid else 3 <= self.v_tubes <= 35
        uei.check("Speed in the tubes is healthy", good, f"{self.v_tubes:.2f} m/s. " + ("Liquids should be between about 0.8 and 3 m/s: slower lets dirt settle, faster wears the tubes" if liquid else "Gases should be between about 3 and 35 m/s"))
        expect = self.duty if self.excess >= 0 else 0
        uei.check("A step-by-step simulation reaches the duty", self.real_duty >= 0.995 * expect if expect else False, f"Following both streams through every baffle space gives {self.real_duty / 1000:.0f} kW with fouled tubes, against {self.duty / 1000:.0f} kW required")
        uei.check("The temperature arrangement is efficient", self.F >= 0.75, f"Correction factor F is {self.F:.2f}. Below 0.75 the design becomes very sensitive")
        for s, n in ((h, "Hot"), (c, "Cold")):
            uei.step(f"{n} stream", "Q = m × cp × (T in − T out)", f"{s['flow']:.4g} kg/s of {self._name(s)}, {s['in']:.1f} to {s['out']:.1f} °C, cp {s['props']['cp']:.0f} J/kg·K")
        for row in (("Heat duty", "from the energy balance", self.duty / 1000, "kW"), ("Log mean temperature difference", "(ΔT1 − ΔT2) / ln(ΔT1 / ΔT2)", self.lmtd, "K"), ("Correction factor F", f"{self.shells} shell pass(es), {self.tube_passes} tube pass(es)", self.F, ""),
                    ("Reynolds number in the tubes", "ρ v d / μ", self.Re_tubes, ""), ("Heat transfer coefficient in the tubes", "Gnielinski" if self.Re_tubes >= 2300 else "Hausen, laminar flow", self.h_tubes, "W/m²·K"),
                    ("Reynolds number in the shell", "ρ v d / μ at the widest row", self.Re_shell, ""), ("Heat transfer coefficient in the shell", "Bell-Delaware with corrections " + ", ".join(f"{k} {v:.2f}" for k, v in self.J.items()), self.h_shell, "W/m²·K"),
                    ("Overall coefficient, clean", "1 / (1/ho + wall + do/(di hi))", self.U_clean, "W/m²·K"), ("Overall coefficient, fouled", "with fouling on both sides", self.U, "W/m²·K"), ("Area needed", "Q / (U F ΔTlm)", self.area_needed, "m²"),
                    ("Shell wall", "ASME VIII UG-27 with joint factor 0.85 and corrosion allowance, then the next plate size", self.wall * 1000, "mm")):
            uei.step(*row)
        uei.table("Data sheet", ["Item", "Shell side", "Tube side"], [["Fluid", self._name(self.outer), self._name(self.inner)], ["Flow, kg/s", self.outer["flow"], self.inner["flow"]], ["In, °C", self.outer["in"], self.inner["in"]], ["Out, °C", self.outer["out"], self.inner["out"]],
                  ["Density, kg/m³", self.outer["props"]["rho"], self.inner["props"]["rho"]], ["Viscosity, mPa·s", self.outer["props"]["mu"] * 1000, self.inner["props"]["mu"] * 1000], ["Speed, m/s", self.v_shell, self.v_tubes], ["Pressure drop, kPa", self.drop_shell / 1000, self.drop_tubes / 1000],
                  ["Fouling, m²·K/W", self.fouling_shell, self.fouling_tubes], ["Nozzles", PIPES[self.nozzle_shell], PIPES[self.nozzle_tubes]]])
        uei.table("Parts", ["Part", "Quantity", "Size", "Material"], [["Tubes", self.count * self.shells, f"{self.tube_od * 1000:.2f} mm outside, {self.tube_wall * 1000:.2f} mm wall, {self.tube_length:g} m long", self.tube_material], ["Shell", self.shells, f"{self.D * 1000:.0f} mm inside, {self.wall * 1000:.0f} mm wall", self.shell_material],
                  ["Baffles", self.baffles * self.shells, f"{self.baffle_cut:.0%} cut, {self.spacing * 1000:.0f} mm apart", self.shell_material], ["Tube sheets", 2 * self.shells, f"about {self.sheet_thick * 1000:.0f} mm thick", self.shell_material], ["Whole unit, empty", self.shells, f"about {self.mass / self.shells:.0f} kg each", ""]])
        uei.assume(f"Fouling resistance {self.fouling_shell:g} m²·K/W on the shell side and {self.fouling_tubes:g} in the tubes")
        uei.assume("Wall thickness is a first estimate from internal pressure only. Nozzle loads, tube sheet design, vibration and full code checks are not included")
        x = np.linspace(0, self.tube_length, len(self.profile["shell"][0]))
        lines = {f"{self._name(self.outer)} in the shell": self.profile["shell"][0], **{f"{self._name(self.inner)}, pass {p + 1}": self.profile["tubes"][0][p] for p in range(min(self.tube_passes, 6))}}
        uei.plot("Temperatures along the exchanger" + (" (first shell)" if self.shells > 1 else ""), x, lines, "Distance from the shell inlet, m", "°C")

    def drawing(self, title="Shell and tube heat exchanger", inputs=None):
        """General arrangement. inputs maps length, diameter, tubes, baffles to input keys, so they can be edited on the drawing."""
        k = inputs or {}
        D, L, w = self.D, self.tube_length, max(self.wall, 0.006)
        s = uei.sheet(title)
        head = max(0.45 * D, 0.2)
        v = s.view("Side view, shell cut open", (-head - .1 * L, -1.55 * D, L + head + .2 * L, 1.35 * D), box=(16, 148, 406, 284), unit="m")
        R = D / 2
        thick = max(w, 0.5 / v.scale)
        v.rect(0, -R - thick, L, thick, layer="steel", fill="mint", part="shell")
        v.rect(0, R, L, thick, layer="steel", fill="mint", part="shell")
        for side, x in ((-1, 0), (1, L)):  # Heads with their domed ends.
            far = head * .55
            arc = [(x + side * (far + head * .45 * math.cos(a)), (R + thick) * math.sin(a)) for a in np.linspace(math.pi / 2, -math.pi / 2, 17)]
            v.poly([(x, R + thick), *arc, (x, -R - thick)], layer="steel", fill="peach" if self.hot_in_tubes else "sky", part="head")
            t = max(self.sheet_thick, 0.8 / v.scale)
            v.rect(x - t / 2, -R - 2.2 * thick, t, 2 * R + 4.4 * thick, layer="steel", fill="butter", part="tube sheet")
        seen = sorted({round(y, 4) for _, y, _ in self.tubes}, reverse=True)
        gap = 1.5 / v.scale
        shown = []
        for y in seen:
            if not shown or shown[-1] - y >= max(gap, 1.6 * self.tube_od):
                shown.append(y)
        for y in shown:
            half = min(self.tube_od / 2, gap / 3)
            v.rect(0, y - half, L, 2 * half, layer="thin", fill="peach" if self.hot_in_tubes else "sky", part="tubes")
        for i in range(self.baffles):
            x = self.end + i * self.spacing if self.baffles > 1 else L / 2
            low, high = (-R, R - self.baffle_cut * D) if i % 2 == 0 else (-R + self.baffle_cut * D, R)
            t = max(.006, .5 / v.scale)
            v.rect(x - t / 2, low, t, high - low, layer="outline", fill="lilac", part="baffles")
        if self.tube_passes > 1:
            v.line(-head, 0, 0, 0, layer="steel")
        tone = lambda hot: "hot" if hot else "cold"
        def nozzle(x, up, d, label, into, hot, side=1):
            sign, y = (1 if up else -1), R + thick
            r, tall = max(d / 2, 1.2 / v.scale), .28 * D
            v.rect(x - r, y if up else -y - tall, 2 * r, tall, layer="steel", fill="rose" if hot else "sky", part="nozzle")
            v.rect(x - 1.6 * r, (y + tall) if up else -y - tall - .02 * D, 3.2 * r, .02 * D, layer="steel", fill="paper")
            a, b = sign * (y + tall + .05 * D), sign * (y + tall + .28 * D)
            v.arrow(x, b if into else a, x, a if into else b, layer=tone(hot))
            words = label.rsplit(", ", 1)
            for k, part in enumerate(words if len(label) > 14 else [label]):
                v.text(x + side * 1.7 * r, sign * (y + tall + .2 * D), part, side * 1.5, (1 if up else 1) - 5 * k, size=2.3, anchor="start" if side > 0 else "end", layer=tone(hot))
        shell_hot = not self.hot_in_tubes
        odd = self.baffles % 2
        nozzle(self.end * .5, True, self.nozzle_shell, f"{self._name(self.outer)} in, {self.outer['in']:.0f} °C", True, shell_hot)
        nozzle(L - self.end * .5, not odd, self.nozzle_shell, f"out, {self.outer['out']:.0f} °C", False, shell_hot, -1)
        # The tube side starts at the end where the shell side leaves.
        front, rear = L + head * .3, -head * .3
        nozzle(front, False, self.nozzle_tubes, f"{self._name(self.inner)} in, {self.inner['in']:.0f} °C", True, self.hot_in_tubes) if odd or True else None
        nozzle(front if self.tube_passes > 1 else rear, True, self.nozzle_tubes, f"out, {self.inner['out']:.0f} °C", False, self.hot_in_tubes)
        v.dim((0, -R), (L, -R), -30, f"{L:.2f} m tubes", input=k.get("length"))
        v.dim((-head, -R), (-head, R), 9, f"{D * 1000:.0f} mm", input=k.get("diameter"))
        if self.baffles > 1:
            a = self.end + (self.baffles // 2 - 1) * self.spacing if self.baffles > 2 else self.end
            v.dim((a, -R), (a + self.spacing, -R), -9, f"{self.spacing * 1000:.0f}", input=k.get("baffles"))
        c = s.view(f"Tube layout, {self.count} tubes", (-.56 * D, -.56 * D, .56 * D, .56 * D), box=(20, 34, 140, 150), unit="m")
        c.circle(0, 0, R + thick, layer="steel", fill="mint", part="shell")
        c.circle(0, 0, R, layer="steel", fill="paper", part="shell")
        colors = ("peach", "sky", "butter", "lilac", "mint", "rose")
        for x, y, p in self.tubes[:2500]:
            c.circle(x, y, self.tube_od / 2, layer="thin", fill=colors[p % 6], part="tubes")
        cut = R - self.baffle_cut * D
        half = math.sqrt(max(R * R - cut * cut, 0))
        c.line(-half, cut, half, cut, layer="hidden")
        c.text(half * .7, cut, f"baffle cut {self.baffle_cut:.0%}", 0, 1.6, size=2.1, layer="dim", input=k.get("cut"), anchor="middle")
        pit = s.view("Tube spacing", (-1.4 * self.pitch, -1.1 * self.pitch, 1.4 * self.pitch, 1.1 * self.pitch), box=(150, 70, 226, 146), unit="m")
        o = {30: [(0, 0), (1, 0), (.5, .866)], 90: [(0, 0), (1, 0), (0, 1), (1, 1)], 45: [(0, 0), (.707, .707), (-.707, .707), (0, 1.414)]}[self.layout]
        mx, my = sum(a for a, _ in o) / len(o), sum(b for _, b in o) / len(o)
        q = [((a - mx) * self.pitch, (b - my) * self.pitch) for a, b in o]
        for x, y in q:
            pit.circle(x, y, self.tube_od / 2, layer="steel", fill="peach" if self.hot_in_tubes else "sky", part="tubes")
            pit.circle(x, y, self.di / 2, layer="thin", fill="paper", part="tubes")
        pit.dim(q[0], q[1], -11, f"{self.pitch * 1000:.1f}", input=k.get("pitch"))
        rows = [("Heat moved", f"{self.duty / 1000:.0f} kW"), ("Area", f"{self.area:.1f} m²"), ("Tubes", f"{self.count}, {self.tube_od * 1000:.1f} × {self.tube_wall * 1000:.2f} mm"), ("Passes", f"{self.shells} shell, {self.tube_passes} tube"), ("Baffles", f"{self.baffles}, {self.baffle_cut:.0%} cut"), ("Shell wall", f"{self.wall * 1000:.0f} mm"),
                ("Pressure drop", f"{self.drop_shell / 1000:.0f} kPa shell, {self.drop_tubes / 1000:.0f} kPa tubes"), ("Weight, empty", f"about {self.mass / self.shells:.0f} kg")]
        for i, (a, b) in enumerate(rows):
            y = 138 - i * 11.4
            s.poly([(238, y - 3.4), (406, y - 3.4)], "thin", closed=False)
            s.text(240, y, a, 2.7)
            s.text(404, y, b, 2.7, "end", bold=True, input={"Tubes": k.get("tubes"), "Passes": k.get("passes")}.get(a))
        if self.shells > 1:
            s.note(f"{self.shells} identical shells in series. One is shown.")
        s.note("Tube rows are thinned out in the side view for clarity.")
        s.done()

    def show(self, title="The exchanger, coloured by temperature"):
        """3D view with part of the shell removed. Colours come from the simulation."""
        P, quads, val = [], [], []
        L, x = self.tube_length, np.linspace(0, self.tube_length, len(self.profile["shell"][0]))
        shell = lambda at: np.interp(at, x, self.profile["shell"][0])
        def pipe(cx, cy, r, sides, temp, a0=0.0, a1=2 * math.pi, cuts=14, ends=(0, L)):
            base = len(P)
            closed = a1 - a0 > 6.28
            angles = np.linspace(a0, a1, sides + 1)[: sides if closed else sides + 1]
            for i in range(cuts + 1):
                at = ends[0] + (ends[1] - ends[0]) * i / cuts
                for a in angles:
                    P.append((at, cx + r * math.cos(a), cy + r * math.sin(a)))
                    val.append(float(temp(min(max(at, 0), L))))
            k = len(angles)
            quads.extend((base + i * k + j, base + (i + 1) * k + j, base + (i + 1) * k + (j + 1) % k, base + i * k + (j + 1) % k) for i in range(cuts) for j in range(k if closed else k - 1))
        step = max(1, math.ceil(len(self.tubes) / 170))
        for t in self.tubes[::step]:
            pipe(t[0], t[1], self.tube_od / 2 * (1 if step == 1 else min(1.5, math.sqrt(step))), 6, lambda at, p=t[2]: np.interp(at, x, self.profile["tubes"][0][p]))
        pipe(0, 0, self.D / 2, 30, shell, math.radians(228), math.radians(452))
        for i in range(self.baffles):
            at = self.end + i * self.spacing if self.baffles > 1 else L / 2
            edge, sign = self.D / 2 - self.baffle_cut * self.D, (1 if i % 2 == 0 else -1)
            a = math.acos(edge / (self.D / 2))
            base = len(P)
            ring = np.linspace(math.pi / 2 + a, 2.5 * math.pi - a, 25)
            for r in (0.0, 1.0):
                for g in ring:
                    X, Y = self.D / 2 * .985 * math.cos(g), sign * self.D / 2 * .985 * math.sin(g)
                    P.append((at, X, Y) if r else (at, X, sign * edge))
                    val.append(float(shell(at)))
            quads.extend((base + j, base + j + 1, base + 26 + j, base + 25 + j) for j in range(24))
        uei.mesh(title, P, quads=quads, values=val, unit="°C")
