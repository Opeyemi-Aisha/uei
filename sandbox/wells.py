"""Ready-made engine for oil and gas wells and reservoirs, with the usual published correlations, in field units:
psia, °F, ft, STB/d, scf/STB, cP, mD. Gas gravity is relative to air."""
import math

import numpy as np
from scipy.optimize import brentq

import uei


# ---------- Gas ----------

def critical(gravity, CO2=0.0, H2S=0.0, N2=0.0):
    """Pseudo-critical temperature (°R) and pressure (psia) of natural gas: Sutton, with the correction of Wichert and Aziz."""
    hc = (gravity - 1.1767 * H2S - 1.5196 * CO2 - .9672 * N2) / (1 - H2S - CO2 - N2)
    T, P = 169.2 + 349.5 * hc - 74.0 * hc ** 2, 756.8 - 131.0 * hc - 3.6 * hc ** 2
    f = 1 - H2S - CO2 - N2
    T, P = f * T + 227.2 * N2 + 547.6 * CO2 + 672.4 * H2S, f * P + 493.1 * N2 + 1071 * CO2 + 1306 * H2S
    A = CO2 + H2S
    e = 120 * (A ** .9 - A ** 1.6) + 15 * (H2S ** .5 - H2S ** 4)
    return T - e, P * (T - e) / (T + H2S * (1 - H2S) * e)


def z_factor(Ppr, Tpr):
    """Compressibility of natural gas by Dranchuk and Abou-Kassem, for reduced pressure and temperature."""
    uei._need(1.0 <= Tpr <= 3.2 and 0 <= Ppr <= 30, f"the gas correlation holds for a reduced temperature of 1 to 3 and a reduced pressure up to 30, not {Tpr:.2f} and {Ppr:.1f}")
    if Ppr <= 0:
        return 1.0
    a = (.3265, -1.07, -.5339, .01569, -.05165, .5475, -.7361, .1844, .1056, .6134, .7210)
    c1 = a[0] + a[1] / Tpr + a[2] / Tpr ** 3 + a[3] / Tpr ** 4 + a[4] / Tpr ** 5
    c2, c3 = a[5] + a[6] / Tpr + a[7] / Tpr ** 2, a[8] * (a[6] / Tpr + a[7] / Tpr ** 2)
    def f(z):
        r = .27 * Ppr / z / Tpr
        return z - (1 + c1 * r + c2 * r * r - c3 * r ** 5 + a[9] * (1 + a[10] * r * r) * r * r / Tpr ** 3 * math.exp(-a[10] * r * r))
    zs = np.geomspace(4.0, .05, 160)
    for hi, lo in zip(zs, zs[1:]):  # The highest root is the gas.
        if f(hi) * f(lo) <= 0:
            return brentq(f, lo, hi, xtol=1e-12)
    raise ValueError("no compressibility was found for this gas")


class Gas:
    """Natural gas. z, Bg (ft³/scf), density (lb/ft³) and viscosity (cP, Lee, Gonzalez and Eakin) at P psia and T °F."""

    def __init__(self, gravity, CO2=0.0, H2S=0.0, N2=0.0):
        self.gravity, (self.Tc, self.Pc) = gravity, critical(gravity, CO2, H2S, N2)

    def z(self, P, T):
        return z_factor(P / self.Pc, (T + 459.67) / self.Tc)

    def Bg(self, P, T):
        return .0282793 * self.z(P, T) * (T + 459.67) / P

    def density(self, P, T):
        return 28.9647 * self.gravity * P / self.z(P, T) / 10.7316 / (T + 459.67)

    def viscosity(self, P, T):
        M, R, r = 28.9647 * self.gravity, T + 459.67, self.density(P, T) / 62.428
        K, X = (9.379 + .01607 * M) * R ** 1.5 / (209.2 + 19.26 * M + R), 3.448 + 986.4 / R + .01009 * M
        return 1e-4 * K * math.exp(X * r ** (2.447 - .2224 * X))

    def pseudo(self, P, T, n=200):
        """Pseudo-pressure m(P), psia²/cP."""
        p = np.linspace(14.7, max(P, 14.8), n)
        y = np.array([2 * v / self.viscosity(v, T) / self.z(v, T) for v in p])
        return float(np.sum((y[1:] + y[:-1]) / 2 * np.diff(p)))


# ---------- Oil ----------

