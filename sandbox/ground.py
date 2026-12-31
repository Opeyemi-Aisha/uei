"""Ready-made engine for soil and foundations: bearing capacity, earth pressure, stress under loads, consolidation and slope stability.
Lengths in m, weights in kN/m³, stresses in kPa, angles in degrees."""
import math

import numpy as np

import uei

WATER = 9.81
rad = math.radians


def factors(phi, method="vesic"):
    """Nc, Nq and Ngamma."""
    if phi <= 0:
        return (5.7 if method == "terzaghi" else 5.14), 1.0, 0.0
    p, t = rad(phi), math.tan(rad(phi))
    if method == "terzaghi":
        Nq = math.exp(2 * (.75 * math.pi - p / 2) * t) / (2 * math.cos(math.pi / 4 + p / 2) ** 2)
        Ng = 2 * (Nq + 1) * t / (1 + .4 * math.sin(4 * p))  # Coduto's fit to Terzaghi's own values.
        return (Nq - 1) / t, Nq, Ng
    Nq = math.exp(math.pi * t) * math.tan(math.pi / 4 + p / 2) ** 2
    Ng = {"vesic": 2 * (Nq + 1) * t, "hansen": 1.5 * (Nq - 1) * t, "meyerhof": (Nq - 1) * math.tan(1.4 * p), "eurocode": 2 * (Nq - 1) * t}[method]
    return (Nq - 1) / t, Nq, Ng


def bearing(B, L=None, D=0.0, c=0.0, phi=0.0, gamma=18.0, gamma_sat=None, water=None, method="vesic", V=None, H=0.0, eB=0.0, eL=0.0):
    """Ultimate bearing capacity of a shallow foundation. L=None is a strip, L=B a square and L="circle" a circle of diameter B. water is the depth
    of the water table below the ground. V and H (kN, H along B) give the inclination, eB and eL the eccentricity. phi=0 means undrained, with c the undrained strength.
    Returns a dict: ultimate (kPa, gross), net, on the effective size B' and L', and the parts and factors."""
    method = method.lower()
    uei._need(method in ("vesic", "hansen", "meyerhof", "terzaghi", "eurocode"), 'method must be "vesic", "hansen", "meyerhof", "terzaghi" or "eurocode"')
    uei._need(B > 0 and D >= 0 and c >= 0 and 0 <= phi < 50, "give B in m, D in m, c in kPa and phi in degrees")
    circle, strip = L == "circle", L is None
    L = B if circle else 1e9 if strip else L
    B1, L1 = B - 2 * abs(eB), L - 2 * abs(eL)
    uei._need(B1 > 0 and L1 > 0, "the load stands outside the foundation")
    if B1 > L1 and not circle:
        B1, L1 = L1, B1
    Nc, Nq, Ng = factors(phi, method)
    sat = gamma_sat or gamma + 2
    dw = 1e9 if water is None else water
    q = gamma * D if dw >= D else gamma * dw + (sat - WATER) * (D - dw)
    under = gamma if dw >= D + B else sat - WATER + (gamma - sat + WATER) * max(0, dw - D) / B
    t, s, r = math.tan(rad(phi)), math.sin(rad(phi)), 0 if strip else B1 / L1
    sc = sq = sg = dc = dq = dg = ic = iq = ig = 1.0
    Kp = math.tan(math.pi / 4 + rad(phi) / 2) ** 2
    if method == "terzaghi":
        uei._need(not H, "Terzaghi's method has no inclined load. Use vesic, hansen, meyerhof or eurocode")
        sc, sg = (1.3, .6) if circle else (1, 1) if strip else (1.3, .8) if abs(r - 1) < 1e-9 else (1 + .3 * r, 1 - .2 * r)
    elif method == "meyerhof":
        sc, sq = 1 + .2 * Kp * r, 1 + .1 * Kp * r if phi >= 10 else 1
        dc, dq = 1 + .2 * math.sqrt(Kp) * D / B, 1 + .1 * math.sqrt(Kp) * D / B if phi >= 10 else 1
        sg, dg = sq, dq
    elif method == "eurocode":
        sq, sg = 1 + r * s, 1 - .3 * r
        sc = 1 + .2 * r if phi <= 0 else (sq * Nq - 1) / (Nq - 1)
    else:
        k = D / B if D <= B else math.atan(D / B)
        sq, sg = 1 + r * (t if method == "vesic" else s), max(.6, 1 - .4 * r)
        sc = 1 + r * (Nq / Nc if phi > 0 or method == "vesic" else .2)
        dq, dc = 1 + 2 * t * (1 - s) ** 2 * k, 1 + .4 * k
    if H:
        uei._need(V and V > 0, "an inclined load needs V as well as H")
        A, m = B1 * (L1 if not strip else 1), (2 + r) / (1 + r)
        if method == "meyerhof":
            a = math.degrees(math.atan(H / V))
            ic = iq = (1 - a / 90) ** 2
            ig = (1 - a / phi) ** 2 if phi > a else 0.0
        elif phi <= 0:
            uei._need(H <= A * c, f"the foundation slides: H is {H:.0f} kN and the ground holds {A * c:.0f} kN")
            ic = 1 - m * H / (A * c * Nc) if method != "eurocode" else .5 * (1 + math.sqrt(1 - H / (A * c)))
        else:
            iq = max(0.0, 1 - H / (V + A * c / t)) ** m
            ig, ic = max(0.0, 1 - H / (V + A * c / t)) ** (m + 1), iq - (1 - iq) / (Nc * t)
    parts = (c * Nc * sc * dc * ic, q * Nq * sq * dq * iq, .5 * under * B1 * Ng * sg * dg * ig)
    total = sum(parts)
    return {"ultimate": total, "net": total - q, "surcharge": q, "parts": parts, "B'": B1, "L'": L1 if not strip else math.inf, "Nc": Nc, "Nq": Nq, "Ngamma": Ng, "shape": (sc, sq, sg), "depth": (dc, dq, dg), "inclination": (ic, iq, ig)}


