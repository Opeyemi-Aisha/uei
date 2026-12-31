"""How mixtures really boil, condense and dissolve, and how a distillation column separates them. Used by the plant simulator.

Water, alcohols and ammonia: NRTL for the liquid, with gases dissolved by Henry's law. Hydrocarbons and gases: Peng-Robinson.
Distillation: McCabe-Thiele on the real equilibrium curve for two substances, Fenske, Underwood and Gilliland for more.
Temperatures in K and pressures in bar.
"""
import functools
import math

import numpy as np
from scipy.optimize import brentq

import uei

POLAR = ("H2O", "CH3OH", "C2H5OH", "NH3")
# NRTL with alpha 0.3, tau = a + b / T, from fits to measured vapour-liquid equilibrium.
NRTL = {("CH3OH", "H2O"): (-.693, 172.987, 2.7322, -617.269), ("C2H5OH", "H2O"): (-.8009, 246.18, 3.4578, -586.0809)}
# Gases in water: mol/L atm at 25 °C, and how fast that falls with temperature, K (compilation of R. Sander).
WATER = {"CO2": (.034, 2400), "H2": (7.8e-4, 500), "CO": (9.5e-4, 1300), "N2": (6.1e-4, 1300), "O2": (1.3e-3, 1500), "CH4": (1.4e-3, 1700), "C2H6": (1.9e-3, 2400), "C2H4": (4.8e-3, 1800), "C3H8": (1.5e-3, 2700), "C3H6": (5.7e-3, 3000), "C4H10": (1.2e-3, 3100), "C5H12": (8e-4, 3400), "C6H6": (.16, 4100), "Ar": (1.4e-3, 1500), "He": (3.8e-4, 100), "H2S": (.10, 2100), "SO2": (1.3, 2900), "COS": (.022, 3000), "NO": (1.9e-3, 1500), "Cl2": (.092, 2000), "HCl": (1500, 2300)}
# Gases in the other liquids: mole fraction dissolved at 1 atm and 25 °C, and the same slope.
OTHERS = {"CH3OH": {"CO2": (6.4e-3, 1700), "H2": (1.6e-4, -500), "CO": (3.3e-4, 0), "N2": (2.4e-4, 0), "O2": (4.15e-4, 0), "CH4": (8.7e-4, 400), "Ar": (4.5e-4, 0), "He": (6e-5, -800), "C2H6": (4.2e-3, 1000), "H2S": (.03, 2000)},
          "C2H5OH": {"CO2": (6.3e-3, 1500), "H2": (2.07e-4, -500), "CO": (4.8e-4, 0), "N2": (3.6e-4, 0), "O2": (5.8e-4, 0), "CH4": (1.28e-3, 400), "Ar": (6.2e-4, 0), "He": (7.7e-5, -800)},
          "NH3": {"H2": (9.7e-5, -1000), "N2": (1.1e-4, -1000), "CH4": (5e-4, -300), "Ar": (2e-4, -700)}}
MORE = {"COS": (378.8, 63.5, .097), "HCl": (324.7, 83.1, .132), "Cl2": (417.0, 77.0, .069), "NO": (180.0, 64.8, .588), "He": (5.19, 2.27, -.39)}
KIJ = {("CO2", "CH4"): .092, ("CO2", "C2H6"): .132, ("CO2", "C3H8"): .124, ("CO2", "C4H10"): .133, ("CO2", "C5H12"): .122, ("N2", "CH4"): .031, ("N2", "C2H6"): .052, ("N2", "C3H8"): .085, ("N2", "C4H10"): .080, ("N2", "C5H12"): .100, ("N2", "CO2"): -.017, ("H2S", "CO2"): .097, ("H2S", "CH4"): .080, ("H2S", "C2H6"): .083, ("H2S", "C3H8"): .088, ("H2S", "C4H10"): .060, ("CO2", "C6H6"): .077, ("CH4", "C6H6"): .036}


def _plants():
    import plants
    return plants