class Oil:
    """Black oil by Standing (default) or Vasquez and Beggs. api, gas gravity and Rsb, the gas in solution at the bubble point, scf/STB."""

    def __init__(self, api, gravity, Rsb, method="standing"):
        uei._need(method in ("standing", "vasquez"), 'method must be "standing" or "vasquez"')
        self.api, self.gas, self.Rsb, self.method, self.gravity = api, gravity, Rsb, method, 141.5 / (131.5 + api)
        self.k = (.0362, 1.0937, 25.724, 4.677e-4, 1.751e-5, -1.811e-8) if api <= 30 else (.0178, 1.187, 23.931, 4.670e-4, 1.1e-5, 1.337e-9)

    def bubble(self, T):
        """Bubble point, psia."""
        if self.method == "standing":
            return 18.2 * ((self.Rsb / self.gas) ** .83 * 10 ** (.00091 * T - .0125 * self.api) - 1.4)
        a, b, c = self.k[:3]
        return (self.Rsb / a / self.gas / math.exp(c * self.api / (T + 459.67))) ** (1 / b)

    def Rs(self, P, T):
        """Gas in solution, scf/STB."""
        if P >= self.bubble(T):
            return self.Rsb
        if self.method == "standing":
            return self.gas * ((P / 18.2 + 1.4) * 10 ** (.0125 * self.api - .00091 * T)) ** 1.2048
        a, b, c = self.k[:3]
        return a * self.gas * P ** b * math.exp(c * self.api / (T + 459.67))

    def compressibility(self, P, T):
        """Of the oil above its bubble point, 1/psi (Vasquez and Beggs)."""
        return (5 * self.Rsb + 17.2 * T - 1180 * self.gas + 12.61 * self.api - 1433) / 1e5 / P

    def Bo(self, P, T):
        """Formation volume factor, rb/STB."""
        pb = self.bubble(T)
        Rs = self.Rs(min(P, pb), T)
        if self.method == "standing":
            B = .9759 + .00012 * (Rs * math.sqrt(self.gas / self.gravity) + 1.25 * T) ** 1.2
        else:
            a, b, c = self.k[3:]
            k = (T - 60) * self.api / self.gas
            B = 1 + a * Rs + b * k + c * Rs * k
        return B * math.exp(-self.compressibility(P, T) * P * math.log(P / pb)) if P > pb else B

    def viscosity(self, P, T):
        """cP: Beggs and Robinson, and Vasquez and Beggs above the bubble point."""
        pb = self.bubble(T)
        Rs = self.Rs(min(P, pb), T)
        dead = 10 ** (10 ** (3.0324 - .02023 * self.api) * T ** -1.163) - 1
        live = 10.715 * (Rs + 100) ** -.515 * dead ** (5.44 * (Rs + 150) ** -.338)
        return live * (P / pb) ** (2.6 * P ** 1.187 * math.exp(-11.513 - 8.98e-5 * P)) if P > pb else live

    def density(self, P, T):
        """lb/ft³."""
        return (62.428 * self.gravity + .0136 * self.gas * self.Rs(P, T)) / self.Bo(P, T)


# ---------- Flow into the well, and up it ----------

def productivity(k, h, mu, Bo, re, rw, skin=0.0, steady=False):
    """Productivity index of an oil well, STB/d for each psi: k in mD, h, re and rw in ft."""
    return .00708 * k * h / mu / Bo / (math.log(re / rw) - (0 if steady else .75) + skin)


def inflow(J, Pr, Pb=0.0, points=60):
    """Flowing pressure and rate of an oil well: a straight line above the bubble point and Vogel's curve below it. Returns pwf, q, and the largest rate."""
    f = lambda p: J * (Pr - p) if p >= Pb else J * max(Pr - Pb, 0) + J * min(Pb, Pr) / 1.8 * (1 - .2 * p / min(Pb, Pr) - .8 * (p / min(Pb, Pr)) ** 2)
    p = np.linspace(Pr, 0, points)
    q = np.array([f(v) for v in p])
    return p, q, float(q[-1])