def pressure(phi, delta=0.0, slope=0.0, back=0.0, kh=0.0):
    """Earth pressure coefficients of Rankine, Coulomb and, with kh, Mononobe and Okabe. delta is the wall friction, slope the angle of the ground
    behind the wall, back the lean of the wall from the vertical. Returns active, passive, at_rest and, with kh, seismic."""
    p, d, b, a = map(rad, (phi, delta, slope, back))
    uei._need(slope <= phi, "the ground behind the wall is steeper than its friction angle, so it slides by itself")

    def active(w):
        inside = math.sin(p + d) * math.sin(max(p - w - b, 0)) / math.cos(d + a + w) / math.cos(b - a)
        return math.cos(p - w - a) ** 2 / (math.cos(w) * math.cos(a) ** 2 * math.cos(d + a + w) * (1 + math.sqrt(inside)) ** 2)
    under = 1 - math.sqrt(math.sin(p + d) * math.sin(p + b) / math.cos(d - a) / math.cos(b - a))
    out = {"active": active(0.0), "passive": math.cos(p + a) ** 2 / (math.cos(a) ** 2 * math.cos(d - a) * under ** 2) if under > 0 else math.inf, "at_rest": 1 - math.sin(p),
           "rankine_active": math.tan(math.pi / 4 - p / 2) ** 2, "rankine_passive": math.tan(math.pi / 4 + p / 2) ** 2}
    if kh:
        out["seismic"] = active(math.atan(kh))
    return out