@functools.lru_cache(200000)
def boiling_pressure(c, T):
    """The vapour pressure, bar, carried on in a straight line of its logarithm above the critical point, where a dissolved substance still pushes to leave."""
    p, Tc = _plants(), _known(c)[0]
    if T < .985 * Tc:
        return p.psat(c, T)
    a, b = .9 * Tc, .98 * Tc
    pa, pb = math.log(p.psat(c, a)), math.log(p.psat(c, b))
    return math.exp(min(pb + (pb - pa) * (1 / T - 1 / b) / (1 / b - 1 / a), 13))


def activity(x, T):
    """Activity coefficients of the liquids that mix with water. x holds their shares, which add up to 1."""
    cs = [c for c in x if x[c] > 0]
    tau = lambda i, j: (lambda a, b: a + b / T)(*(NRTL[i, j][:2] if (i, j) in NRTL else NRTL[j, i][2:] if (j, i) in NRTL else (0.0, 0.0)))
    t = {(i, j): tau(i, j) for i in cs for j in cs if i != j}
    G = {k: math.exp(-.3 * v) for k, v in t.items()}
    t.update({(i, i): 0.0 for i in cs})
    G.update({(i, i): 1.0 for i in cs})
    S = {j: sum(G[k, j] * x[k] for k in cs) for j in cs}
    C = {j: sum(t[m, j] * G[m, j] * x[m] for m in cs) / S[j] for j in cs}
    out = {i: math.exp(C[i] + sum(x[j] * G[i, j] / S[j] * (t[i, j] - C[j]) for j in cs)) if i in cs else 1.0 for i in x}
    if x.get("NH3", 0) > 0 and x.get("H2O", 0) > 0:  # Ammonia is held by water far more strongly than NRTL shows here. Fitted to Henry's constant and measured pressures.
        a, w = x["NH3"], x["H2O"]
        t = min(T, 390.0)
        A = math.log(.94 * math.exp(-4200 * (1 / t - 1 / 298.15)) / boiling_pressure("NH3", t))
        out["NH3"] *= math.exp(w * w * (A - .8 * a))
        out["H2O"] *= math.exp(a * a * (A - .4 + .8 * w))
    return out


def henry(c, x, T):
    """bar for each unit of mole fraction dissolved, in a mixture of the liquids in x."""
    t, total = min(T, 370.0), 0.0
    for s, share in x.items():
        if s != "H2O" and c in OTHERS.get(s, {}):
            k, slope = OTHERS[s][c]
            H = 1.01325 / k
        else:
            k, slope = WATER.get(c, (1e-3, 1500))
            H = 1.01325 * 55.34 / k
        total += share * math.log(H * math.exp(-slope * (1 / t - 1 / 298.15)))
    return math.exp(total)


def dissolving(c):
    """Heat given off when a gas dissolves, kJ/kmol, as a negative number."""
    return -8.314462618 * WATER.get(c, (0, 1500))[1]


def _rachford(z, K):
    """The part that is vapour, for given ratios of vapour to liquid."""
    f = lambda V: sum(z[c] * (K[c] - 1) / (1 + V * (K[c] - 1)) for c in z)
    if sum(z[c] * K[c] for c in z) <= 1 or f(0.0) <= 0:
        return 0.0
    if sum(z[c] / K[c] for c in z) <= 1 or f(1.0) >= 0:
        return 1.0
    return brentq(f, 0.0, 1.0, xtol=1e-14)


def _settle(z, ratios, x):
    """Repeat until the liquid that the ratios are worked out for is the liquid that they give."""
    V = 1.0
    for _ in range(200):
        K = {c: min(max(k, 1e-12), 1e12) for c, k in ratios(x).items()}
        V = _rachford(z, K)
        new = {c: z[c] / (1 + V * (K[c] - 1)) for c in z}
        total = sum(new.values())
        new = {c: v / total for c, v in new.items()}
        step = max(abs(new[c] - x.get(c, 0)) for c in z)
        x = new
        if step < 1e-11:
            break
    return V, x


