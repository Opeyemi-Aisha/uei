"""Ready-made engine for reinforced concrete to Eurocode 2 (EN 1992-1-1, recommended values). Lengths in mm, areas in mm², forces in kN, moments in kNm, strengths in MPa."""
import math

import numpy as np

import uei

BARS = (8, 10, 12, 16, 20, 25, 32, 40)
area = lambda d: math.pi * d * d / 4


class Concrete:
    """The materials: fck and fyk, with the partial factors and alpha_cc (0.85 for bending in many countries, 1.0 recommended)."""

    def __init__(self, fck=30, fyk=500, gamma_c=1.5, gamma_s=1.15, alpha=.85):
        uei._need(12 <= fck <= 50, "this engine is for fck from 12 to 50 MPa. Stronger concrete has other rules")
        self.fck, self.fyk, self.fcd, self.fyd, self.gc = fck, fyk, alpha * fck / gamma_c, fyk / gamma_s, gamma_c
        self.fctm, self.Ecm = .3 * fck ** (2 / 3), 22000 * ((fck + 8) / 10) ** .3

    def least(self, b, d):
        """The smallest tension steel of a beam or slab, mm² (9.2.1.1)."""
        return max(.26 * self.fctm / self.fyk, .0013) * b * d

    def bending(self, M, b, d, d2=50.0, most=.45):
        """Steel for a design moment M in a rectangle b wide with effective depth d. most is the largest x/d. Returns As, As2, x, z, K."""
        full = .8 * most * (1 - .4 * most)
        k = M * 1e6 / b / d ** 2 / self.fcd
        As2 = 0.0
        if k > full:
            s2 = min(self.fyd, 200e3 * .0035 * (1 - d2 / (most * d)))
            uei._need(s2 > 0, "the compression steel lies too deep to help. Make the beam deeper")
            As2, x = (k - full) * b * d ** 2 * self.fcd / s2 / (d - d2), most * d
            As = (.8 * x * b * self.fcd + As2 * s2) / self.fyd
        else:
            x = d * (1 - math.sqrt(1 - 2 * k)) / .8
            As = .8 * x * b * self.fcd / self.fyd
        return {"As": max(As, self.least(b, d)), "calculated": As, "As2": As2, "x": x, "z": d - .4 * x, "K": M * 1e6 / b / d ** 2 / self.fck, "least": self.least(b, d), "most": .04 * b * d / .9}

    def section(self, layers, h, width, N=0.0):
        """The moment that a section carries together with an axial force N in kN (compression positive), by strains. layers: [(depth from the top in mm, mm² of steel)].
        width is the width in mm, or a function of the depth, so that T-beams and circles work too. Returns M in kNm about mid-depth, x, and the strain of the lowest steel."""
        M, x, e, low, high = self._carry(layers, h, width, np.array([float(N)]))
        uei._need(low <= N <= high, f"the section cannot carry this axial force. It can carry {low:.0f} to {high:.0f} kN")
        return {"M": float(M[0]), "x": float(x[0]), "strain": float(e[0])}

    def _carry(self, layers, h, width, N):
        """section for many axial forces at once: the moments, x, the strains of the lowest steel, and the range of forces that is possible."""
        y, dy = (np.arange(600) + .5) * h / 600, h / 600
        w = np.array([width(v) for v in y]) if callable(width) else np.full(600, float(width))
        mid = np.sum(w * y) / np.sum(w)
        deep, As = np.array([l[0] for l in layers], float), np.array([l[1] for l in layers], float)
        curve = lambda e: np.where(e <= 0, 0, np.where(e < .002, self.fcd * (1 - (1 - np.minimum(e, .002) / .002) ** 2), self.fcd))

        def forces(x):
            x = x[:, None]
            # Above x = h the section is wholly in compression: the strain turns about 0.002 at 3/7 of the depth.
            strain = lambda v: np.where(x <= h, .0035 * (1 - v / x), .002 * (x - v) / np.where(x <= h, 1, x - 3 * h / 7))
            c, es = curve(strain(y)), strain(deep)
            place = np.clip(deep / dy - .5, 0, 599)
            i = np.minimum(place.astype(int), 598)
            beside = c[:, i] + (c[:, i + 1] - c[:, i]) * (place - i)
            s = np.clip(es * 200e3, -self.fyd, self.fyd) - beside
            return (c @ w * dy + s @ As) / 1e3, (c @ (w * (mid - y)) * dy + s @ (As * (mid - deep))) / 1e6, es.min(axis=1)
        lo, hi = np.full(len(N), 1e-3 * h), np.full(len(N), 60.0 * h)
        low, high = forces(np.array([1e-3 * h, 60 * h]))[0]
        for _ in range(60):
            x = np.sqrt(lo * hi)
            less = forces(x)[0] < N
            lo, hi = np.where(less, x, lo), np.where(less, hi, x)
        _, M, e = forces(x)
        return M, x, e, low, high

    def interaction(self, layers, h, width, points=40):
        """The N-M curve of a column: arrays N (kN) and M (kNm)."""
        total = sum(l[1] for l in layers)
        A = h * width if not callable(width) else sum(width((i + .5) * h / 600) for i in range(600)) * h / 600
        N = np.linspace(-.98 * total * self.fyd / 1e3, (.995 * A * self.fcd + total * (min(400, self.fyd) - self.fcd)) / 1e3, points)
        M, _, _, low, high = self._carry(layers, h, width, N)
        uei._need(low <= N[0] and N[-1] <= high, "the section is too small for its bars")
        return N, M

    def shear(self, V, b, d, As, N=0.0, h=None, fywk=None):
        """Shear of a beam or slab, V in kN and b the smallest width (6.2). N in kN, compression positive. Returns VRdc, whether links are needed, cot, links as Asw/s in mm²/m,
        their minimum, the largest spacing and VRdmax."""
        k, rho, s = min(2, 1 + math.sqrt(200 / d)), min(.02, As / b / d), min(.2 * self.fcd, N * 1e3 / b / (h or d / .9))
        plain = (max(.18 / self.gc * k * (100 * rho * self.fck) ** (1 / 3), .035 * k ** 1.5 * self.fck ** .5) + .15 * s) * b * d / 1e3
        nu, f, z, fw = .6 * (1 - self.fck / 250), self.fck / self.gc, .9 * d, (fywk or self.fyk) / 1.15
        most = lambda c: b * z * nu * f / (c + 1 / c) / 1e3
        cot = 2.5
        while cot > 1 and most(cot) < V:
            cot -= .01
        return {"VRdc": plain, "links": V > plain, "cot": max(cot, 1.0), "Asw/s": V * 1e6 / z / fw / max(cot, 1.0) if V > plain else 0.0, "least": .08 * math.sqrt(self.fck) / (fywk or self.fyk) * b * 1e3, "spacing": .75 * d, "VRdmax": most(1.0), "crushes": V > most(1.0)}

    def punching(self, V, d, c1, c2=None, rho=.005, beta=1.15, where="inside"):
        """Punching of a slab or footing round a column c1 by c2 (mm), at its face and at 2d (6.4). where is "inside", "edge" or "corner". rho is the mean steel ratio."""
        c2 = c2 or c1
        u0, u1 = {"inside": (2 * (c1 + c2), 2 * (c1 + c2) + 4 * math.pi * d), "edge": (min(c2 + 3 * d, c2 + 2 * c1), c2 + 2 * c1 + 2 * math.pi * d), "corner": (min(3 * d, c1 + c2), c1 + c2 + math.pi * d)}[where]
        k = min(2, 1 + math.sqrt(200 / d))
        return {"face": beta * V * 1e3 / u0 / d, "face_limit": .4 * .6 * (1 - self.fck / 250) * self.fck / self.gc, "u1": u1, "stress": beta * V * 1e3 / u1 / d, "limit": max(.18 / self.gc * k * (100 * min(rho, .02) * self.fck) ** (1 / 3), .035 * k ** 1.5 * self.fck ** .5)}

    def crack(self, M, b, h, d, As, bar, cover, long=True, creep=2.0):
        """Crack width in mm under the service moment M in kNm (7.3.4), with the steel stress of the cracked section."""
        n = 200e3 / (self.Ecm / (1 + creep) if long else self.Ecm)
        r = n * As / b / d
        x = d * (math.sqrt(r * r + 2 * r) - r)
        s = M * 1e6 / As / (d - x / 3)
        part = As / b / min(2.5 * (h - d), (h - x) / 3, h / 2)
        e = max((s - (.4 if long else .6) * self.fctm / part * (1 + 200e3 / self.Ecm * part)) / 200e3, .6 * s / 200e3)
        return {"width": (3.4 * cover + .425 * .8 * .5 * bar / part) * e, "stress": s, "x": x}

    def anchorage(self, bar, stress=None, good=True):
        """Basic anchorage length in mm (8.4) for a steel stress, or for the full design strength."""
        return bar / 4 * (stress or self.fyd) / (2.25 * (1 if good else .7) * min(1, (132 - bar) / 100) * .7 * self.fctm / self.gc)


def choose(As, b=None, cover=35, link=8, most=8):
    """Bars for an area: the smallest total that fits in one layer of a beam b wide. Returns (number, diameter, mm²)."""
    fits = [(n * area(d), n, d) for d in BARS[1:] for n in range(2, most + 1) if n * area(d) >= As and (b is None or 2 * (cover + link) + n * d + (n - 1) * max(d, 25) <= b)]
    uei._need(fits, "the bars do not fit in one layer. Make the beam wider, or use two layers with a smaller d")
    a, n, d = min(fits)
    return n, d, a


def mesh(As, spacings=(100, 125, 150, 175, 200, 250, 300)):
    """Bars at a spacing for an area in mm² for each metre of slab. Returns (diameter, spacing, mm²/m)."""
    a, d, s = min((area(d) * 1000 / s, d, s) for d in BARS for s in spacings if area(d) * 1000 / s >= As)
    return d, s, a