def stress(q, B, L, z, x=0.0, y=0.0):
    """Extra vertical stress at depth z under a flexible rectangle B by L with pressure q, by Boussinesq (Newmark). x and y are measured from its centre."""
    def corner(b, l):
        if b * l == 0 or z <= 0:
            return .25 * np.sign(b * l) if z <= 0 else 0.0
        m, n = abs(b) / z, abs(l) / z
        v = m * m + n * n + 1
        a = math.atan2(2 * m * n * math.sqrt(v), v - m * m * n * n)
        return np.sign(b * l) / 4 / math.pi * (2 * m * n * math.sqrt(v) / (v + m * m * n * n) * (v + 1) / v + a)
    return float(q * sum(corner(B / 2 + i * x, L / 2 + j * y) for i in (1, -1) for j in (1, -1)))


def settlement(layers, added, preconsolidation=None):
    """Consolidation settlement in m. layers: dicts with thickness (m), stress (effective, kPa, in the middle), Cc, e0, and Cr if overconsolidated.
    added is the extra stress in the middle of each, kPa. preconsolidation gives the past pressure of each, kPa."""
    total = 0.0
    for i, l in enumerate(layers):
        s0, s1, k = l["stress"], l["stress"] + added[i], l["thickness"] / (1 + l["e0"])
        pc = max(s0, (preconsolidation or [s0] * len(layers))[i])
        total += k * (l.get("Cr", l["Cc"] / 6) * math.log10(min(s1, pc) / s0) + (l["Cc"] * math.log10(s1 / pc) if s1 > pc else 0))
    return total


def consolidated(Tv):
    """The part of the settlement that is over at the time factor Tv = cv t / d², where d is the longest way for the water. Terzaghi's exact series."""
    M = math.pi / 2 * (2 * np.arange(200) + 1)
    return float(1 - np.sum(2 / M ** 2 * np.exp(-M ** 2 * Tv))) if Tv > 0 else 0.0


def time_factor(U):
    """The time factor at which the part U, 0 to 1, of the settlement is over."""
    from scipy.optimize import brentq
    return brentq(lambda T: consolidated(T) - U, 1e-9, 5)