@functools.lru_cache(60000)
def _flash(items, T, P, kind):
    z = dict(items)
    if kind == "polar":
        p = _plants()
        held = [c for c in z if c in POLAR]
        def ratios(x):
            base = sum(x.get(c, 0) for c in held) or 1e-30
            s = {c: x.get(c, 0) / base for c in held}
            g = activity(s, T)
            return {c: (g[c] * boiling_pressure(c, T) if c in held else henry(c, s, T)) / P for c in z}
        first = {c: z[c] / boiling_pressure(c, T) for c in held}
        total = sum(first.values())
        return _settle(z, ratios, {c: v / total for c, v in first.items()})
    return _pr(z, T, P)


@functools.lru_cache(None)
def _known(c):
    """Critical temperature, critical pressure and acentric factor."""
    if c in MORE:
        return MORE[c]
    from CoolProp.CoolProp import PropsSI
    f = _plants().FLUID[c]
    return PropsSI("Tcrit", f), PropsSI("pcrit", f) / 1e5, PropsSI("acentric", f)


def _fugacity(cs, T, P):
    """Fugacity coefficients of a mixture by Peng-Robinson, as a function of its composition, and Wilson's first guess of the ratios."""
    Tc, Pc, w = np.array([_known(c) for c in cs]).T
    k = np.array([[KIJ.get((a, b), KIJ.get((b, a), 0.0)) for b in cs] for a in cs])
    m = np.where(w < .491, .37464 + 1.54226 * w - .26992 * w * w, .379642 + w * (1.48503 + w * (-.164423 + .016666 * w)))
    a = .45724 * Tc ** 2 / Pc * (1 + m * (1 - np.sqrt(T / Tc))) ** 2 * P / T ** 2
    b = .0778 * Tc / Pc * P / T
    cross = np.sqrt(np.outer(a, a)) * (1 - k)

    def of(x, liquid):
        A, B, s = x @ cross @ x, x @ b, cross @ x
        r = np.roots([1, B - 1, A - 3 * B * B - 2 * B, -(A * B - B * B - B ** 3)])
        r = r[abs(r.imag) < 1e-8].real
        r = r[r > B]
        v = r.min() if liquid else r.max()
        return np.exp(b / B * (v - 1) - np.log(v - B) - A / (2.828427 * B) * (2 * s / A - b / B) * np.log((v + 2.414214 * B) / (v - .414214 * B))), v
    return of, Pc / P * np.exp(5.373 * (1 + w) * (1 - Tc / T)), Tc


def _pr(z, T, P):
    """Peng-Robinson flash. Returns the part that is vapour and the liquid's composition."""
    cs = list(z)
    Z = np.array([z[c] for c in cs])
    of, K, Tc = _fugacity(cs, T, P)
    V, x = 1.0, Z
    for n in range(300):
        V = _rachford(dict(enumerate(Z)), dict(enumerate(np.clip(K, 1e-12, 1e12))))
        x = Z / (1 + V * (K - 1)); x = x / x.sum()
        y = K * x; y = y / y.sum()
        new = of(x, True)[0] / of(y, False)[0]
        if np.max(np.abs(np.log(new / K))) < 1e-10:
            break
        K = new
        if np.max(np.abs(np.log(K))) < 1e-5:  # The two phases became the same, so there is only one.
            _, v = of(Z, True)
            return (0.0 if v < .3 and T < Z @ Tc else 1.0), z
    return V, dict(zip(cs, (float(v) for v in x)))


def liquid(n, T, P):
    """kmol/h of each substance that is liquid, for a mixture."""
    total = sum(n.values())
    z = {c: v / total for c, v in n.items() if v > 1e-12 * total}
    wet = sum(z.get(c, 0) for c in POLAR)
    if wet > 1e-6:
        kind = "polar" if wet > .003 or any(c in z for c in ("H2O", "CH3OH", "C2H5OH")) else "oil"
    else:
        kind = "oil"
    if kind == "oil" and max(_known(c)[0] for c in z) < .62 * T:  # Nothing here can condense.
        return {}
    V, x = _flash(tuple(sorted(z.items())), T, P, kind)
    return {c: x[c] * (1 - V) * total for c in z} if V < 1 - 1e-12 else {}


# ---------- Distillation ----------