class Tubing:
    """Pressure along a well or pipe with oil, water and gas, by Beggs and Brill with Payne's correction. depth in ft along the pipe, d the inside diameter in inches,
    angle from the horizontal (90 is a vertical well). T_top and T_bottom in °F. oil is an Oil, gas a Gas, GOR in scf/STB, cut the water cut 0 to 1."""

    def __init__(self, oil, gas, GOR, cut, depth, d, T_top, T_bottom, angle=90.0, roughness=.0006, water_gravity=1.05, tension=28.0):
        self.__dict__.update(oil=oil, gas=gas, GOR=GOR, cut=cut, depth=depth, d=d / 12, T1=T_top, T2=T_bottom, angle=angle, e=roughness / d, gw=water_gravity, tension=tension)

    def gradient(self, P, T, q, up=True):
        """psi/ft, the liquid held up and the flow pattern, at a total liquid rate q in STB/d."""
        o, g, A = self.oil, self.gas, math.pi / 4 * self.d ** 2
        qo, qw = q * (1 - self.cut), q * self.cut
        free = max(qo * (self.GOR - o.Rs(P, T)), 0.0)
        vo, vw = qo * o.Bo(P, T) * 5.614583 / 86400 / A, qw * 5.614583 / 86400 / A
        vsl, vsg = vo + vw, free * g.Bg(P, T) / 86400 / A
        vm, fo = vsl + vsg, vo / max(vo + vw, 1e-30)
        rl, rg = o.density(P, T) * fo + 62.428 * self.gw * (1 - fo), g.density(P, T)
        ml = o.viscosity(P, T) * fo + math.exp(1.003 - 1.479e-2 * T + 1.982e-5 * T * T) * (1 - fo)
        lam, Fr = vsl / vm, vm * vm / 32.174 / self.d
        L1, L2, L3, L4 = 316 * lam ** .302, 9.252e-4 * lam ** -2.4684, .1 * lam ** -1.4516, .5 * lam ** -6.738
        kind = "segregated" if (lam < .01 and Fr < L1) or (lam >= .01 and Fr < L2) else "transition" if lam >= .01 and L2 <= Fr <= L3 else "intermittent" if (.01 <= lam < .4 and L3 < Fr <= L1) or (lam >= .4 and L3 < Fr <= L4) else "distributed"
        s, th = 1 if up else -1, math.radians(self.angle)
        NLv = 1.938 * vsl * (rl / self.tension) ** .25

        def held(k):
            a, b, c = {"segregated": (.98, .4846, .0868), "intermittent": (.845, .5351, .0173), "distributed": (1.065, .5824, .0609)}[k]
            H0 = max(a * lam ** b / Fr ** c, lam)
            if up:
                C = 0.0 if k == "distributed" else (1 - lam) * math.log(max({"segregated": .011 * lam ** -3.768 * NLv ** 3.539 * Fr ** -1.614, "intermittent": 2.96 * lam ** .305 * NLv ** -.4473 * Fr ** .0978}[k], 1e-30))
            else:
                C = (1 - lam) * math.log(max(4.7 * lam ** -.3692 * NLv ** .1244 * Fr ** -.5056, 1e-30))
            psi = 1 + max(C, 0) * (math.sin(1.8 * s * th) - math.sin(1.8 * s * th) ** 3 / 3)
            return min(max(H0 * psi * (.924 if up else .685), 0 if not up else lam), 1.0)
        if vsg < 1e-9:
            H = 1.0
        elif kind == "transition":
            w = (L3 - Fr) / (L3 - L2)
            H = w * held("segregated") + (1 - w) * held("intermittent")
        else:
            H = held(kind)
        rs, rn, mn = rl * H + rg * (1 - H), rl * lam + rg * (1 - lam), ml * lam + g.viscosity(P, T) * (1 - lam)
        Re = 1488 * rn * vm * self.d / mn
        f = 64 / Re if Re < 2100 else (-2 * math.log10(self.e / 3.7065 - 5.0452 / Re * math.log10(self.e ** 1.1098 / 2.8257 + (7.149 / Re) ** .8981))) ** -2
        y = lam / H ** 2
        S = 0.0 if y <= 0 or abs(y - 1) < 1e-9 else math.log(2.2 * y - 1.2) if 1 < y < 1.2 else (lambda n: n / (-.0523 + 3.182 * n - .8725 * n ** 2 + .01853 * n ** 4))(math.log(y))
        fr = f * math.exp(min(S, 5)) * rn * vm * vm / 2 / 32.174 / self.d
        return (rs * math.sin(th) * s + fr * s) / 144 / (1 - min(rs * vm * vsg / 32.174 / 144 / P, .9)), H, kind

    def bottom(self, q, P_top, steps=60):
        """Pressure at the bottom for a rate and a pressure at the top. Also keeps the profile in self.depths and self.pressures."""
        P, h = P_top, self.depth / steps
        self.depths, self.pressures = [0.0], [P]
        for i in range(steps):
            T = self.T1 + (self.T2 - self.T1) * (i + .5) / steps
            k1 = self.gradient(P, T, q)[0]
            P += h * self.gradient(P + h * k1 / 2, T, q)[0]
            self.depths.append((i + 1) * h); self.pressures.append(P)
        return P

    def operating(self, J, Pr, P_top, Pb=None):
        """Where the well flows by itself: the rate and the bottom pressure at which inflow and tubing agree. None if it does not flow."""
        Pb = min(self.oil.bubble(self.T2), Pr) if Pb is None else Pb
        p, q, most = inflow(J, Pr, Pb, 400)
        at = lambda r: float(np.interp(r, q, p))
        rates = np.linspace(.02, .985, 40) * most
        gap = [at(r) - self.bottom(r, P_top) for r in rates]
        for i in range(len(rates) - 1, 0, -1):
            if gap[i] <= 0 < gap[i - 1]:
                r = brentq(lambda v: at(v) - self.bottom(v, P_top), rates[i - 1], rates[i], xtol=1e-3)
                return r, self.bottom(r, P_top)
        return (float(rates[-1]), self.bottom(rates[-1], P_top)) if gap[-1] > 0 else None