class Slope:
    """Slope stability by slices: Bishop's simplified method, with a search for the worst circle, and Fellenius beside it."""

    def __init__(self, ground, layers, water=None, load=None, kh=0.0):
        """ground: points (x, z) of the surface from left to right, the high side on either side. layers: from the top down, dicts with bottom (z, or a list
        of points, None for the last one), gamma, c and phi. water: points of the water table. load: (x from, x to, kPa). kh: earthquake coefficient."""
        self.ground, self.layers, self.water, self.load, self.kh = np.array(ground, float), layers, None if water is None else np.array(water, float), load, kh
        uei._need(len(ground) > 1 and np.all(np.diff(self.ground[:, 0]) >= 0), "give the points of the ground from left to right")
        self.right = self.ground[0, 1] > self.ground[-1, 1]  # It slides to the right.

    def _top(self, x):
        return np.interp(x, self.ground[:, 0], self.ground[:, 1])

    def circle(self, xc, zc, r, slices=100):
        """Bishop's and Fellenius' safety factors for one circle, or None if it does not cut a real piece off."""
        xs = np.linspace(max(self.ground[0, 0], xc - r), min(self.ground[-1, 0], xc + r), 801)
        base = zc - np.sqrt(np.maximum(r * r - (xs - xc) ** 2, 0))
        inside = self._top(xs) > base + 1e-9
        if not inside.any():
            return None
        runs = np.split(np.nonzero(inside)[0], np.nonzero(np.diff(np.nonzero(inside)[0]) > 1)[0] + 1)
        run = max(runs, key=len)
        a, b = xs[run[0]], xs[run[-1]]
        if b - a < .02 * np.ptp(self.ground[:, 0]) or max(self._top(a) - base[run[0]], self._top(b) - base[run[-1]]) > .06 * np.ptp(self.ground[:, 1]) + (r * r - (b - a) ** 2 / 4 > 0) * .02 * r:  # It must come out at the surface.
            return None
        edge = np.linspace(a, b, slices + 1)
        x, w = (edge[1:] + edge[:-1]) / 2, edge[1] - edge[0]
        z = zc - np.sqrt(np.maximum(r * r - (x - xc) ** 2, 1e-9))
        high, W, c, phi, top = self._top(x), np.zeros(slices), np.zeros(slices), np.zeros(slices), None
        top = high
        for l in self.layers:
            bottom = np.full(slices, -1e9) if l.get("bottom") is None else np.interp(x, *np.array(l["bottom"], float).T) if np.ndim(l["bottom"]) else np.full(slices, float(l["bottom"]))
            W += l["gamma"] * np.maximum(0, np.minimum(top, high) - np.maximum(bottom, z)) * w
            here = (z >= bottom) & (z < top + 1e-9)
            c, phi = np.where(here, l["c"], c), np.where(here, l["phi"], phi)
            top = np.minimum(top, bottom)
        if self.load:
            W += self.load[2] * w * ((x > self.load[0]) & (x < self.load[1]))
        u = np.zeros(slices)
        if self.water is not None:
            level = np.interp(x, self.water[:, 0], self.water[:, 1])
            u = WATER * np.maximum(0, level - z)
            W += WATER * w * np.maximum(0, level - high)  # Water that stands on the slope.
        sign = 1 if self.right else -1
        al = np.arcsin(np.clip((xc - x) * sign / r, -.9999, .9999))
        drive = np.sum(W * np.sin(al)) + self.kh * np.sum(W * (zc - (high + z) / 2)) / r
        if drive <= 1e-6 * np.sum(W):
            return None
        t = np.tan(np.radians(phi))
        plain = np.sum(c * w / np.cos(al) + np.maximum(0, W * np.cos(al) - u * w / np.cos(al)) * t) / drive
        F = max(plain, .05)
        for _ in range(200):
            m = np.cos(al) + np.sin(al) * t / F
            if np.any(m < .2):
                return None
            new = np.sum((c * w + np.maximum(0, W - u * w) * t) / m) / drive
            if abs(new - F) < 1e-8:
                break
            F = new
        return float(new), float(plain)

    def worst(self, grid=16):
        """Search for the circle with the smallest safety. Sets safety, fellenius, centre, radius."""
        from scipy.optimize import minimize
        g = self.ground
        H, x0, x1 = np.ptp(g[:, 1]), g[0, 0], g[-1, 0]
        steep = [i for i in range(len(g) - 1) if abs(g[i + 1, 1] - g[i, 1]) > .02 * H]
        toe, crest = (g[steep[-1] + 1], g[steep[0]]) if self.right else (g[steep[0]], g[steep[-1] + 1])
        mid, wide = (toe + crest) / 2, max(abs(crest[0] - toe[0]), H)
        value = lambda v: (lambda r: r[0] if r else 1e3)(self.circle(v[0], v[1], math.hypot(toe[0] - v[0], toe[1] - v[1]) + v[2]))
        found = sorted((value((x, z, d)), x, z, d) for x in np.linspace(mid[0] - 1.6 * wide, mid[0] + 1.6 * wide, grid) for z in np.linspace(crest[1] + .05 * H, crest[1] + 3.2 * wide, grid) for d in (0.0, .15 * H, .4 * H, .8 * H, 1.5 * H, -.2 * H))
        best = min((minimize(value, f[1:], method="Nelder-Mead", options={"xatol": 1e-3 * H, "fatol": 1e-6, "maxiter": 400}) for f in found[:6]), key=lambda r: r.fun)
        uei._need(best.fun < 900, "no circle cuts this slope. Give more level ground on both sides")
        self.centre, self.radius = (float(best.x[0]), float(best.x[1])), math.hypot(toe[0] - best.x[0], toe[1] - best.x[1]) + float(best.x[2])
        self.safety, self.fellenius = self.circle(*self.centre, self.radius)
        return self