def boiling(z, P, dew=False):
    """The temperature at which a liquid starts to boil, or at dew=True a vapour starts to condense, and the ratios there."""
    total = sum(z.values())
    z = {c: v / total for c, v in z.items() if v > 0}
    p = _plants()
    polar = any(c in POLAR for c in z)

    def K(T, x):
        if polar:
            s = {c: x.get(c, 0) for c in z if c in POLAR}
            base = sum(s.values()) or 1
            s = {c: v / base for c, v in s.items()}
            g = activity(s, T)
            return {c: (g[c] * boiling_pressure(c, T) if c in POLAR else henry(c, s, T)) / P for c in z}
        return ratios(x, T, P)
    def f(T):
        x = dict(z)
        if not dew:
            return math.log(sum(z[c] * k for c, k in K(T, x).items()))
        for _ in range(60):
            k = K(T, x)
            new = {c: z[c] / k[c] for c in z}
            total = sum(new.values())
            new = {c: v / total for c, v in new.items()}
            if max(abs(new[c] - x[c]) for c in z) < 1e-10:
                break
            x = new
        return -math.log(sum(z[c] / v for c, v in K(T, x).items()))
    top = max(_known(c)[0] for c in z)
    grid = np.linspace(max(150.0, .3 * top), .985 * top, 45)
    last = None
    for T in grid:
        v = f(T)
        if last and last[1] < 0 <= v:
            T = brentq(f, last[0], T, xtol=1e-8)
            return T, K(T, z)
        last = (T, v)
    raise ValueError(f"this mixture has no boiling point at {P:g} bar. Choose a lower pressure")


def ratios(x, T, P):
    """Peng-Robinson ratios of vapour to liquid next to a liquid x."""
    cs = list(x)
    X = np.array([x[c] for c in cs]); X = X / X.sum()
    of, K, _ = _fugacity(cs, T, P)
    low, first = of(X, True)[0], K
    for _ in range(100):
        y = K * X; y = y / y.sum()
        new = low / of(y, False)[0]
        done = np.max(np.abs(np.log(new / K))) < 1e-9
        K = new
        if done:
            break
    if np.max(np.abs(np.log(K))) < 1e-3:  # Too far from boiling for a vapour to exist beside it.
        K = first
    return dict(zip(cs, (float(v) for v in K)))


def curve(light, heavy, P, points=241):
    """The equilibrium of two substances at one pressure: liquid, vapour and temperature."""
    xs = .5 - .5 * np.cos(np.linspace(0, math.pi, points))
    ys, Ts = [], []
    p = _plants()
    for x in xs:
        x = min(max(float(x), 1e-9), 1 - 1e-9)
        if light in POLAR and heavy in POLAR:
            f = lambda T: (lambda g: x * g[light] * boiling_pressure(light, T) + (1 - x) * g[heavy] * boiling_pressure(heavy, T) - P)(activity({light: x, heavy: 1 - x}, T))
        else:
            f = lambda T: x * boiling_pressure(light, T) + (1 - x) * boiling_pressure(heavy, T) - P
        low, high = p.critical(light)[2] + .2, _known(heavy)[0] - 1.5
        uei._need(f(low) < 0 < f(high), f"{light} and {heavy} cannot be distilled at {P:g} bar, because they are not a boiling liquid there. Choose another pressure")
        T = brentq(f, low, high, xtol=1e-9)
        g = activity({light: x, heavy: 1 - x}, T)[light] if light in POLAR and heavy in POLAR else 1.0
        ys.append(x * g * boiling_pressure(light, T) / P)
        Ts.append(T)
    ys[0], ys[-1] = 0.0, 1.0
    return xs, np.array(ys), np.array(Ts)


def mccabe(light, heavy, P, z, q, top, bottom, reflux=1.25, stages=None):
    """McCabe-Thiele for two substances. z, top and bottom are the mole fractions of the light one. q is the part of the feed that is liquid.
    Returns the smallest reflux, the reflux used, the ideal stages with the reboiler as one of them, the feed stage, and the curve with the steps."""
    xs, ys, Ts = curve(light, heavy, P)
    f = lambda x: np.interp(x, xs, ys)
    inside = (xs > bottom) & (xs < top)
    pinch = xs[inside][(ys - xs)[inside] < 1e-4 * np.minimum(xs, 1 - xs)[inside]]
    uei._need(not len(pinch), f"{light} and {heavy} cannot be parted this far by ordinary distillation at {P:g} bar: they form an azeotrope at about {100 * (pinch[0] if len(pinch) else 0):.0f} mol% {light}, where the vapour is the same as the liquid. Aim below it, or use another way beyond it, such as a molecular sieve, a third substance or another pressure")

    def lines(R):  # Where the two operating lines meet the feed line, and the height between the curve and the lines.
        a, b = R / (R + 1), top / (R + 1)
        xf = (b + z / (q - 1)) / (q / (q - 1) - a) if abs(q - 1) > 1e-9 else z
        yf = a * xf + b
        slope = (yf - bottom) / (xf - bottom)
        op = lambda x: np.where(x >= xf, a * x + b, bottom + slope * (x - bottom))
        return op, xf
    def works(R):
        op, xf = lines(R)
        x = xs[(xs > bottom * 1.02) & (xs < top - .02 * (1 - top))]
        return bottom < xf < top and np.all(f(x) - op(x) > 0)
    low, high = 1e-4, 1.0
    while not works(high):
        low, high = high, high * 2
        uei._need(high < 4000, f"{light} and {heavy} boil too much alike at {P:g} bar to part them by ordinary distillation")
    for _ in range(60):
        mid = (low + high) / 2
        low, high = (low, mid) if works(mid) else (mid, high)
    Rmin = high

    def steps(R):
        op, xf = lines(R)
        x, y, n, feed, path = top, top, 0, 0, [(top, top)]
        while x > bottom and n < 400:
            new = float(np.interp(y, ys, xs))
            n += 1
            path.append((new, y))
            if not feed and new < xf:
                feed = n
            if new <= bottom:
                n = n - 1 + (x - bottom) / max(x - new, 1e-12)
                path.append((new, new))
                break
            x, y = new, float(op(new))
            path.append((x, y))
        return n, feed or 1, path
    R = Rmin * reflux
    if stages:  # The person fixed the stages, so find the reflux that they need.
        low, high = Rmin * 1.0005, Rmin * 1.0005 + 1
        uei._need(steps(1e4)[0] < stages, f"{stages} stages are fewer than the {steps(1e4)[0]:.1f} that even total reflux needs")
        while steps(high)[0] > stages:
            high *= 2
        R = brentq(lambda r: steps(r)[0] - stages, low, high, xtol=1e-6) if steps(low)[0] > stages else low
    n, feed, path = steps(R)
    return {"Rmin": Rmin, "R": R, "N": n, "feed": feed, "x": xs, "y": ys, "T": Ts, "path": path, "op": lines(R)[0], "method": "McCabe-Thiele"}


def shortcut(z, K, light, heavy, q, D, xD, xB, reflux=1.25):
    """Fenske, Underwood and Gilliland, with the feed stage of Kirkbride. K are the ratios at the mean of the column."""
    a = {c: K[c] / K[heavy] for c in z}
    uei._need(a[light] > 1.03, f"{light} and {heavy} boil too much alike to part them by ordinary distillation")
    Nmin = math.log(xD[light] / xD[heavy] * xB[heavy] / xB[light]) / math.log(a[light])
    g = lambda t: sum(a[c] * z[c] / (a[c] - t) for c in z) - (1 - q)
    t = brentq(g, 1 + 1e-9, a[light] - 1e-9)
    Rmin = max(.01, sum(a[c] * xD.get(c, 0) / (a[c] - t) for c in z) - 1)
    R = Rmin * reflux
    X = (R - Rmin) / (R + 1)
    Y = 1 - math.exp((1 + 54.4 * X) / (11 + 117.2 * X) * (X - 1) / math.sqrt(X))
    N = (Nmin + Y) / (1 - Y)
    ratio = (z[heavy] / z[light] * (xB[light] / xD[heavy]) ** 2 * D[1] / D[0]) ** .206
    return {"Rmin": Rmin, "R": R, "N": N, "Nmin": Nmin, "feed": max(1, round(N * ratio / (1 + ratio))), "method": "Fenske, Underwood and Gilliland"}
