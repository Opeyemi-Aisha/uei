"""Ready-made engine for process plants: a steady-state plant simulator with material and energy balances.

A plant is written as a function that calls the units in the order in which the material flows. Properties come from
Cantera (NASA data: enthalpy, entropy, chemical equilibrium) and CoolProp (boiling, condensing and real behaviour of
nearly pure fluids). Inside, flows are kmol/h, temperatures K, pressures bar and powers MW.
"""
import dis
import functools
import math
import re

import numpy as np
from scipy.optimize import brentq

import uei

R = 8.314462618  # kJ/kmol K
MM = 24 * 379.482 / 0.45359237 / 1e6  # MMSCFD in one kmol/h, at 60 °F and 14.696 psi.
NAMES = {"Ar": "Ar", "H2": "H2", "CO": "CO", "CO2": "CO2", "H2O": "H2O", "CH4": "CH4", "C2H6": "C2H6", "C2H4": "C2H4", "C3H8": "C3H8", "C3H6": "C3H6,propylene", "C4H10": "C4H10,n-butane", "C5H12": "C5H12,n-pentane", "C6H6": "C6H6", "N2": "N2", "O2": "O2", "NH3": "NH3", "H2S": "H2S", "SO2": "SO2", "COS": "COS", "CH3OH": "CH3OH", "C2H5OH": "C2H5OH", "HCl": "HCL", "Cl2": "CL2", "NO": "NO", "He": "He"}
FLUID = {"H2O": "Water", "CO2": "CO2", "NH3": "Ammonia", "CH3OH": "Methanol", "H2": "Hydrogen", "N2": "Nitrogen", "O2": "Oxygen", "CH4": "Methane", "C2H6": "Ethane", "C2H4": "Ethylene", "C3H8": "n-Propane", "C3H6": "Propylene", "C4H10": "n-Butane", "C5H12": "n-Pentane", "CO": "CarbonMonoxide", "H2S": "HydrogenSulfide", "Ar": "Argon", "C2H5OH": "Ethanol", "C6H6": "Benzene", "SO2": "SulfurDioxide"}
SPELL = {"AR": "Ar", "HE": "He", "WATER": "H2O", "STEAM": "H2O", "HYDROGEN": "H2", "METHANE": "CH4", "HCL": "HCl", "CL2": "Cl2", "N-C4H10": "C4H10", "NC4H10": "C4H10", "I-C4H10": "C4H10", "IC4H10": "C4H10", "N-C5H12": "C5H12", "NC5H12": "C5H12", "IC5H12": "C5H12", "OXYGEN": "O2", "NITROGEN": "N2", "METHANOL": "CH3OH", "AMMONIA": "NH3"}
CONDENSE = ("H2O", "CH3OH", "NH3", "C2H5OH")  # These mix with water. The liquid is taken as an ideal solution.
OILS = ("C3H8", "C3H6", "C4H10", "C5H12", "C6H6")
LEVELS = (100, 40, 20, 10, 4, 2.5)  # Usual steam pressures, bar.


def strict():
    """Nucle works mixtures out as they really behave and does not accept what cannot be. The first version of UEI keeps its simpler rules."""
    return uei.BRAND == "Nucle"


@functools.lru_cache(None)
def boils(P):
    """The temperature at which water boils, °C."""
    from CoolProp.CoolProp import PropsSI
    return PropsSI("T", "P", P * 1e5, "Q", 0, "Water") - 273.15


def level(T, most=100):
    """The highest usual steam pressure that can be raised by something that is never colder than T °C. None if there is none."""
    return next((P for P in LEVELS if P <= most and boils(P) + 10 <= T), None)


def needed(T):
    """The lowest usual steam pressure that can heat something to T °C. None if steam cannot."""
    return next((P for P in LEVELS[::-1] if boils(P) - 10 >= T), None)


@functools.lru_cache(None)
def _data():
    import cantera as ct
    known = {s.name: s for s in ct.Species.list_from_file("nasa_gas.yaml")}
    uei._record("Cantera", ct.__version__)
    return {k: known[v] for k, v in NAMES.items()}


@functools.lru_cache(200000)
def h0(c, T):
    return _data()[c].thermo.h(T) / 1000


@functools.lru_cache(200000)
def s0(c, T):
    return _data()[c].thermo.s(T) / 1000


@functools.lru_cache(None)
def atoms(c):
    return dict(_data()[c].composition)


@functools.lru_cache(None)
def mw(c):
    return sum({"H": 1.008, "C": 12.011, "O": 15.999, "N": 14.007, "S": 32.06, "Ar": 39.948, "AR": 39.948, "Cl": 35.45, "CL": 35.45, "He": 4.0026, "HE": 4.0026}[a] * n for a, n in atoms(c).items())


@functools.lru_cache(None)
def burnt(c):
    """Enthalpy at 25 °C of what is left after burning one kmol completely, less the oxygen. This is the zero of the energy balance."""
    a = {k.upper(): v for k, v in atoms(c).items()}
    if c in ("N2", "O2", "Ar", "He", "HCl", "Cl2"):
        return h0(c, 298.15)
    C, H, O, N, S = (a.get(k, 0) for k in "CHONS")
    return C * h0("CO2", 298.15) + H / 2 * h0("H2O", 298.15) + S * h0("SO2", 298.15) + N / 2 * h0("N2", 298.15) - (C + H / 4 + S - O / 2) * h0("O2", 298.15)


def heating_value(c):
    return h0(c, 298.15) - burnt(c)


@functools.lru_cache(200000)
def _props(out, c, T, P):
    from CoolProp.CoolProp import PropsSI
    try:
        value = PropsSI(out, "T", T, "P", P * 1e5, FLUID[c]) if P else PropsSI(out[:-1], "T", T, "Q", {"L": 0, "V": 1}[out[-1]], FLUID[c])
        return value if math.isfinite(value) else None
    except ValueError:
        return None


@functools.lru_cache(None)
def critical(c):
    from CoolProp.CoolProp import PropsSI, get_global_param_string
    uei._record("CoolProp", get_global_param_string("version"))
    return PropsSI("Tcrit", FLUID[c]), PropsSI("pcrit", FLUID[c]) / 1e5, PropsSI("Tmin", FLUID[c])


@functools.lru_cache(200000)
def psat(c, T):
    Tc, _, low = critical(c)
    if T >= Tc - .5:
        return math.inf
    p = _props("PV", c, max(T, low + .1), 0)
    return p / 1e5 if p else math.inf


@functools.lru_cache(200000)
def h_liquid(c, T):
    """Enthalpy of the liquid less that of the ideal gas, kJ/kmol."""
    T = min(max(T, critical(c)[2] + .1), critical(c)[0] - .6)
    return (_props("HL", c, T, 0) - _props("H", c, T, min(.001, .5 * _props("PV", c, T, 0) / 1e5))) * mw(c) / 1000  # The gas must stay a gas when it is very cold.


def dissolved(c, T, wet):
    """The same for a substance in a liquid mixture. A gas gives off a little heat when it dissolves."""
    if any(wet.get(k, 0) > 0 for k in CONDENSE) or c not in FLUID:
        import mixtures
        return mixtures.dissolving(c)
    return h_liquid(c, T)


@functools.lru_cache(200000)
def h_real(c, T, P):
    """How far a nearly pure gas is from an ideal gas, kJ/kmol."""
    a, b = _props("H", c, T, P), _props("H", c, T, .001)
    return (a - b) * mw(c) / 1000 if a is not None and b is not None else 0.0


def _split(n, T, P):
    """Vapour and liquid at a temperature and pressure: the kmol/h of each substance that is liquid."""
    total = sum(n.values())
    if total <= 0:
        return {}
    z = {c: v / total for c, v in n.items() if v > 0}
    main = max(z, key=z.get)
    if z[main] > (.97 if not strict() else .9999 if main in CONDENSE + OILS else .97) and main in FLUID and (main not in CONDENSE + OILS or strict()):
        return dict(n) if T < critical(main)[0] - .5 and P > psat(main, T) else {}
    if strict():
        import mixtures
        return mixtures.liquid(n, T, P)
    can = [c for c in z if c in CONDENSE or (c in OILS and z.get("H2O", 0) < .01)]
    if not can:
        return {}
    K = {c: psat(c, T) / P for c in can}
    if sum(z[c] / K[c] for c in can) <= 1:
        return {}
    if len(can) == len(z) and sum(z[c] * K[c] for c in can) <= 1:
        return dict(n)
    gas = 1 - sum(z[c] for c in can)
    def f(V):
        return sum(z[c] * (K[c] - 1) / (1 + V * (K[c] - 1)) for c in can if math.isfinite(K[c])) + (gas / V if V > 0 else 1e9) + sum(z[c] / V for c in can if not math.isfinite(K[c]))
    V = brentq(f, 1e-12, 1 - 1e-13) if f(1 - 1e-13) < 0 else 1.0
    return {c: n[c] * (1 - V) / (1 + V * (K[c] - 1)) for c in can if math.isfinite(K[c]) and V < 1}


class Stream:
    """n["H2"] style access gives kmol/h. T is in °C and P in bar. mass is kg/h, x("H2") the mole fraction, mmscfd the gas flow."""

    def __init__(self, name, n, T, P, wet=None):
        self.name, self.n, self._T, self.P, self.wet = name, {c: float(v) for c, v in n.items() if v > 1e-12}, float(T), float(P), wet
        self.number, self.source, self.goes, self.end, self.role = None, None, None, None, ""

    def __getitem__(self, c):
        return self.n.get(c, 0.0)

    def __iter__(self):
        raise ValueError(f'"{self.name}" is one stream, so write s = p.autothermal(...) or s = p.heat(...). The oxygen or air is p.stream("Oxygen") after the run')

    T = property(lambda s: s._T - 273.15)
    total = property(lambda s: sum(s.n.values()))
    mass = property(lambda s: sum(v * mw(c) for c, v in s.n.items()))
    MW = property(lambda s: s.mass / s.total if s.total else 0.0)
    mmscfd = property(lambda s: s.total * MM)
    kg_s = property(lambda s: s.mass / 3600)

    def x(self, c):
        return self[c] / self.total if self.total else 0.0

    def liquid(self):
        if self.wet is not None:
            return {c: v * self.wet for c, v in self.n.items()}
        return _split(self.n, self._T, self.P)

    @property
    def vapour(self):
        return 1 - sum(self.liquid().values()) / self.total if self.total else 1.0

    def enthalpy(self, T=None):
        """kJ/h, counted from the elements."""
        T, total = T or self._T, self.total
        if not total:
            return 0.0
        wet = self.liquid() if T == self._T else _split(self.n, T, self.P)
        out = sum(v * h0(c, T) for c, v in self.n.items()) + sum(v * (h_liquid(c, T) if c in CONDENSE or not strict() else dissolved(c, T, wet)) for c, v in wet.items() if v > 0)
        main = max(self.n, key=self.n.get)
        dry = self[main] - wet.get(main, 0)
        if self[main] / total > .97 and main in FLUID and dry > 1e-9 * total:
            out += dry * h_real(main, T, self.P)
        return out

    @property
    def energy(self):
        """MW: heating value plus the heat it carries above 25 °C."""
        return (self.enthalpy() - sum(v * burnt(c) for c, v in self.n.items())) / 3.6e6

    @property
    def lhv(self):
        return sum(v * heating_value(c) for c, v in self.n.items()) / 3.6e6

    @property
    def volume(self):
        """m³/s, with the gas taken as ideal and the liquid at 800 to 1000 kg/m³."""
        wet = sum(self.liquid().values())
        return ((self.total - wet) * R * self._T / (self.P * 100) + sum(v * mw(c) / (950 if c == "H2O" else 750) for c, v in self.liquid().items())) / 3600

    def warmed(self, H):
        """The same material with another enthalpy in kJ/h."""
        out = Stream(self.name, self.n, self._T, self.P)
        f = lambda T: out.enthalpy(T) - H
        low, high = 200.5, 3400.0
        uei._need(f(low) < 0 < f(high), f'the energy balance around "{self.name}" cannot be met between -70 and 3100 °C. Check the flows and duties')
        T = brentq(f, low, high, xtol=1e-7)
        out._T = T
        if abs(f(T)) > 1e-6 * max(abs(H), 1) and len([1 for v in self.n.values() if v > .001 * self.total]) == 1:  # A pure fluid that is boiling.
            c = max(self.n, key=self.n.get)
            a, b = Stream("", self.n, T, self.P, 1.0).enthalpy(), Stream("", self.n, T, self.P, 0.0).enthalpy()
            out.wet = min(1.0, max(0.0, (b - H) / (b - a)))
        return out


class Ends:
    """The two streams that leave a unit, by name, so that they cannot be mixed up."""

    def __init__(self, unit, **streams):
        self._unit, self._names = unit, list(streams)
        self.__dict__.update(streams)

    def __iter__(self):
        raise ValueError(f"p.{self._unit} gives one object with two streams. Write x = p.{self._unit}(...), then use x.{self._names[0]} and x.{self._names[1]}")

    def __getattr__(self, name):
        raise ValueError(f"p.{self.__dict__.get('_unit')} gives two streams, x.{self.__dict__.get('_names', ['', ''])[0]} and x.{self.__dict__.get('_names', ['', ''])[1]}. Choose one before asking for .{name}")


def _MW(v):
    """Megawatts as people write them."""
    return f"{v:,.0f} MW" if abs(v) >= 100 else f"{v:.3g} MW"


def _fire(streams, name="Flue gas", air_excess=0.10, T_air=25.0, T_stack=150.0, loss=0.02, P=1.05):
    """Burn streams completely with air: the air, the flue gas, the useful heat in MW and the lower heating value in MW."""
    a, H = {}, sum(s.enthalpy() for s in streams)
    for s in streams:
        for c, v in s.n.items():
            for e, k in atoms(c).items():
                a[e.upper()] = a.get(e.upper(), 0) + k * v
    need = max(0.0, a.get("C", 0) + a.get("H", 0) / 4 + a.get("S", 0) - a.get("O", 0) / 2)
    air = Stream("Combustion air", {"O2": need * (1 + air_excess), "N2": need * (1 + air_excess) * 79 / 21}, T_air + 273.15, 1.013)
    flue = Stream(name, {"CO2": a.get("C", 0), "H2O": a.get("H", 0) / 2, "SO2": a.get("S", 0), "N2": a.get("N", 0) / 2 + air["N2"], "O2": air["O2"] - need, "Ar": a.get("AR", 0)}, T_stack + 273.15, P)
    low = sum(s.lhv for s in streams)
    return air, flue, (H + air.enthalpy() - flue.enthalpy()) / 3.6e6 - loss * low, low


def _comp(given):
    if isinstance(given, str):
        given = {given: 1}
    out = {}
    for c, v in given.items():
        name = c if c in NAMES else SPELL.get(str(c).upper(), str(c).upper() if str(c).upper() in NAMES else None)
        uei._need(name, f'the plant simulator does not know "{c}". It knows {", ".join(NAMES)}')
        uei._need(v >= 0, f"the amount of {c} is negative")
        out[name] = out.get(name, 0) + float(v)
    uei._need(sum(out.values()) > 0, "a composition is empty")
    return out


def _reaction(text):
    left, right = re.split(r"\s*(?:=|->|→|⇌|<=>)\s*", text)
    out = {}
    for side, sign in ((left, -1), (right, 1)):
        for part in side.split("+"):
            k, name = re.fullmatch(r"\s*([\d.]*)\s*(\S+)\s*", part).groups()
            c = next(iter(_comp({name: 1})))
            out[c] = out.get(c, 0) + sign * float(k or 1)
    for a in {a for c in out for a in atoms(c)}:
        uei._need(abs(sum(v * atoms(c).get(a, 0) for c, v in out.items())) < 1e-6, f"the reaction {text} is not balanced for {a}")
    return out


def _constant(nu, T):
    return math.exp(-sum(v * (h0(c, T) - T * s0(c, T)) for c, v in nu.items()) / (R * T))


def _gibbs(n, T, P, species):
    import cantera as ct
    gas = _gibbs.kept.get(species) or _gibbs.kept.setdefault(species, ct.Solution(thermo="ideal-gas", species=[_data()[c] for c in species]))
    gas.TPX = T, P * 1e5, {NAMES[c]: v for c, v in n.items() if c in species}
    kmol = sum(v for c, v in n.items() if c in species)
    mass = kmol * gas.mean_molecular_weight
    gas.equilibrate("TP", rtol=1e-10)
    total = mass / gas.mean_molecular_weight
    return {**{c: v for c, v in n.items() if c not in species}, **{c: total * float(gas[NAMES[c]].X[0]) for c in species}}


_gibbs.kept = {}


def _equilibrium(n, T, P, reactions):
    """Move each reaction in turn to its equilibrium, given as (stoichiometry, temperature that sets the constant)."""
    n = {**{c: 0.0 for nu, _ in reactions for c in nu}, **n}
    for _ in range(200):
        moved = 0.0
        for nu, shift in reactions:
            K = math.log(_constant(nu, T + shift))
            low = max((-n[c] / v for c, v in nu.items() if v > 0), default=-math.inf)
            high = min((-n[c] / v for c, v in nu.items() if v < 0), default=math.inf)
            if high - low < 1e-12:
                continue
            total, d = sum(n.values()), sum(nu.values())
            def f(e):
                return sum(v * math.log(max(n[c] + v * e, 1e-300)) for c, v in nu.items()) + d * math.log(P / (total + d * e)) - K
            edge = 1e-12 * (high - low)
            a, b = low + edge, high - edge
            e = a if f(a) > 0 else b if f(b) < 0 else brentq(f, a, b, xtol=1e-14 * max(1, high - low), rtol=1e-14)
            for c, v in nu.items():
                n[c] += v * e
            moved = max(moved, abs(e) / total)
        if moved < 1e-11:
            break
    return n


class Unit:
    def __init__(self, tag, kind, label, ins, outs, heat=0.0, power=0.0, **more):
        self.tag, self.kind, self.label, self.ins, self.outs, self.heat, self.power = tag, kind, label, [s for s in ins if s.total > 0], outs, heat, power
        self.by, self.input, self.info, self.size = more.pop("by", ""), more.pop("input", None), more, {}


class Plant:
    _start = ({}, 1e-7)  # The recycles to begin with, and how exactly they must settle.

    def __init__(self, title, build, **settings):
        """build(p, **settings) calls the units of the plant p in order. Recycles are repeated until they settle."""
        used = {i.argval for i in dis.get_instructions(build) if isinstance(i.argval, (str, tuple))}
        used = {n for v in used for n in (v if isinstance(v, tuple) else (v,))} | set(build.__code__.co_cellvars)
        idle = [k for k in settings if k in build.__code__.co_varnames and k not in used]
        uei._need(not idle, f"the build function never uses its setting {', '.join(idle)}, so changing it would do nothing. Use it, for example to set a flow, or leave it out")
        self.title, self.build, self.settings, self.held, self.exact = title, build, settings, dict(Plant._start[0]), Plant._start[1]
        past = []
        for self.rounds in range(1, 161):  # Each round uses what came back in the round before.
            self.units, self.streams, self.closed, self.goal, self.tags, self.wrong = [], [], {}, None, set(), {}
            self.result = build(self, **settings)
            open_ends = [k for k in self.held if k not in self.closed]
            uei._need(not open_ends, f"the recycle {', '.join(open_ends)} was started with p.recycle but never closed with p.close")
            if not self.closed:
                break
            worst = 0.0
            for k, s in self.closed.items():
                old = self.held[k]
                worst = max(worst, max((abs(s[c] - old[c]) for c in {*s.n, *old.n}), default=0) / max(s.total, 1e-9), abs(s._T - old._T) / 1e4)
            if worst < self.exact:
                break
            for k, s in self.closed.items():
                falls = [b[k].P - a[k].P for a, b in past[-3:]] + [s.P - self.held[k].P]
                uei._need(len(falls) < 4 or max(falls) > -1e-3, f'the recycle "{k}" comes back at a lower pressure than it left, every time round. Put p.compress or p.pump before p.close, up to the pressure of the unit it enters')
            past.append(({k: self.held[k] for k in self.closed}, dict(self.closed)))
            self.held = self._next(past[-6:])
        else:
            raise RuntimeError(f"the recycles did not settle after {self.rounds} rounds. A purge that is too small is the usual reason")
        for u in self.units:
            if u.kind == "exchanger":
                self._along(u)
            elif "distil" in u.info:
                self._column(u)
        cold = [u for u in self.units if u.by == "fired" and u.heat > 0 and not u.info.get("fuelled")]
        spare = sum(u.info["asked"] for u in self.units if u.kind == "furnace") - sum(u.heat for u in self.units if u.info.get("fuelled"))
        uei._need(not cold or spare >= .999 * sum(u.heat for u in cold), f"the fired heater {', '.join(u.tag for u in cold)} has no fuel. Add {cold[0].tag if cold else ''} to the duty of p.burn, or leave duty out so that it covers every fired heater before it")
        for s in self.streams:
            if s.goes is None and s.total > 0 and s.role != "product":
                s.role, s.end = "product", s.end or s.name
        if self.goal:
            s, c, want = self.goal
            have = s[c] if c else s.total
            uei._need(have > 0, f"there is no {c} in {s.name}, so the plant cannot be sized by it")
            k = want / have
            for x in self.streams:
                x.n = {c: v * k for c, v in x.n.items()}
            for u in self.units:
                u.heat, u.power = u.heat * k, u.power * k
                u.info = {a: (v * k if a in ("reboiler", "surplus", "released", "asked", "condenser", "vapour") else v) for a, v in u.info.items()}
        real = [s for s in self.streams if s.total > 0 and s.role != "recycle"]
        for i, s in enumerate(real, 1):
            s.number = i
        for s in self.streams:
            if s.role == "return":
                s.joins.number, s.joins.source = s.number, s.source
        self.real = real
        self._sizes()

    @staticmethod
    def _next(past):
        """Anderson acceleration of all recycles together, flows and temperatures, kept within reason."""
        names = {k: sorted({c for a, b in past for c in (*a[k].n, *b[k].n)}) for k in past[-1][1]}
        size = {k: max(past[-1][1][k].total, 1e-9) for k in names}
        line = lambda state: np.array([v for k in names for v in (*(state[k][c] / size[k] for c in names[k]), state[k]._T / 300)])
        X, G = np.array([line(a) for a, _ in past]), np.array([line(b) for _, b in past])
        new = G[-1]
        if len(past) > 2:
            F = G - X
            g, *_ = np.linalg.lstsq((F[1:] - F[:-1]).T, F[-1], rcond=1e-9)
            fast = G[-1] - (G[1:] - G[:-1]).T @ g
            if np.isfinite(fast).all() and (fast > -.02).all() and (np.abs(fast - G[-1]) < 3).all():
                new = np.maximum(fast, 0)
        out, at = {}, 0
        for k, cs in names.items():
            last, part = past[-1][1][k], new[at:at + len(cs) + 1]
            at += len(cs) + 1
            T = part[-1] * 300 if abs(part[-1] * 300 - last._T) < 150 else last._T
            out[k] = Stream(last.name, dict(zip(cs, part[:-1] * size[k])), T, last.P, last.wet)
        return out

    # ---------- Bookkeeping ----------

    def _new(self, name, n, T, P, wet=None):
        s = Stream(uei._short(name, 60), n, T, P, wet)
        self.streams.append(s)
        return s

    def _unit(self, tag, kind, label, ins, outs, heat=0.0, power=0.0, **more):
        tag = str(tag)
        uei._need(tag not in self.tags, f"two units are called {tag}")
        self.tags.add(tag)
        for s in ins:
            uei._need(s.goes is None, f'the stream "{s.name}" is used twice, by {s.goes} and {tag}. Use p.split to send it to two places')
            uei._need(s.role != "product", f'the stream "{s.name}" was named a product, so it leaves the plant and cannot also enter {tag}')
            s.goes = tag
        u = Unit(tag, kind, uei._short(label or tag, 60), ins, outs, heat, power, **more)
        for s in outs:
            s.source = tag
        self.units.append(u)
        return u

    def _join(self, tag, feed):
        """One stream out of one or several that enter a unit together."""
        many = list(feed) if isinstance(feed, (list, tuple)) else [feed]
        uei._need(many and all(isinstance(s, Stream) for s in many), f"{tag} needs a stream, or a list of streams")
        many = [s for s in many if s.total > 0]
        uei._need(many, f"nothing flows into {tag}")
        if len(many) == 1:
            return many, many[0]
        n = {}
        for s in many:
            for c, v in s.n.items():
                n[c] = n.get(c, 0) + v
        return many, Stream(tag, n, many[0]._T, min(s.P for s in many)).warmed(sum(s.enthalpy() for s in many))

    # ---------- What enters and leaves ----------

    def feed(self, name, composition, T=25.0, P=1.013, flow=1000.0, unit="kmol/h", input=None):
        """Material that enters the plant. composition is in moles, in any total."""
        c = _comp(composition)
        total = sum(c.values())
        mass = sum(v / total * mw(k) for k, v in c.items())
        kmol = flow * {"kmol/h": 1, "kg/h": 1 / mass, "t/h": 1000 / mass, "kg/s": 3600 / mass, "MMSCFD": 1 / MM, "Nm3/h": 1 / 22.414}[unit]
        s = self._new(name, {k: v / total * kmol for k, v in c.items()}, T + 273.15, P)
        s.role, s.end, s.input = "feed", s.name, input
        return s

    def product(self, name, stream):
        """Name what leaves the plant. Anything that is not used counts as leaving too."""
        uei._need(stream.goes is None, f'the stream "{stream.name}" already goes to {stream.goes}, so it does not leave the plant. Leave out p.product for it, or use p.split')
        stream.role, stream.end, stream.name = "product", uei._short(name, 60), uei._short(name, 60)
        return stream

    def recycle(self, name, guess=None, T=40.0, P=20.0):
        """A stream that comes back from further on. It starts as the guess and is corrected until it settles."""
        s = self.held.setdefault(name, Stream(name, _comp(guess) if guess else {"H2O": 1e-6}, T + 273.15, P))
        new = self._new(name, s.n, s._T, s.P, s.wet)
        new.role = "recycle"
        new.loop = name
        return new

    def close(self, name, stream):
        uei._need(name in self.held, f'there is no recycle called "{name}"')
        uei._need(stream.goes is None, f'the stream "{stream.name}" that should be recycled is already used by {stream.goes}')
        start = next(s for s in self.streams if getattr(s, "loop", None) == name)
        stream.role, stream.goes, stream.joins = "return", start.goes or "recycle", start
        self.closed[name] = stream

    def scale(self, stream, substance=None, amount=1.0, unit="kmol/h"):
        """Size the whole plant so that this stream carries the amount. For pure flow, leave substance out."""
        c = next(iter(_comp({substance: 1}))) if substance else None
        one = mw(c) if c else stream.MW
        self.goal = (stream, c, amount * {"kmol/h": 1, "kg/h": 1 / one, "t/h": 1000 / one, "t/d": 1000 / 24 / one, "t/day": 1000 / 24 / one, "kg/s": 3600 / one, "MMSCFD": 1 / MM, "Nm3/h": 1 / 22.414}[unit])
        self.goal_unit, self.goal_amount = unit, amount

    # ---------- Units ----------

    def mix(self, tag, streams, label="Mixer", name=None):
        ins, s = self._join(tag, streams)
        out = self._new(name or f"{label} outlet", s.n, s._T, s.P, s.wet)
        self._unit(tag, "mixer", label, ins, [out])
        return out

    def split(self, tag, stream, shares, label="Splitter", names=None):
        """shares is the part for each branch, such as [0.9, 0.1]. Returns the branches."""
        uei._need(abs(sum(shares) - 1) < 1e-9 and min(shares) >= 0, f"the shares of {tag} must add up to 1")
        outs = [self._new((names or [])[i] if names else f"{stream.name} {i + 1}", {c: v * k for c, v in stream.n.items()}, stream._T, stream.P, stream.wet) for i, k in enumerate(shares)]
        self._unit(tag, "splitter", label, [stream], outs)
        return outs

    def heat(self, tag, stream, T, by=None, dp=0.3, label=None, name=None, input=None, steam_bar=None):
        """Bring a stream to a temperature in °C. by = "fired", "steam", "electric" for heating, "steam raising", "reboiler" (the heat boils the solvent of a column), "cooling water", "air" or "chilled" for cooling."""
        ins, s = self._join(tag, stream)
        out = self._new(name or s.name, s.n, T + 273.15, s.P - dp)
        duty = (out.enthalpy() - s.enthalpy()) / 3.6e6
        uei._need(not (by == "steam" and duty > 0 and T > 320), f'{tag}: steam cannot heat a stream to {T:.0f} °C. Use by="fired", or p.exchange with a hotter stream')
        uei._need(by != "reboiler" or (duty < 0 and T >= 125), f'{tag}: a reboiler needs gas that is cooled to 125 °C or more, because the solvent boils at about 120 °C')
        if by is None:
            by = ("steam" if T < 230 else "fired") if duty > 0 else "steam raising" if T > 170 else "chilled" if strict() and T < 30 else "cooling water"
        bar = steam_bar or (40 if s.T > 270 else 10 if s.T > 200 else 4)
        if strict() and abs(duty) > 1e-9:
            bar = self._way(tag, by, duty, s.T, T, steam_bar, bar)
        kind = "heater" if duty >= 0 else "cooler"
        label = label or {"fired": "Fired heater", "steam": "Steam heater", "electric": "Electric heater", "steam raising": "Waste heat boiler", "reboiler": "Solvent reboiler", "cooling water": "Water cooler", "air": "Air cooler", "chilled": "Chiller"}.get(by, "Heater")
        self._unit(tag, kind, label, ins, [out], duty, by=by, input=input, steam_bar=bar)
        return out

    cool = heat

    def _way(self, tag, by, duty, T_in, T, given, usual):
        """Is this way of heating or cooling possible at all? Heat only flows from hot to cold. Returns the steam pressure that fits."""
        say = lambda name, why: self.wrong.__setitem__(f"{tag} {name}", why)
        cooling = by in ("steam raising", "reboiler", "cooling water", "air", "chilled")
        if (duty > 0) == cooling:
            say("heats or cools as it says", f"{by} cannot {'heat' if duty > 0 else 'cool'} the stream from {T_in:.0f} to {T:.0f} °C")
        elif by == "steam raising":
            P = given or level(T, usual)
            if P is None or boils(P) + 5 > T:
                fits = level(T)
                say("can raise its steam", f"Steam of {P or LEVELS[-1]:g} bar boils at {boils(P or LEVELS[-1]):.0f} °C, so gas that is cooled to {T:.0f} °C cannot raise it. " + (f"Use steam_bar={fits:g} or lower" if fits else "Raise steam only down to about 15 °C above its boiling point, and use the colder heat for something else, such as warming a feed with p.exchange"))
            return P or LEVELS[-1]
        elif by == "steam":
            P = needed(T)
            if P is None:
                say("can be heated by steam", f"No usual steam is hot enough to reach {T:.0f} °C. Use p.exchange with a hotter stream, or by=\"fired\"")
            return P or LEVELS[0]
        elif by == "cooling water" and T < 30:
            say("can be cooled by water", f"Cooling water of 25 °C cannot cool a stream to {T:.0f} °C. Use by=\"chilled\"")
        elif by == "air" and T < 45:
            say("can be cooled by air", f"Air of about 35 °C cannot cool a stream to {T:.0f} °C. Go on with cooling water")
        return usual

    def exchange(self, tag, hot, cold, hot_out=None, cold_out=None, dp=0.3, label="Feed and product exchanger", hot_name=None, cold_name=None, input=None):
        """Heat one stream with another. Give hot_out or cold_out in °C. Returns x with x.hot and x.cold, as they leave."""
        uei._need((hot_out is None) != (cold_out is None), f"give {tag} either hot_out or cold_out")
        a, b = Stream(hot_name or hot.name, hot.n, hot._T, hot.P - dp), Stream(cold_name or cold.name, cold.n, cold._T, cold.P - dp)
        if hot_out is not None:
            a._T = hot_out + 273.15
            Q = hot.enthalpy() - a.enthalpy()
            b = b.warmed(cold.enthalpy() + Q)
        else:
            b._T = cold_out + 273.15
            Q = b.enthalpy() - cold.enthalpy()
            a = a.warmed(hot.enthalpy() - Q)
        self.streams += [a, b]
        self._unit(tag, "exchanger", label, [hot, cold], [a, b], 0.0, input=input, duty=Q / 3.6e6)
        self.units[-1].info["duty_of"] = (hot, a)
        return Ends("exchange", hot=a, cold=b)

    @staticmethod
    def _along(u):
        """Compare the two sides all along an exchanger, not only at its ends. Done once, when the recycles have settled."""
        (hot, cold), (a, b), Q = u.ins, u.outs, u.info["duty"] * 3.6e6
        H = [a.warmed(a.enthalpy() + Q * k / 12)._T for k in range(13)]
        C = [b.warmed(b.enthalpy() - Q * (12 - k) / 12)._T for k in range(13)]
        gaps = [h - c for h, c in zip(H, C)]
        near = min(gaps)
        uei._need(Q > 0 and near > 1, f"{u.tag} cannot work: the hot side ({hot.T:.0f} to {a.T:.0f} °C) must stay hotter than the cold side ({cold.T:.0f} to {b.T:.0f} °C) everywhere. The smallest difference would be {near:.0f} °C")
        u.info.update(near=near, UA=sum(Q / 12 / 3600 / ((g - h) / math.log(g / h) if abs(g - h) > 1e-6 else g) for g, h in zip(gaps, gaps[1:])))

    def reactor(self, tag, feed, T=None, reactions=None, conversion=None, approach=0.0, dp=0.5, species=None, label="Reactor", name=None, ghsv=None, input=None):
        """T in °C, or None for a reactor without heating or cooling. With reactions such as ["CO + H2O = CO2 + H2"] only these go to
        equilibrium. Without them everything does. conversion={"CO": 0.7} fixes how much of a substance reacts in the first reaction that uses it.
        approach moves the equilibrium temperature by that many °C."""
        ins, s = self._join(tag, feed)
        P = s.P - dp
        wanted = [_reaction(r) for r in ([reactions] if isinstance(reactions, str) else reactions or [])]
        if conversion:
            n = {**{c: 0.0 for nu in wanted for c in nu}, **s.n}
            for c, part in conversion.items():
                c = next(iter(_comp({c: 1})))
                nu = next((r for r in wanted if r.get(c, 0) < 0), None)
                uei._need(nu, f"{tag}: no reaction uses {c}")
                e = part * n[c] / -nu[c]
                for k, v in nu.items():
                    n[k] = n[k] + v * e
                    uei._need(n[k] > -1e-6 * s.total, f"{tag}: there is not enough {k} for this conversion of {c}")
            made = lambda t: n
        elif wanted:
            made = lambda t: _equilibrium(s.n, t, P, [(nu, approach) for nu in wanted])
        else:
            usual = {"H2", "CO", "CO2", "H2O", "CH4", "O2"} if any("C" in atoms(c) for c in s.n) else {"H2", "H2O", "O2"}
            among = tuple(sorted({next(iter(_comp({c: 1}))) for c in species} if species else usual | {c for c in s.n if s.n[c] > 0}))
            made = lambda t: _gibbs(s.n, t + approach, P, among)
        if T is None:
            H = s.enthalpy()
            f = lambda t: Stream("", made(t), t, P).enthalpy() - H
            if f(s._T) < 0:
                low, high = s._T, s._T + 100
                while f(high) < 0 and high < 3300:
                    low, high = high, high + 250
            else:
                low, high = s._T - 100, s._T
                while f(low) > 0 and low > 320:
                    low, high = low - 100, low
            uei._need(f(low) <= 0 <= f(high), f"{tag}: no temperature between 50 and 3000 °C balances its heat")
            t = brentq(f, low, high, xtol=1e-6)
        else:
            t = T + 273.15
        out = self._new(name or f"{label} outlet", made(t), t, P)
        duty = 0.0 if T is None else (out.enthalpy() - s.enthalpy()) / 3.6e6
        by, bar = "" if T is None else "fired" if duty > 0 else "steam raising", 40 if t > 540 else 10
        if strict() and T is not None:
            bar = level(T, bar) or bar
            by = ("steam" if T < 230 else "fired") if duty > 0 else "steam raising" if level(T) else "cooling water" if T >= 30 else "chilled"
        self._unit(tag, "reactor", label, ins, [out], duty, by=by, input=input, ghsv=ghsv, whole=not wanted, steam_bar=needed(T) if by == "steam" else bar, shift=approach)
        return out

    def autothermal(self, tag, feed, T, oxidant={"O2": 0.995, "Ar": 0.005}, T_oxidant=150.0, oxidant_name="Oxygen", dp=1.0, label="Autothermal reformer", approach=0.0, name=None, ghsv=None, input=None):
        """A reactor that is heated by burning part of its feed. Finds the oxygen or air that brings it to T in °C. Returns the product."""
        ins, s = self._join(tag, feed)
        mixture, P = _comp(oxidant), s.P - dp
        share = sum(mixture.values())
        among = tuple(sorted({"H2", "CO", "CO2", "H2O", "CH4", "O2"} | set(s.n) | set(mixture)))
        def after(k):
            ox = Stream(oxidant_name, {c: v / share * k for c, v in mixture.items()}, T_oxidant + 273.15, s.P)
            n = {c: s[c] + ox[c] for c in {*s.n, *ox.n}}
            out = Stream("", _gibbs(n, T + 273.15 + approach, P, among), T + 273.15, P)
            return ox, out, out.enthalpy() - s.enthalpy() - ox.enthalpy()
        low, high = 1e-6 * s.total, .05 * s.total
        uei._need(after(low)[2] > 0, f"{tag}: the feed is already hot enough to reach {T:.0f} °C without oxygen")
        while after(high)[2] > 0:
            low, high = high, high * 1.6
            uei._need(high < 20 * s.total, f"{tag} cannot reach {T:.0f} °C with this feed")
        ox, out, _ = after(brentq(lambda k: after(k)[2], low, high, xtol=1e-9 * s.total))
        ox.role, ox.end, ox.input, out.name = "feed", oxidant_name, None, uei._short(name or f"{label} outlet", 60)
        self.streams += [ox, out]
        self._unit(tag, "reactor", label, [*ins, ox], [out], 0.0, input=input, ghsv=ghsv, whole=True, shift=approach, fires=True)
        return out

    def flash(self, tag, stream, label="Separator drum", gas_name="", liquid_name="", dp=0.1):
        """Let liquid and gas part. Cool the stream first. Returns x with x.gas and x.liquid."""
        ins, s = self._join(tag, stream)
        wet = s.liquid()
        P = s.P - dp
        gas = self._new(gas_name or s.name, {c: v - wet.get(c, 0) for c, v in s.n.items()}, s._T, P, 0.0 if wet else None)
        drops = self._new(liquid_name or "Condensate", {c: v for c, v in wet.items()}, s._T, P, 1.0)
        heat = (gas.enthalpy() + drops.enthalpy() - s.enthalpy()) / 3.6e6
        self._unit(tag, "drum", label, ins, [gas, drops], heat if abs(heat) > 1e-9 else 0.0)
        return Ends("flash", gas=gas, liquid=drops)

    def separate(self, tag, stream, removed, T=None, P=None, removed_T=None, removed_P=None, kind="column", label="Absorber", rest_name="", removed_name="", heat=0.0, power=0.0, input=None):
        """Take the given part of each substance out, such as {"CO2": 0.98}. Returns x with x.removed and x.rest.
        heat is the reboiler heat in GJ and power the pumping in kWh, each for one tonne removed. kind is "column", "psa", "membrane" or "vessel"."""
        ins, s = self._join(tag, stream)
        parts = {c: v for c, v in zip(_comp({k: 1 for k in removed}), removed.values())}
        uei._need(all(0 <= v <= 1 for v in parts.values()), f"the parts removed in {tag} must be between 0 and 1")
        if kind == "psa" and "H2" in parts:
            P = 1.4 if P is None else P
            uei._need(removed_P is None or removed_P > max(P, .7 * s.P), f"{tag}: in a hydrogen PSA the hydrogen, x.removed, leaves at about the pressure of the feed ({s.P:.0f} bar) and the tail gas, x.rest, at 1.2 to 2 bar. Leave out removed_P and give P=1.4 for the tail gas")
        if strict() and kind == "column" and s.vapour < .5 and all(c in CONDENSE + OILS for c, v in parts.items() if v > 0):
            self.wrong[f"{tag} is worked out, not assumed"] = "It parts a liquid by an assumed split, so its purity, pressure, stages, size and heat mean nothing. Use p.distil, which works them out"
        t = s._T if T is None else T + 273.15
        rest = self._new(rest_name or f"{s.name} after {label.lower()}", {c: v * (1 - parts.get(c, 0)) for c, v in s.n.items()}, t, s.P - .5 if P is None else P)
        taken = self._new(removed_name or " and ".join(parts), {c: s[c] * v for c, v in parts.items()}, t if removed_T is None else removed_T + 273.15, (removed_P if removed_P is not None else s.P - .5))
        duty = (rest.enthalpy() + taken.enthalpy() - s.enthalpy()) / 3.6e6
        self._unit(tag, {"psa": "psa", "membrane": "psa", "vessel": "vessel"}.get(kind, "column"), label, ins, [rest, taken], duty - power * taken.mass / 1e6, power * taken.mass / 1e6, by="cooling water", input=input, reboiler=heat * taken.mass / 3600, **({"assumed": True} if strict() else {}))
        return Ends("separate", removed=taken, rest=rest)

    def distil(self, tag, stream, light, heavy, purity=99.0, recovery=99.0, P=1.3, product="top", basis="mol", reflux=1.25, stages=None, T_condenser=None, label="Distillation column", top_name="", bottom_name="", vent_name="", input=None):
        """Part a liquid by boiling. light and heavy are the two substances between which the cut is made. purity is the % of the light one in the top
        product, or with product="bottom" that of the heavy one in the bottom, and recovery the % of it that ends up there. P is the pressure at the top in bar.
        The reflux is that many times the smallest one, or stages fixes the ideal stages. Returns x with x.top, x.bottom and x.vent, the gas that does not condense."""
        import mixtures as mix
        uei._need(strict(), "p.distil is not part of this version")
        ins, s = self._join(tag, stream)
        light, heavy = (next(iter(_comp({c: 1}))) for c in (light, heavy))
        uei._need(product in ("top", "bottom") and basis in ("mol", "mass"), f'{tag}: product is "top" or "bottom", and basis "mol" or "mass"')
        uei._need(0 < purity < 100 and 0 < recovery < 100, f"{tag}: purity and recovery are in %, and never exactly 100")
        uei._need(P <= s.P + 1e-6, f"{tag}: the feed comes at {s.P:.3g} bar, below the {P:g} bar of the column. Put p.pump before it, or lower P")
        uei._need(s[light] > 0 and s[heavy] > 0, f"{tag}: there is no {light if s[light] <= 0 else heavy} in its feed")
        want, good = purity / 100, recovery / 100
        if basis == "mass":
            a, b = (light, heavy) if product == "top" else (heavy, light)
            want = want / mw(a) / (want / mw(a) + (1 - want) / mw(b))
        fed = Stream(s.name, s.n, s._T, P).warmed(s.enthalpy())
        polar = light in CONDENSE
        gas = {c for c in s.n if (c not in CONDENSE if polar else mix._known(c)[0] < 200)}
        body = {c: v for c, v in s.n.items() if c not in gas}
        T0, K = mix.boiling(body, P)
        uei._need(K[light] > K[heavy], f"{tag}: {heavy} boils more easily than {light} here, so exchange light and heavy")
        F, down = s[light], s[heavy]
        others = [c for c in body if c not in (light, heavy)]

        def condensed(t):  # The temperature of the condenser, all that comes over the top, and the part of it that condenses.
            whole, boil = {**{c: v for c, v in t.items() if v > 0}, **{c: s[c] for c in gas}}, mix.boiling({c: v for c, v in t.items() if v > 0}, P)[0]
            if T_condenser is not None or not gas:
                at = T_condenser + 273.15 if T_condenser is not None else boil - 5
                return at, whole, {c: v for c, v in _split(whole, at, P).items() if v > 0} if gas else dict(whole)
            for at in np.linspace(boil - 5, min(boil - 5, 313.15), 9):  # Warm enough to keep gas out of the product, cold enough to lose no more than 1% of it with the gas.
                wet = {c: v for c, v in _split(whole, at, P).items() if v > 0}
                if t[light] - wet.get(light, 0) <= .01 * t[light]:
                    break
            return float(at), whole, wet
        top, short = dict.fromkeys(body, 0.0), False
        for _ in range(6 if others else 1):  # The rest follows its volatility, by Fenske's rule.
            if product == "top":
                top[light] = good * F
                extra = sum(top[c] for c in others)
                over = lambda h: condensed({**{c: top[c] for c in others if top[c] > 0}, light: top[light], heavy: h})
                part = lambda h: (lambda w: w.get(light, 0) / max(sum(w.values()), 1e-30))(over(h)[2])
                low, high = 1e-9 * F, top[light] * (1 / want - 1) + 1e-9 * F
                short = part(low) < want
                h = .005 * top[light] if short else brentq(lambda h: part(h) - want, low, high, xtol=1e-9 * F) if part(high) < want else high
                top[heavy] = min(h, down * .999999)
                uei._need(top[heavy] < down or short, f"{tag}: the feed is already purer than asked")
            else:
                held = good * down
                heavier = sum(body[c] - top[c] for c in others)
                room = held / want - held - heavier
                short = room <= 0
                top[heavy], top[light] = down - held, F - max(min(room, F * .999999), 1e-9 * F)
            if others:
                ends = lambda c: math.log(max(top[c], 1e-12 * body[c]) / max(body[c] - top[c], 1e-12 * body[c]))
                rate = (ends(light) - ends(heavy)) / math.log(K[light] / K[heavy])
                for c in others:
                    r = math.exp(max(-60, min(60, ends(heavy) + rate * math.log(K[c] / K[heavy]))))
                    top[c] = body[c] * r / (1 + r)
        if short:
            other = sorted((c for c in s.n if c not in (light, heavy)), key=lambda c: -s[c])[:2]
            self.wrong[f"{tag} reaches its purity"] = f"{' and '.join(other)} in the feed leave{'s' if len(other) < 2 else ''} with the product, so it cannot reach {purity:g}%. Take {'them' if len(other) > 1 else 'it'} out first, by letting the feed down to a low pressure in a warm drum if it is a dissolved gas, or with a column before this one, or keep the condenser warmer"
        t = {c: v for c, v in top.items() if v > 0}
        at, whole, wet = condensed(t)
        uei._need(sum(wet.values()) > 0, f"{tag}: nothing condenses at the top at {at - 273.15:.0f} °C and {P:g} bar")
        end = {c: body[c] - top[c] for c in body}
        T_end = mix.boiling(end, P + .15)[0]
        one = self._new(top_name or f"{light} product", wet, at, P, 1.0)
        two = self._new(bottom_name or f"{heavy} from {label.lower()}", end, T_end, P + .15, 1.0)
        off = self._new(vent_name or f"{tag} vent gas", {c: v - wet.get(c, 0) for c, v in whole.items()}, at, P, 0.0)
        duty = (one.enthalpy() + two.enthalpy() + off.enthalpy() - s.enthalpy()) / 3.6e6
        self._unit(tag, "column", label, ins, [one, two, off] if off.total > 1e-9 * s.total else [one, two], duty, by="column", input=input,
                   distil=dict(light=light, heavy=heavy, P=P, reflux=reflux, stages=stages, fed=fed, body=body, top={c: v for c, v in wet.items()}, bottom=end, K=K, over=whole, T_top=at, T_end=T_end), reboiler=0.0, condenser=0.0, vapour=0.0)
        return Ends("distil", top=one, bottom=two, vent=off)

    def _column(self, u):
        """The inside of a distillation column: reflux, stages, heat and vapour. Done once, when the recycles have settled."""
        import mixtures as mix
        d = u.info["distil"]
        light, heavy, P, fed = d["light"], d["heavy"], d["P"], d["fed"]
        total = lambda n: sum(n.values())
        share = lambda n: {c: v / total(n) for c, v in n.items()}
        z = share(d["body"])
        H = lambda n, T, wet: Stream("", n, T, P, wet).enthalpy() / total(n)
        Tb, Td = mix.boiling(z, P)[0], mix.boiling(z, P, True)[0]
        low, high, gases = H(d["body"], Tb, 1.0), H(d["body"], Td, 0.0), {c: v for c, v in fed.n.items() if c not in d["body"]}
        now = (fed.enthalpy() - (Stream("", gases, fed._T, P, 0.0).enthalpy() if gases else 0)) / total(d["body"])
        q = min(3.0, max(-1.0, (high - now) / (high - low)))
        xD, xB = share({c: v for c, v in d["top"].items() if c in d["body"]}), share(d["bottom"])
        two = z[light] + z[heavy]
        if two > .97 and light in CONDENSE and heavy in CONDENSE:
            pair = lambda x: x.get(light, 0) / (x.get(light, 0) + x.get(heavy, 0))
            got = mix.mccabe(light, heavy, P, pair(z), q, pair(xD), pair(xB), d["reflux"], d["stages"])
        else:
            uei._need(not d["stages"], f"{u.tag}: stages can only be fixed for two substances. Leave it out")
            got = mix.shortcut(z, d["K"], light, heavy, q, (total(d["top"]), total(d["bottom"])), xD, xB, d["reflux"])
        D = total({c: v for c, v in d["top"].items() if c in d["body"]})
        hot = mix.boiling(xD, P, True)[0]
        inner = {c: v * D for c, v in xD.items()}
        reflux = got["R"] * (Stream("", inner, hot, P, 0.0).enthalpy() - Stream("", inner, d["T_top"], P, 1.0).enthalpy()) / 3.6e6
        over = (Stream("", d["over"], hot, P, 0.0).enthalpy() - sum(s.enthalpy() for i, s in enumerate(u.outs) if i != 1)) / 3.6e6
        condenser = reflux + over
        E = min(.9, .492 * (.3 * d["K"][light] / d["K"][heavy]) ** -.245)  # O'Connell, with 0.3 mPa s for a boiling liquid.
        u.info.update(got=got, q=q, trays=math.ceil((got["N"] - 1) / E), E=E, condenser=condenser, reboiler=u.heat + condenser, vapour=(got["R"] + 1) * D)
        if needed(d["T_end"] - 273.15) is None:
            self.wrong[f"{u.tag} can boil its bottom"] = f"The bottom is {d['T_end'] - 273.15:.0f} °C, too hot for steam. Lower the pressure of the column"

    def compress(self, tag, stream, P, stages=None, efficiency=0.78, T_between=40.0, label="Compressor", name=None, input=None, cool_last=False):
        """Compress a gas to P in bar, in stages with cooling between them. Water that condenses between stages is taken out."""
        ins, s = self._join(tag, stream)
        uei._need(P > s.P, f"{tag}: the outlet pressure {P:.1f} bar must be above the inlet {s.P:.1f} bar")
        stages = stages or max(1, math.ceil(math.log(P / s.P) / math.log(3.2)))
        ratio, now, work, water = (P / s.P) ** (1 / stages), Stream(s.name, {c: v - s.liquid().get(c, 0) for c, v in s.n.items()}, s._T, s.P), 0.0, dict(s.liquid())
        for k in range(stages):
            up = now.P * ratio
            main = max(now.n, key=now.n.get)
            real = now[main] / now.total > .97 and main in FLUID and _props("S", main, now._T, now.P)
            if real:
                from CoolProp.CoolProp import PropsSI
                ideal = (PropsSI("H", "P", up * 1e5, "S", real, FLUID[main]) - _props("H", main, now._T, now.P)) * now.mass / 1000
            else:
                S = sum(v * s0(c, now._T) for c, v in now.n.items())
                Ts = brentq(lambda t: sum(v * s0(c, t) for c, v in now.n.items()) - now.total * R * math.log(ratio) - S, now._T, now._T * 6 + 100)
                ideal = sum(v * (h0(c, Ts) - h0(c, now._T)) for c, v in now.n.items())
            W = ideal / efficiency
            out = Stream(now.name, now.n, now._T, up).warmed(now.enthalpy() + W)
            work += W
            if k < stages - 1 or cool_last:
                cold = Stream(now.name, out.n, T_between + 273.15, up)
                wet = cold.liquid() if max(cold.n.values()) / cold.total < .97 else {}
                for c, v in wet.items():
                    water[c] = water.get(c, 0) + v
                out = Stream(now.name, {c: v - wet.get(c, 0) for c, v in cold.n.items()}, cold._T, up)
            now = out
        result = self._new(name or s.name, now.n, now._T, P)
        outs = [result]
        if sum(water.values()) > 1e-9 * s.total:
            drops = self._new(f"{tag} condensate", water, T_between + 273.15, s.P, 1.0)
            outs.append(drops)
        net = (sum(o.enthalpy() for o in outs) - s.enthalpy() - work) / 3.6e6
        self._unit(tag, "compressor", label, ins, outs, net, work / 3.6e6, by="cooling water", input=input, stages=stages, efficiency=efficiency)
        return result

    def pump(self, tag, stream, P, efficiency=0.7, label="Pump", name=None):
        uei._need(P > stream.P, f"{tag}: the outlet pressure must be above the inlet")
        W = stream.mass / (950 if stream["H2O"] else 750) * (P - stream.P) * 100 / efficiency
        out = Stream(name or stream.name, stream.n, stream._T, P).warmed(Stream("", stream.n, stream._T, P).enthalpy() + W)
        self.streams.append(out)
        self._unit(tag, "pump", label, [stream], [out], (out.enthalpy() - stream.enthalpy() - W) / 3.6e6, W / 3.6e6)
        return out

    def valve(self, tag, stream, P, label="Letdown valve", name=None):
        out = Stream(name or stream.name, stream.n, stream._T, P).warmed(stream.enthalpy())
        self.streams.append(out)
        self._unit(tag, "valve", label, [stream], [out])
        return out

    def share_fuel(self, tag, stream, label="Fuel gas splitter", fuel_name="Fuel gas", rest_name=None):
        """Part a fuel gas in two: x.fuel, exactly what p.burn needs for the fired heaters so far, and x.rest, which is free to be recycled."""
        duty = sum(u.heat for u in self.units if u.by == "fired" and u.heat > 0 and not u.info.get("fuelled"))
        uei._need(duty > 0, f"{tag}: there is no fired heater before it that needs fuel")
        part = min(1.0, duty / max(_fire([stream])[2], 1e-9))
        fuel, rest = [self._new(n or f"{stream.name} left over", {c: v * k for c, v in stream.n.items()}, stream._T, stream.P, stream.wet) for n, k in ((fuel_name, part), (rest_name, 1 - part))]
        self._unit(tag, "splitter", label, [stream], [fuel, rest])
        return Ends("share_fuel", fuel=fuel, rest=rest)

    def burn(self, tag, fuels, duty=None, makeup=None, makeup_name="Fuel gas make-up", air_excess=0.10, T_air=25.0, T_stack=150.0, loss=0.02, P=1.05, label="Burners and stack", name="Flue gas"):
        """Burn fuels with air for the heat of fired heaters. duty is a list of the tags of those heaters, or None for all of them so far, or MW.
        makeup is the composition of extra fuel, which is added only as needed. Heat that is left over raises steam."""
        fuels = [s for s in (fuels if isinstance(fuels, (list, tuple)) else [fuels] if fuels else []) if s.total > 0]
        if duty is None:
            duty = [u.tag for u in self.units if u.by == "fired" and not u.info.get("fuelled")]
        if isinstance(duty, (list, tuple, str)):
            tags = [duty] if isinstance(duty, str) else duty
            uei._need(all(t in self.tags for t in tags), f"{tag}: duty names a unit that has not been made yet")
            duty = sum(u.heat for u in self.units if u.tag in tags)
            for u in self.units:
                if u.tag in tags:
                    u.info["fuelled"] = tag
        fire = lambda streams: _fire(streams, name, air_excess, T_air, T_stack, loss, P)
        got = fire(fuels)[2] if fuels else 0.0
        if got < duty - 1e-9:
            uei._need(makeup, f"{tag}: the fuels give {got:.3g} MW of the {duty:.3g} MW needed. Give makeup, such as {{'CH4': 1}}")
            one = _comp(makeup)
            each = fire([Stream("", one, 298.15, 3.0)])[2]
            k = (duty - got) / each
            extra = self._new(makeup_name, {c: v * k for c, v in one.items()}, 298.15, 3.0)
            extra.role, extra.end = "feed", makeup_name
            fuels = [*fuels, extra]
        air, flue, got, low = fire(fuels)
        air.role, air.end, flue.name = "feed", "Air", name
        self.streams += [air, flue]
        self._unit(tag, "furnace", label, [*fuels, air], [flue], (flue.enthalpy() - sum(s.enthalpy() for s in [*fuels, air])) / 3.6e6, by="burner", released=low, asked=duty, surplus=max(0.0, got - duty), lost=loss)
        return flue

    # ---------- After the run ----------

    def stream(self, name):
        """A stream by its number, its name, or the name of the feed or product."""
        found = [s for s in self.real if s.number == name or s.name == name or s.end == name]
        uei._need(found, f'there is no stream called "{name}". There are {", ".join(dict.fromkeys(s.name for s in self.real))}')
        return found[-1]

    def unit(self, tag):
        return next(u for u in self.units if u.tag == tag)

    feeds = property(lambda p: [s for s in p.real if s.role == "feed"])
    products = property(lambda p: [s for s in p.real if s.role == "product"])

    def _sizes(self):
        """First sizes by the usual short-cut rules, good for a cost study and a layout, not for purchase."""
        for u in self.units:
            Pmax = max([s.P for s in (*u.ins, *u.outs)] or [1])
            Tmax = max([s.T for s in (*u.ins, *u.outs)] or [25])
            z = u.size
            z["P"], z["T"] = max(Pmax * 1.1, Pmax + 2), Tmax + 30
            if not u.ins or not u.outs or not u.ins[0].total:
                continue
            if "distil" in u.info:
                d, n = u.info["distil"], u.info["vapour"] / 3600
                M = {c: v / sum(d["top"].values()) for c, v in d["top"].items()}
                rho = d["P"] * 100 * sum(v * mw(c) for c, v in M.items()) / R / d["T_top"]
                speed = .07 * math.sqrt((760 - rho) / rho)  # 80% of flooding for trays 0.6 m apart, by Souders and Brown.
                area = n * R * d["T_top"] / d["P"] / 100 / speed / .88
                D, L = max(.5, math.sqrt(4 * area / math.pi)), u.info["trays"] * .6 + 5
                z.update(D=D, L=L, count=1, basis=f"{u.info['trays']} trays, gas speed {speed:.2g} m/s", text=f"Ø{D:.1f} × {L:.0f} m")
                z["P"], z["T"] = max(d["P"] * 1.1, d["P"] + 2), d["T_end"] - 273.15 + 30
                continue
            gas = max((s for s in (*u.ins, *u.outs)), key=lambda s: s.volume)
            if u.kind == "reactor":
                rate = u.info.get("ghsv") or (8000 if u.info.get("fires") else 4000)
                V = sum(s.total for s in u.ins) * 22.414 / rate
                D = (4 * V / math.pi / 3) ** (1 / 3)
                z.update(D=D, L=3 * D, basis=f"{rate:.0f} m³ of gas (0 °C) an hour for each m³ of catalyst", text=f"Ø{D:.1f} × {3 * D:.1f} m, {V:,.0f} m³ of catalyst" if V >= 100 else f"Ø{D:.1f} × {3 * D:.1f} m, {V:.3g} m³ of catalyst")
            elif u.kind in ("drum", "vessel", "column", "psa"):
                rho = max(.05, sum(s.mass for s in u.ins) / 3600 / max(sum(s.volume for s in u.ins), 1e-9))
                top = max(u.outs, key=lambda s: s.volume)
                rho = max(.05, top.mass / 3600 / max(top.volume, 1e-9))
                k = {"drum": .1, "vessel": .1, "column": .035, "psa": .02}[u.kind]
                v = max(.05, k * math.sqrt(max(900 - rho, 100) / rho)) if u.kind != "psa" else .15
                n, busy = (1, 1) if u.kind != "psa" else (12, 4)  # A third of the beds take gas at any moment.
                D = max(.4, math.sqrt(4 * u.ins[0].volume / v / math.pi / busy))
                L = {"drum": 3 * D, "vessel": 3 * D, "column": max(20, 4 * D), "psa": 3 * D}[u.kind]
                n = math.ceil((D / 6.5) ** 2) * n if D > 6.5 else n
                D = min(D, 6.5)
                z.update(D=D, L=L if u.kind == "column" else 3 * D, count=n, basis=f"gas speed {v:.2g} m/s", text=f"{n} × Ø{D:.1f} × {L if u.kind == 'column' else 3 * D:.0f} m" if n > 1 else f"Ø{D:.1f} × {L if u.kind == 'column' else 3 * D:.0f} m")
            elif u.kind in ("heater", "cooler"):
                a, b, Q = u.ins[0]._T, u.outs[0]._T, abs(u.heat)
                if u.by == "fired":
                    z.update(area=Q * 1000 / 40, basis="40 kW for each m² of tube", D=max(2, math.sqrt(Q) * .8), L=max(4, math.sqrt(Q) * 1.6), text=f"{Q * 25:,.0f} m²")
                elif Q > 0:
                    if u.by == "steam raising":
                        t = _props("T", "H2O", 400, 1) and __import__("CoolProp.CoolProp", fromlist=["PropsSI"]).PropsSI("T", "P", u.info["steam_bar"] * 1e5, "Q", 0, "Water")
                        d1, d2, U = a - t, b - t, 300
                        u.info["Tsat"] = t - 273.15
                    elif u.by == "steam":
                        d1, d2, U = max(b + 30 - a, 5), 30, 400
                    else:
                        t1, t2 = (298.15, 308.15) if u.by != "chilled" else (253.15, 258.15)
                        d1, d2, U = a - t2, b - t1, 450 if u.outs[0].vapour < .999 else 200
                    d1, d2 = max(d1, 3), max(d2, 3)
                    m = (d1 - d2) / math.log(d1 / d2) if abs(d1 - d2) > 1e-6 else d1
                    A = Q * 1e6 / U / m
                    z.update(area=A, basis=f"{U} W/m²K, {m:.0f} °C mean difference", D=min(2.5, max(.4, (A / 900) ** .5)), L=6.0, count=max(1, math.ceil(A / 5600)), text=f"{A:,.0f} m²")
            elif u.kind == "exchanger":
                U = 150 if min(s.P for s in u.ins) < 10 else 300
                A = u.info["UA"] * (sum(s.total for s in u.ins) and self._k(u)) * 1000 / U
                z.update(area=A, basis=f"{U} W/m²K, closest approach {u.info['near']:.0f} °C", D=min(2.5, max(.4, (A / 900) ** .5)), L=6.0, count=max(1, math.ceil(A / 5600)), text=f"{A:,.0f} m²")
            elif u.kind in ("compressor", "pump"):
                z.update(D=max(.5, min(3, (u.power + .01) ** .33)), L=max(1, min(7, 2 * (u.power + .01) ** .33)), basis=f"{u.info.get('stages', 1)} stages" if u.kind == "compressor" else "70% efficiency", text=f"{u.power * 1000:.3g} kW" if u.power < 1 else _MW(u.power))
            elif u.kind == "furnace":
                Q = u.info["released"]
                z.update(D=max(1, math.sqrt(Q) * .35), L=max(12, 3 * math.sqrt(Q)), basis="heat released by the fuel", text=f"{_MW(Q)} fired")

    def _k(self, u):
        """How much the plant was scaled after the exchanger was worked out."""
        hot, out = u.info["duty_of"]
        now = (hot.enthalpy() - out.enthalpy()) / 3.6e6
        k = now / u.info["duty"] if u.info["duty"] else 1
        u.info["now"] = now
        return k

    def utilities(self):
        """What each unit takes from outside, or gives."""
        rows = []
        from CoolProp.CoolProp import PropsSI
        for u in self.units:
            if u.kind == "furnace":
                rows.append((u, "Fuel burnt", u.info["released"], u.info["released"], "MW (LHV)"))
                if u.info["surplus"] > .01 * u.info["released"]:
                    rows.append((u, "Heat left for steam", -u.info["surplus"], u.info["surplus"] * 3600 / 2100, "t/h"))
                continue
            if abs(u.heat) > 1e-6 and "distil" not in u.info:
                Q = u.heat
                if u.by == "steam raising":
                    P = u.info.get("steam_bar") or 10
                    gain = (PropsSI("H", "P", P * 1e5, "Q", 1, "Water") - PropsSI("H", "T", 378.15, "P", P * 1e5 + 1e5, "Water")) / 1000
                    rows.append((u, f"Steam raised at {P:.0f} bar", Q, -Q * 3600 / gain, "t/h"))
                elif u.by == "reboiler":
                    rows.append((u, "Heat given to the solvent reboiler", Q, -Q, "MW"))
                elif u.by == "steam":
                    bar = u.info.get("steam_bar")
                    rows.append((u, f"Steam used at {bar:g} bar", Q, Q * 3600 / self._latent(bar), "t/h") if strict() else (u, "Steam used for heating", Q, Q * 3600 / 2000, "t/h"))
                elif Q < 0 and u.by != "chilled":
                    rows.append((u, "Air cooling" if u.by == "air" else "Cooling water", Q, -Q * 3600 / 41.8, "t/h") if u.by != "air" else (u, "Air cooling", Q, -Q, "MW"))
                else:
                    rows.append((u, {"fired": "Fired heat", "electric": "Electric heat", "chilled": "Refrigeration"}.get(u.by, "Heat from the surroundings"), Q, abs(Q), "MW"))
            if self._cold(u):
                rows.append((u, "Electric power of the refrigeration", self._cold(u), self._cold(u) * 1000, "kW"))
            if "distil" in u.info:
                bar, C = needed(u.info["distil"]["T_end"] - 273.15) or 100, u.info["condenser"]
                rows += [(u, f"Steam used at {bar:g} bar in the reboiler", u.info["reboiler"], u.info["reboiler"] * 3600 / self._latent(bar), "t/h"), (u, "Refrigeration in the condenser", -C, C, "MW") if self._cold(u) else (u, "Cooling water in the condenser", -C, C * 3600 / 41.8, "t/h")]
            elif u.info.get("reboiler"):
                rows += [(u, "Low pressure steam for the reboiler", u.info["reboiler"], u.info["reboiler"] * 3600 / 2130, "t/h"), (u, "Cooling of the solvent", -u.info["reboiler"], u.info["reboiler"] * 3600 / 41.8, "t/h")]
            if u.power > 1e-9:
                rows.append((u, "Electric power", u.power, u.power * 1000, "kW"))
        return rows

    @staticmethod
    def _latent(bar):
        from CoolProp.CoolProp import PropsSI
        return (PropsSI("H", "P", bar * 1e5, "Q", 1, "Water") - PropsSI("H", "P", bar * 1e5, "Q", 0, "Water")) / 1000

    @staticmethod
    def _cold(u):
        """MW of electricity that refrigeration takes, at half of what is possible in theory."""
        cold = "distil" in u.info and u.info["distil"]["T_top"] < 303
        if not strict() or not cold and (u.by != "chilled" or u.heat >= 0 or not u.outs):
            return 0.0
        T = u.outs[0]._T - 8
        return (u.info["condenser"] if cold else -u.heat) * (313.15 - T) / T / .5

    @property
    def electricity(self):
        """All electric power, MW: machines, electric heaters and refrigeration."""
        return sum(u.power for u in self.units) + sum(u.heat for u in self.units if u.by == "electric" and u.heat > 0) + sum(self._cold(u) for u in self.units)

    def _steam(self):
        """Steam raised against steam needed, each at its own temperature: steam of a low pressure cannot heat what is hotter than itself.
        Returns the heat used, the heat that must be bought, and what is left of each pressure."""
        given = -sum(u.heat for u in self.units if u.by == "reboiler")
        have = sorted([[u.info.get("steam_bar") or 10, -u.heat] for u in self.units if u.by == "steam raising" and u.heat < 0])
        want = []
        for u in self.units:
            if u.info.get("reboiler"):
                straight = min(given, u.info["reboiler"])
                given -= straight
                want.append([(u.info["distil"]["T_end"] - 273.15 if "distil" in u.info else 120) + 10, u.info["reboiler"] - straight])
            if u.by == "steam" and u.heat > 0:
                want.append([u.outs[0].T + 10, u.heat])
        used = 0.0
        for T, q in sorted(want, reverse=True):
            for h in have:
                if boils(h[0]) >= T - 1e-6:
                    part = min(h[1], q)
                    h[1], q, used = h[1] - part, q - part, used + part
        return used, sum(q for _, q in want) - used, have

    def heat_use(self):
        """Where the heat of the plant goes: what it uses again, what is left over and what is lost."""
        from CoolProp.CoolProp import PropsSI
        num = lambda v: float(f"{v:.4g}") if abs(v) > 1e-6 else 0.0
        passed = sum(u.info.get("now", 0) for u in self.units if u.kind == "exchanger")
        given = -sum(u.heat for u in self.units if u.by == "reboiler")
        boilers = sorted(((u.info.get("steam_bar") or 10, -u.heat) for u in self.units if u.by == "steam raising" and u.heat < 0))
        raised, boil = sum(q for _, q in boilers), sum(u.info.get("reboiler", 0) for u in self.units)
        wanted = max(0.0, boil - given) + sum(u.heat for u in self.units if u.by == "steam" and u.heat > 0)
        used, left, power = min(raised, wanted), wanted, 0.0
        for P, q in boilers:  # The steam of the lowest pressure is used first. The rest could drive a turbine.
            spare = max(0.0, q - left)
            left = max(0.0, left - q)
            if P > 1:
                h, s = PropsSI("H", "P", P * 1e5, "Q", 1, "Water"), PropsSI("S", "P", P * 1e5, "Q", 1, "Water")
                power += spare * .8 * (h - PropsSI("H", "P", 1e4, "S", s, "Water")) / (h - PropsSI("H", "T", 318.15, "Q", 0, "Water"))
        if strict():
            used, wanted, left = self._steam()
            wanted, power = wanted + used, 0.0
            for P, spare in left:
                h, s = PropsSI("H", "P", P * 1e5, "Q", 1, "Water"), PropsSI("S", "P", P * 1e5, "Q", 1, "Water")
                power += spare * .8 * (h - PropsSI("H", "P", 1e4, "S", s, "Water")) / (h - PropsSI("H", "T", 318.15, "Q", 0, "Water"))
            boil = sum(u.info["condenser"] if "distil" in u.info else u.info.get("reboiler", 0) for u in self.units)
        cooled = -sum(u.heat for u in self.units if u.heat < 0 and u.by in ("cooling water", "air")) + boil
        fires = [u for u in self.units if u.kind == "furnace"]
        stack = sum(s.energy for u in fires for s in u.outs) + sum(u.info["lost"] * u.info["released"] for u in fires)
        rows = [["Used again", "Passed from hot to cold streams in exchangers", num(passed)], ["Used again", "Given straight to the solvent reboiler", num(min(given, boil) if boil else given)], ["Used again", "Raised as steam and used in the plant", num(used)],
                ["Left over", "Raised as steam that the plant does not need", num(raised - used)], ["Left over", "Fuel heat that no heater needs", num(sum(u.info["surplus"] for u in fires))],
                ["Lost", "To cooling water and air", num(cooled)], ["Lost", "Up the stack and from hot surfaces", num(stack)]]
        rows = [r for r in rows if r[2]]
        if wanted - used > .001 * max(wanted, 1e-9) and wanted > 0:
            rows.append(["Bought", "Steam that must come from outside", num(wanted - used)])
        again = passed + min(given, boil or given) + used
        if again > 0:
            uei.result("Heat used again inside the plant", num(again), "MW")
        gone = sum(s.lhv for s in self.feeds)
        if gone > 0 and self.main.lhv > 0:
            uei.result(f"Energy of the feeds that ends up in {self.main.name}", num(100 * self.main.lhv / gone), "% (LHV)")
        if rows:
            uei.table("Where the heat goes", ["", "Heat", "MW"], rows, tab="balance")
        if power > .01:
            uei.assume(f"The steam left over could make about {power:.3g} MW of electricity in a steam turbine. That turbine is not in this design")
        if any(s.x("O2") > .9 for s in self.feeds):
            ox = sum(s.mass for s in self.feeds if s.x("O2") > .9)
            uei.assume(f"Oxygen comes over the fence. Making it takes roughly {ox * .35 / 1e6:.2g} MW of electricity (about 350 kWh a tonne), which is not in the power of this plant")

    def balance(self):
        """Overall closures: mass, each element, and energy, as parts of what goes in."""
        ins, outs = self.feeds, self.products
        mass = (sum(s.mass for s in ins), sum(s.mass for s in outs))
        element = {}
        for sign, group in ((0, ins), (1, outs)):
            for s in group:
                for c, v in s.n.items():
                    for a, k in atoms(c).items():
                        element.setdefault(a.upper() if len(a) == 1 else a.capitalize(), [0.0, 0.0])[sign] += v * k
        heat, power = sum(u.heat for u in self.units), sum(u.power for u in self.units)
        energy = (sum(s.energy for s in ins) + power + max(heat, 0), sum(s.energy for s in outs) + max(-heat, 0))
        return mass, element, energy, heat, power

    def report(self, main=None, captured=None, capture=None, purity=None):
        """Results, checks and every table: streams, material and energy balances, utilities, equipment.
        capture is the part of all carbon that must be captured and purity that of the main product, in %: both become checks of the simulated result."""
        import cantera as ct
        real, seen = self.real, {c: max((s.x(c) for s in self.real), default=0) for c in NAMES}
        show = [c for c, v in sorted(seen.items(), key=lambda i: -sum(s[i[0]] for s in self.real)) if v > 1e-4]
        num = lambda v, d=4: float(f"{v:.{d}g}") if abs(v) > 1e-7 else 0.0
        main = main or (self.goal[0] if self.goal else max(self.products, key=lambda s: (s.lhv, s.mass)))
        feed = max(self.feeds, key=lambda s: (s.lhv, s.mass))
        best = max(main.n, key=main.n.get)
        mass, element, energy, heat, power = self.balance()
        self.main = main
        unit = getattr(self, "goal_unit", None) or "t/h"
        flow = lambda s: (num(s.mmscfd), "MMSCFD") if unit == "MMSCFD" else (num(s.mass / 1000), "t/h")
        uei.result(main.name, *flow(main))
        uei.result(f"{best} in {main.name}", num(100 * main.x(best)), "mol%")
        uei.result(feed.name, *flow(feed))
        carbon = sum(s.n[c] * atoms(c).get("C", 0) for s in self.feeds for c in s.n)
        held = captured if captured is not None else next((s for s in self.products if s.x("CO2") > .9 and s is not main), None)
        if held is not None and carbon and strict():
            uei.result("Carbon captured" if held.x("CO2") > .5 else f"Carbon that ends up in {held.name}", num(100 * sum(held.n[c] * atoms(c).get("C", 0) for c in held.n) / carbon), "% of all carbon fed")
            if held.x("CO2") > .5:
                uei.result("CO2 captured", num(held["CO2"] * mw("CO2") * 24 / 1000), "t/day")
        elif held is not None and carbon:
            uei.result("Carbon captured", num(100 * sum(held.n[c] * atoms(c).get("C", 0) for c in held.n) / carbon), "% of all carbon fed")
            uei.result("CO2 captured", num(held["CO2"] * mw("CO2") * 24 / 1000), "t/day")
        uei.result("Electric power", num(self.electricity if strict() else power), "MW")

        off = abs(mass[1] - mass[0]) / mass[0]
        uei.check("Material balance: mass in equals mass out", off < 1e-4, f"{mass[0] / 1000:,.2f} t/h in, {mass[1] / 1000:,.2f} t/h out, difference {off:.1e} of the feed")
        worst = max(element, key=lambda a: abs(element[a][1] - element[a][0]) / max(element[a][0], 1e-3 * sum(e[0] for e in element.values())))
        part = abs(element[worst][1] - element[worst][0]) / max(element[worst][0], 1e-9)
        uei.check("Every element balances", part < 1e-3 or abs(element[worst][1] - element[worst][0]) < 1e-3, f"{', '.join(element)} were counted in every feed and product. The worst is {worst}, off by {part:.1e}")
        gap = abs(energy[1] - energy[0]) / energy[0]
        uei.check("Energy balance: energy in equals energy out", gap < 5e-3, f"{energy[0]:,.2f} MW in, {energy[1]:,.2f} MW out, difference {gap:.1e}")
        if self.goal and self.goal[1]:
            want, have = self.goal[2], self.goal[0][self.goal[1]]
            uei.check("The plant makes the amount asked for", abs(have / want - 1) < 1e-3, f"{have:,.0f} kmol/h of {self.goal[1]} in {self.goal[0].name}, {want:,.0f} kmol/h asked for")
        assumed = self._assumed(main) if strict() else None
        if purity is not None:
            uei.check(f"{main.name} is at least {purity:g} mol% {best}", 100 * main.x(best) >= purity - 1e-6 * strict(), f"{100 * main.x(best):.2f} mol% in the simulation" + (f". This follows from what {assumed} is assumed to remove, so it is what that unit must be bought to do, not a prediction" if assumed else ""))
        for name, why in self.wrong.items():
            uei.check(name, False, why)
        if strict():
            self._inside()
            self._thrifty()
        if capture is not None:
            uei._need(held is not None and carbon, "report cannot find the captured CO2. Give it as captured=stream")
            part = 100 * sum(held.n[c] * atoms(c).get("C", 0) for c in held.n) / carbon
            uei.check(f"At least {capture:g}% of the carbon is captured", part >= capture, f"{part:.1f}% of all the carbon that enters, fuel included, leaves in {held.name}")
        if self.closed:
            uei.check("The recycles settled", True if self.rounds < 160 else False, f"{', '.join(self.closed)}: the same after {self.rounds} rounds, to 1 part in 10 million")
        for u in self.units:  # The equilibrium from Cantera against published equations.
            out = u.outs[0] if u.outs else None
            if u.kind == "reactor" and u.info.get("whole") and out and all(out.x(c) > 1e-6 for c in ("CO", "CO2", "H2", "H2O")) and 500 < out._T < 1700 and out._T + u.info["shift"] > 0:
                T = out._T + u.info["shift"]
                Z = 1000 / T - 1  # Twigg, Catalyst Handbook.
                have, book = out["CO2"] * out["H2"] / out["CO"] / out["H2O"], math.exp(Z * (Z * (.63508 - .29353 * Z) + 4.1778) + .31688)
                uei.check(f"{u.tag} agrees with the published shift constant", abs(have / book - 1) < .1, f"Cantera gives {have:.3f}, the Catalyst Handbook (Twigg) gives {book:.3f} at {T - 273.15:.0f} °C")
                if out.x("CH4") > 1e-6:
                    have = out["CO"] * out["H2"] ** 3 / out["CH4"] / out["H2O"] * (out.P / out.total) ** 2
                    book = math.exp(-(Z * (Z * (Z * (.2513 * Z - .3665) - .58101) + 27.1337) - 3.2770))
                    uei.check(f"{u.tag} agrees with the published methane reforming constant", abs(have / book - 1) < .15, f"Cantera gives {have:.4g} bar², the Catalyst Handbook (Twigg) gives {book:.4g} bar²")
                break

        phase = lambda s: "gas" if s.vapour > .995 else "liquid" if s.vapour < .005 else f"{100 * (1 - s.vapour):.0f}% liquid"
        cols = show[:9]
        uei.table("Stream table", ["No.", "Stream", "From", "To", "°C", "bar", "State", "t/h", "kmol/h", *[f"{c}, mol%" for c in cols], "Energy, MW"],
                  [[s.number, s.end or s.name, s.source or "outside", s.goes or "outside", num(s.T), num(s.P), phase(s), num(s.mass / 1000), num(s.total), *[num(100 * s.x(c), 3) if s.x(c) > 5e-6 else 0.0 for c in cols], num(s.energy)] for s in real], tab="balance")
        total = lambda group, c: sum(s[c] * mw(c) for s in group) / 1000
        rows = [[c, num(total(self.feeds, c)), num(total(self.products, c) - total(self.feeds, c)), num(total(self.products, c))] for c in show]
        uei.table("Material balance of the whole plant, t/h", ["Substance", "In with the feeds", "Made (+) or used (−)", "Out with the products"], rows + [["Total", num(mass[0] / 1000, 6), num((mass[1] - mass[0]) / 1000, 2), num(mass[1] / 1000, 6)]], tab="balance")
        uei.table("Elements, kmol/h", ["Element", "In", "Out", "Difference"], [[a, num(i, 6), num(o, 6), num(o - i, 2)] for a, (i, o) in element.items()], tab="balance")
        uei.table("What enters and leaves", ["", "Stream", "t/h", "kmol/h", "MMSCFD of gas", "Energy, MW"], [[w, s.end, num(s.mass / 1000), num(s.total), num(s.mmscfd) if s.vapour > .5 else "", num(s.energy)] for w, g in (("In", self.feeds), ("Out", self.products)) for s in g], tab="balance")
        rows = []
        for u in self.units:
            a, b = sum(s.energy for s in u.ins), sum(s.energy for s in u.outs)
            duty = u.info.get("now", 0)
            rows.append([u.tag, u.label, num(a), num(u.heat) if abs(u.heat) > 1e-9 else 0, num(u.power) if u.power else 0, num(b), f"{duty:.4g} MW passes between its streams" if duty else {"fired": "from the burners", "burner": "to the heaters, steam and losses"}.get(u.by, u.by) if abs(u.heat) > 1e-6 else ""])
        uei.table("Energy balance of every unit, MW", ["Unit", "Service", "In with streams", "Heat added", "Power added", "Out with streams", "Heat goes with"], rows, tab="balance")
        electric = sum(u.heat for u in self.units if u.by == "electric" and u.heat > 0) if strict() else 0.0
        heat -= electric
        rows = [["In", s.end, num(s.energy)] for s in self.feeds] + [["In", "Electric power to machines", num(power)]] + ([["In", "Electric power to heaters", num(electric)]] if electric else []) + ([["In", "Net heat supplied", num(heat)]] if heat > 0 else [])
        if electric:  # The same balance, with the electric heat shown by itself.
            energy = (sum(s.energy for s in self.feeds) + power + electric + max(heat, 0), sum(s.energy for s in self.products) + max(-heat, 0))
        rows += [["Out", s.end, num(s.energy)] for s in self.products] + ([["Out", "Net heat to steam, cooling and losses", num(-heat)]] if heat < 0 else [])
        uei.table("Energy balance of the whole plant, MW", ["", "Item", "MW"], rows + [["Total in", "", num(energy[0], 6)], ["Total out", "", num(energy[1], 6)]], tab="balance")
        use = self.utilities()
        if use:
            uei.table("Utilities", ["Unit", "Utility", "Heat or power, MW", "Amount", "Unit of amount"], [[u.tag, what, num(q), num(a), w] for u, what, q, a, w in use], tab="balance")
        self.heat_use()
        uei.table("Equipment list", ["Tag", "Equipment", "First size", "Design °C", "Design bar", "Sized by"], [row for u in self.units for row in ([u.tag, u.label, u.size.get("text", ""), round(u.size["T"]), num(u.size["P"], 3), u.size.get("basis", "")], *self._ends(u))], tab="equipment")
        uei.step("Enthalpy of every stream", "NASA data for each substance, with boiling and condensing from CoolProp", f"{len(real)} streams")
        uei.step("Chemical equilibrium", "lowest Gibbs energy, solved by Cantera " + ct.__version__, f"{sum(u.kind == 'reactor' for u in self.units)} reactors")
        if self.goal:
            uei.step("Plant size", f"all flows × one factor, so that {self.goal[0].name} meets the target", num(self.goal_amount), self.goal_unit)
        uei.assume("Steady running at full load. " + ("The gas phase of a mixture is taken as ideal" if strict() else "Gas mixtures are taken as ideal") + ", and nearly pure water, steam, CO2 and hydrogen as real fluids")
        uei.assume("The energy of a stream is its lower heating value plus its heat above 25 °C, with water as vapour. Liquid water therefore counts as slightly negative")
        if not strict():
            uei.assume("Water condenses as a pure liquid. Small amounts of gas that dissolve in it are left out")
        elif any(0 < 1 - s.vapour for s in real if len(s.n) > 1):
            uei.assume("What condenses and dissolves follows NRTL and Henry's law in water, alcohols and ammonia, and Peng-Robinson in hydrocarbons")
        if any(self._cold(u) for u in self.units):
            uei.assume("Refrigeration takes twice the electricity that is possible in theory, and gives its heat off at 40 °C")
        if any(u.kind in ("column", "psa") and "distil" not in u.info for u in self.units):
            uei.assume("Absorbers and PSA units are described by how much they remove. Their inside, solvent and cycle need a specialised program or the supplier")
        if any(u.kind == "reactor" and "reactions" not in u.info for u in self.units):
            uei.assume("Reactors reach the chemical equilibrium stated. Catalyst life and carbon formation were not studied")
        uei.assume("Equipment sizes are first estimates by short-cut rules, for a study and a layout only")

    def _assumed(self, s):
        """The unit whose assumed split decides how pure a stream is, or None when it was worked out."""
        for _ in range(12):
            u = next((u for u in self.units if u.tag == s.source), None)
            if u is None or len(u.ins) != 1 and u.kind != "exchanger":
                return None
            if u.info.get("assumed"):
                return u.tag
            if u.kind in ("reactor", "drum", "furnace") or "distil" in u.info:
                return None
            s = u.ins[u.outs.index(s)] if u.kind == "exchanger" else u.ins[0]
        return None

    def _ends(self, u):
        """The condenser and the reboiler of a distillation column, for the equipment list."""
        if "distil" not in u.info:
            return []
        d, C, B = u.info["distil"], u.info["condenser"], u.info["reboiler"]
        T, bar = d["T_top"] - 273.15, needed(d["T_end"] - 273.15) or 100
        a, b = (max(T - 35, 3), max(T + 5 - 25, 4)) if not self._cold(u) else (8, 13)
        mean, over = (b - a) / math.log(b / a) if abs(a - b) > 1e-6 else a, max(boils(bar) - d["T_end"] + 273.15, 5)
        return [[f"{u.tag} condenser", "Condenses the vapour from the top", f"{C * 1e6 / 700 / mean:,.0f} m²", round(u.size["T"]), float(f"{u.size['P']:.3g}"), f"700 W/m²K, {mean:.0f} °C mean difference"],
                [f"{u.tag} reboiler", "Boils the bottom", f"{B * 1e6 / 1000 / over:,.0f} m²", round(u.size["T"]), float(f"{u.size['P']:.3g}"), f"1000 W/m²K, {over:.0f} °C difference"]]

    def _inside(self):
        """What was found inside each distillation column, as results that the text can quote."""
        num = lambda v: float(f"{v:.4g}")
        for u in self.units:
            if "distil" not in u.info:
                continue
            i, d = u.info, u.info["distil"]
            got = i["got"]
            uei.step(f"{u.tag} smallest reflux ratio", f"{got['method']}, {d['light']} from {d['heavy']} at {d['P']:g} bar", num(got["Rmin"]))
            uei.step(f"{u.tag} reflux ratio", "fixed by the stages chosen" if d["stages"] else f"{d['reflux']:g} × the smallest", num(got["R"]))
            uei.step(f"{u.tag} ideal stages", f"with the reboiler as one of them, feed on stage {got['feed']} from the top", num(got["N"]))
            uei.step(f"{u.tag} trays", f"(ideal stages − 1) / {i['E']:.2f}, the efficiency by O'Connell", i["trays"])
            uei.step(f"{u.tag} reboiler", "energy balance over the column", num(i["reboiler"]), "MW")
            uei.step(f"{u.tag} condenser", "reflux and product condensed", num(i["condenser"]), "MW")
            for s, end in ((u.outs[0], "top"), (u.outs[1], "bottom")):
                best = max(s.n, key=s.n.get)
                uei.step(f"{u.tag} {end}, {best}", f"{s.T:.0f} °C and {s.P:.3g} bar", num(100 * s.x(best)), "mol%")

    def _thrifty(self, near=15.0):
        """Is heat bought that the plant could have taken from its own hot streams?"""
        found = self._targets(near)
        if not found:
            return
        least, all_cold = found[4], float(found[1][1][-1])
        bought = self.bought
        room = max(.25 * all_cold, .05)
        uei.check("The plant uses its own heat before it buys any", bought <= least + room, f"{bought:.3g} MW of heat is bought, as steam, electric heat or extra fuel. With every hot stream used, {least:.3g} MW would be enough" + ("" if bought <= least + room else ". Heat the cold streams with the hottest streams through p.exchange first, and raise steam only from what is left"))

    @property
    def bought(self):
        """MW of heat from outside: steam that the plant does not make, electric heat, and fuel that was added for the burners."""
        extra = sum(s.lhv for u in self.units if u.kind == "furnace" for s in u.ins if s.role == "feed" and s.lhv > 0)
        return self._steam()[1] + sum(u.heat for u in self.units if u.by == "electric" and u.heat > 0) + extra

    # ---------- The simulation, seen ----------

    def path(self):
        """The main line of the plant: from the main product back to where it began."""
        s, line = getattr(self, "main", None) or (self.goal[0] if self.goal else self.products[0]), []
        while s and s not in line:
            line.append(s)
            u = next((u for u in self.units if u.tag == s.source), None)
            if u is None or not u.ins:
                break
            if u.kind == "exchanger":
                s = u.ins[u.outs.index(s)]
            else:
                want = max(line[0].n, key=line[0].n.get)
                carry = lambda x: x.lhv + 1e-6 * x.mass
                s = max((x for x in u.ins if x.role != "recycle"), key=carry, default=u.ins[0])
            if s and s.role == "recycle":  # Go on from where the recycle came back.
                s = next(x for x in self.streams if x.role == "return" and x.joins is s)
        return line[::-1]

    def show(self, sweeps=()):
        """Curves along the plant, heat recovery, any sweeps, and the plant in 3D.
        sweeps: [(title, setting, values, {"Name": function of the plant}, x_label, y_label), ...] runs the plant again for each value."""
        self.model()
        line = self.path()
        if len(line) > 2:
            marks = [f"{s.number}" for s in line]
            at = list(range(1, len(line) + 1))
            uei.plot("Temperature along the main line", at, {"Temperature": [s.T for s in line]}, "stream number", "°C", marks=marks)
            uei.plot("Pressure along the main line", at, {"Pressure": [s.P for s in line]}, "stream number", "bar", marks=marks)
            top = sorted({c for s in line for c in s.n}, key=lambda c: -max(s.x(c) for s in line))[:6]
            uei.plot("Composition along the main line", at, {c: [100 * s.x(c) for s in line] for c in top}, "stream number", "mol%", marks=marks)
            uei.table("The main line, step by step", ["Stream", "Leaves", "°C", "bar", "t/h"], [[s.number, s.source or s.end, round(s.T, 1), round(s.P, 2), float(f"{s.mass / 1000:.4g}")] for s in line], tab="model")
        for u in self.units:
            got = u.info.get("got") or {}
            if "path" in got:
                x = got["x"]
                px, py = zip(*got["path"])
                grid = np.unique(np.concatenate([x, px]))
                walk = np.interp(grid, px[::-1], py[::-1])
                span = (grid >= min(px)) & (grid <= max(px))
                steps = np.full(len(grid), np.nan)
                for (a, ya), (b, yb) in zip(got["path"], got["path"][1:]):
                    if abs(ya - yb) < 1e-12:
                        steps[(grid > min(a, b)) & (grid <= max(a, b))] = ya
                line = np.where(span, got["op"](grid), np.nan)
                c = u.info["distil"]
                uei.plot(f"{u.tag}: stages between liquid and vapour at {c['P']:g} bar", grid * 100, {"Equilibrium": np.interp(grid, x, got["y"]) * 100, "Operating lines": np.minimum(line, 1) * 100, "Stages": steps * 100, "Vapour equal to liquid": grid * 100}, f"{c['light']} in the liquid, mol%", f"{c['light']} in the vapour, mol%")
        for title, setting, values, outputs, *labels in sweeps:
            uei._need(setting in self.settings or callable(self.build), "a sweep needs the name of a setting of the build function")
            found = {k: [] for k in outputs}
            good = []
            for v in values:
                try:
                    Plant._start = (self.held, 1e-5)  # A sweep starts from this plant, which saves most of the rounds.
                    q = Plant(self.title, self.build, **{**self.settings, setting: v})
                    got = {k: float(f(q)) for k, f in outputs.items()}
                except (ValueError, RuntimeError):
                    continue  # This value cannot work, so the curve has no point there.
                finally:
                    Plant._start = ({}, 1e-7)
                good.append(v)
                for k in outputs:
                    found[k].append(got[k])
            uei._need(len(good) > 1, f'the sweep "{title}" worked for fewer than two values')
            uei.plot(title, good, found, *(labels or [setting]))
        self.pinch()

    def _targets(self, near=15.0):
        """The hot and the cold streams put together, and the least heat and cooling from outside when they are never closer than this."""
        hot, cold = [], []
        for u in self.units:
            pairs = [(u.ins[0], u.outs[0])] if u.kind in ("heater", "cooler") and len(u.ins) == 1 else [(u.ins[0], u.outs[0]), (u.ins[1], u.outs[1])] if u.kind == "exchanger" else []
            for a, b in pairs:
                steps = np.linspace(a._T, b._T, 17)
                if a.x("H2O") > .97:  # Water boils or condenses at one temperature.
                    boil = brentq(lambda t: psat("H2O", t) - (a.P + b.P) / 2, 280, 646)
                    if min(a._T, b._T) < boil < max(a._T, b._T):
                        steps = np.unique(np.concatenate([steps, [boil - .2, boil + .2]]))[::1 if b._T > a._T else -1]
                body = Stream("", a.n, a._T, (a.P + b.P) / 2)
                H = np.array([body.enthalpy(t) for t in steps]) / 3.6e6
                (hot if b._T < a._T else cold).append((steps, H))
        if strict():  # Reactors and columns take and give heat too, at one temperature.
            for u in self.units:
                flat = lambda T, q: (np.array([T, T + .5]), np.array([0.0, q]))
                if u.kind == "reactor" and u.by in ("steam raising", "cooling water") and u.heat < 0:
                    hot.append(flat(u.outs[0]._T - .5, -u.heat))
                elif u.kind == "reactor" and u.heat > 0:
                    cold.append(flat(u.outs[0]._T, u.heat))
                if u.info.get("reboiler"):
                    cold.append(flat(u.info["distil"]["T_end"] if "distil" in u.info else 393.15, u.info["reboiler"]))
                if u.info.get("condenser"):
                    hot.append(flat(u.info["distil"]["T_top"] - .5, u.info["condenser"]))
        if not hot or not cold:
            return None
        def curve(parts):
            T = np.unique(np.concatenate([p[0] for p in parts]))
            Q = np.zeros(len(T))
            for t, h in parts:
                o = np.argsort(t)
                Q += np.interp(T, t[o], h[o]) - h[o][0]
            return T, Q
        (Th, Qh), (Tc, Qc) = curve(hot), curve(cold)
        def gap(shift):  # Smallest temperature difference when the cold curve starts at this duty.
            q = np.linspace(max(0, shift), min(Qh[-1], shift + Qc[-1]), 300)
            return np.min(np.interp(q, Qh, Th) - np.interp(q - shift, Qc, Tc)) if q[-1] > q[0] else math.inf
        low, high = 0.0, float(Qh[-1])
        if gap(low) < near:
            for _ in range(50):
                mid = (low + high) / 2
                low, high = (low, mid) if gap(mid) >= near else (mid, high)
        shift = high if gap(low) < near else low
        heat_min, cool_min = max(0.0, shift + Qc[-1] - Qh[-1]), shift
        return (Th, Qh), (Tc, Qc), low, high, heat_min, cool_min, shift

    def pinch(self, near=15.0):
        """Composite curves: how much of the heat the plant could recover from itself."""
        found = self._targets(near)
        if not found:
            return
        (Th, Qh), (Tc, Qc), low, high, heat_min, cool_min, shift = found
        q = np.unique(np.concatenate([np.linspace(0, Qh[-1], 160), np.linspace(shift, shift + Qc[-1], 160)]))
        uei.plot(f"Heat recovery: hot and cold streams at {near:.0f} °C apart", q, {"Hot streams, being cooled": np.where(q <= Qh[-1] + 1e-9, np.interp(q, Qh, Th) - 273.15, np.nan), "Cold streams, being heated": np.where((q >= shift - 1e-9) & (q <= shift + Qc[-1] + 1e-9), np.interp(q - shift, Qc, Tc) - 273.15, np.nan)}, "heat passed, MW", "°C")
        now_h = sum(u.heat for u in self.units if u.kind == "heater") if not strict() else self.bought
        now_c = -sum(u.heat for u in self.units if u.kind == "cooler") if not strict() else sum(u.info.get("condenser", 0) - (min(u.heat, 0) if u.kind in ("cooler", "reactor") else 0) for u in self.units) - self._steam()[0]
        num = lambda v: float(f"{v:.4g}")
        uei.table("Heat recovery target", ["", "In this design, MW", "Least possible, MW"], [["Heat supplied from outside" if not strict() else "Heat bought from outside", num(now_h), num(heat_min)], ["Heat removed by coolers and boilers", num(now_c), num(cool_min)]], tab="model")

    def model(self):
        """A simple 3D view of the plant, coloured by temperature. Sizes are the first sizes of the equipment."""
        nodes, quads, tris, lines, heat = [], [], [], [], []
        def drum(x, y, z, D, L, T, lying=False, taper=1.0):
            base, k = len(nodes), 18
            for end, r in ((0, D / 2), (L, D / 2 * taper)):
                for i in range(k):
                    a = 2 * math.pi * i / k
                    c, s = r * math.cos(a), r * math.sin(a)
                    nodes.append((x - L / 2 + end, y + c, z + D / 2 + s) if lying else (x + c, y + s, z + end))
                    heat.append(T)
            for end in (0, L):
                nodes.append((x - L / 2 + end + (-D * .2 if end == 0 else D * .2), y, z + D / 2) if lying else (x, y, z + end + (-D * .15 if end == 0 else D * .2 * taper)))
                heat.append(T)
            for i in range(k):
                j = (i + 1) % k
                quads.append((base + i, base + j, base + k + j, base + k + i))
                tris.extend([(base + 2 * k, base + j, base + i), (base + 2 * k + 1, base + k + i, base + k + j)])
        def box(x, y, z, a, b, c, T):
            base = len(nodes)
            for i in range(8):
                nodes.append((x + (i & 1) * a - a / 2, y + (i >> 1 & 1) * b - b / 2, z + (i >> 2) * c)); heat.append(T)
            quads.extend([tuple(base + i for i in q) for q in ((0, 1, 3, 2), (4, 6, 7, 5), (0, 4, 5, 1), (2, 3, 7, 6), (0, 2, 6, 4), (1, 5, 7, 3))])
        big = [u for u in self.units if u.kind not in ("mixer", "splitter", "valve")]
        x, row, place, per = 0.0, 0, {}, math.ceil(len(big) / 2) if len(big) > 6 else len(big)
        for i, u in enumerate(big):
            if i == per:
                x, row = 0.0, 1
            z, n = u.size, u.size.get("count", 1)
            D, L = z.get("D", 1.5), z.get("L", 3.0)
            lying = u.kind in ("heater", "cooler", "exchanger") and u.by != "fired" or u.kind in ("pump",)
            wide = L if lying or u.kind == "compressor" else D * 1.1
            x += wide / 2 + 2.5
            y = row * 26.0
            T = (u.outs[0] if u.outs else u.ins[0]).T
            for k in range(min(n, 8)):
                off = k * D * 1.35 * (1 if row else -1)
                if u.by == "fired" and u.kind == "heater":
                    box(x, y, 0, D, D, L * .6, T); drum(x, y, L * .6, D * .28, L * .7, u.ins[0].T, taper=.8)
                elif u.kind == "furnace":
                    box(x, y, 0, D * 1.6, D * 1.6, D * 1.6, T); drum(x, y, D * 1.6, D * .5, max(6, L - D * 1.6), T, taper=.7)
                elif u.kind == "compressor":
                    box(x, y, 0, L, D * 1.4, .5, 25.0); drum(x - L * .18, y, .6, D, L * .55, T, True); drum(x + L * .3, y, .8, D * .7, L * .3, 40.0, True)
                else:
                    drum(x, y + off, .8 if lying else 1.5, D, L, T, lying)
            place[u.tag] = (x, y, (.8 + D if lying else 1.5 + L * .8) if u.kind not in ("compressor",) else D + .6, T)
            x += wide / 2 + 2.5
        for s in self.real:  # Pipes: up, across the rack and down.
            a, b = place.get(self._solid(s, "source", place)), place.get(self._solid(s, "goes", place))
            if a and b and a != b:
                rack = 8.0 + (s.number % 6) * .8
                y = 13.0 + (s.number % 3 - 1) * .8 if a[1] != b[1] else a[1] + (6.0 if a[1] == 0 else -6.0)
                path = [(a[0] + .4, a[1], a[2]), (a[0] + .4, y, a[2]), (a[0] + .4, y, rack), (b[0] - .4, y, rack), (b[0] - .4, y, b[2]), (b[0] - .4, b[1], b[2])]
                path = [q for k, q in enumerate(path) if not k or q != path[k - 1]]
                base = len(nodes)
                nodes.extend(path); heat.extend([s.T] * len(path))
                lines.extend([(base + i, base + i + 1) for i in range(len(path) - 1)])
        if quads:
            uei.mesh("The plant in 3D, coloured by temperature", nodes, triangles=tris, quads=quads, lines=lines, values=heat, unit="°C")

    def _solid(self, s, side, place):
        """The real equipment at one end of a stream, looking through mixers, splitters and valves."""
        tag, seen = getattr(s, side), 0
        while tag and tag not in place and seen < 6:
            u = next((u for u in self.units if u.tag == tag), None)
            near = (u.ins if side == "source" else u.outs) if u else []
            if not near:
                return None
            tag, seen = getattr(max(near, key=lambda x: x.mass), side), seen + 1
        return tag

    # ---------- Drawings ----------

    def drawing(self, title=None):
        """The block flow diagram, the process flow diagram, then the piping and instrumentation diagrams with their lists."""
        if uei.BRAND == "Nucle":
            self.block(title)
        self.flow(title)
        self.pid(title)

    def _say(self, s):
        """What is known about one stream, for the person who clicks on it."""
        goes = s.joins.goes if s.role == "return" else s.goes
        known = [f"Stream {s.number}", f"from {s.source}" if s.source else "comes into the plant", f"to {goes}" if goes and goes != "recycle" and s.role != "product" else "leaves the plant"]
        v, f = s.vapour, lambda x: f"{x:,.0f}" if abs(x) >= 1000 else f"{x:.3g}"
        facts = [["Flow", f"{f(s.mass / 1000)} t/h, {f(s.total)} kmol/h"], ["Temperature", f"{s.T:.0f} °C"], ["Pressure", f"{s.P:.3g} bar"], ["State", "Gas" if v > .999 else "Liquid" if v < .001 else f"{100 * v:.0f} mol% gas, the rest liquid"]]
        mix = sorted(((s.x(c), c) for c in s.n if s.x(c) > 5e-5), reverse=True)
        facts += [[c, f"{100 * x:.3g} mol%"] for x, c in mix[:6]]
        return {"name": s.end or s.name, "where": ", ".join(known), "facts": facts, "ask": [s.end or "", s.name] + ([s.source] if s.source else []) + (["@scale"] if self.goal and self.goal[0] is s else [])}

    def _tell(self, u):
        """What is known about one unit."""
        out, names = u.outs[0], lambda many: ", ".join(dict.fromkeys(str(s.number) for s in many if s.number))
        facts = [["Outlet", f"{out.T:.0f} °C, {out.P:.3g} bar"]]
        if abs(u.heat) > 1e-6:
            facts.append(["Heat added" if u.heat > 0 else "Heat removed", _MW(abs(u.heat))])
        elif u.info.get("duty"):
            facts.append(["Heat exchanged", _MW(abs(u.info["duty"]))])
        if abs(u.power) > 1e-6:
            facts.append(["Power", _MW(u.power) if u.power >= .1 else f"{u.power * 1000:.3g} kW"])
        if "distil" in u.info:
            facts = [f for f in facts if not f[0].startswith("Heat ")] + [["Top", f"{out.T:.0f} °C, {out.P:.3g} bar"], ["Bottom", f"{u.outs[1].T:.0f} °C, {u.outs[1].P:.3g} bar"], ["Reflux ratio", f"{u.info['got']['R']:.3g}"], ["Trays", f"{u.info['trays']}"], ["Reboiler", _MW(u.info["reboiler"])], ["Condenser", _MW(u.info["condenser"])]]
        elif u.by and abs(u.heat) > 1e-6:
            facts.append(["Heated by" if u.heat > 0 else "Cooled by", u.by])
        if u.size.get("text"):
            facts += [["Size", u.size["text"]], ["Design", f"{u.size['T']:.0f} °C, {u.size['P']:.0f} bar"]]
        return {"name": f"{u.tag}, {u.label}", "where": f"Streams in: {names(u.ins) or 'none'}. Streams out: {names(u.outs) or 'none'}", "facts": facts, "ask": [u.tag], "inputs": [u.input] if u.input else []}

    def _about(self):
        """The same for everything on the flow diagrams and P&IDs, by the name that it has there."""
        out = {u.tag: self._tell(u) for u in self.units}
        for s in self.real:
            one = self._say(s)
            for key in (str(s.number), f"in {s.number}", f"out {s.number}", s.end, s.name):
                if key and key not in out:
                    out[key] = one
        return out

    def block(self, title=None):
        """The block flow diagram: the main steps, and what flows between them."""
        main = {"reactor", "column", "psa", "furnace", "drum", "vessel", "compressor", "expander"}
        find, goes = {u.tag: u for u in self.units}, lambda s: s.joins.goes if s.role == "return" else s.goes
        after = {u.tag: [t for s in u.outs if s.total > 0 and s.role != "product" and (t := goes(s)) in find] for u in self.units}
        home = {u.tag: u.tag for u in self.units if u.kind in main} or {u.tag: u.tag for u in self.units}

        def ahead(s, seen=()):  # The step that a stream is on its way to. In an exchanger each side goes its own way.
            t = None if s.role == "product" else goes(s)
            if t in home or t not in find or t in seen:
                return home.get(t)
            u = find[t]
            outs = [u.outs[u.ins.index(s)]] if u.kind == "exchanger" and len(u.ins) == len(u.outs) == 2 and s in u.ins else sorted(u.outs, key=lambda o: -o.mass)
            return next((h for o in outs if o.total > 0 and (h := ahead(o, (*seen, t)))), None)

        def behind(u, seen=()):
            return next((h for s in sorted(u.ins, key=lambda s: -s.mass) if s.source in find and s.source not in seen and (h := home.get(s.source) or behind(find[s.source], (*seen, u.tag)))), None)
        # Heaters, coolers, mixers, pumps and valves belong to the step that they serve: the next one, or else the one before.
        more = {u.tag: next((h for s in u.outs if s.total > 0 and (h := ahead(s))), None) or behind(u) for u in self.units if u.tag not in home}
        home.update({k: v for k, v in more.items() if v})
        for u in self.units:
            home.setdefault(u.tag, u.tag)
        same = lambda a, b: a.kind == b.kind == "compressor" and len(set(after[a.tag])) == 1
        for u in self.units:  # Compressors one after the other are one step.
            for t in after[u.tag]:
                if home[u.tag] != home[t] and same(find[home[u.tag]], find[home[t]]) and home[u.tag] == u.tag and home[t] == t:
                    old = home[u.tag]
                    home.update({k: home[t] for k, v in home.items() if v == old})
        steps = {}
        for u in self.units:
            steps.setdefault(home[u.tag], []).append(u)
        boxes, arrows = [], {}
        for tag, many in steps.items():
            u = find[tag]
            out, tags = u.outs[0], [m.tag for m in many]
            words = f"{out.T:.0f} °C, {out.P:.3g} bar" if u.kind != "compressor" else f"to {out.P:.3g} bar"
            heat, power = sum(m.heat for m in many), sum(m.power for m in many)
            boxes.append({"id": tag, "label": u.label, "note": words + "\n" + (", ".join(tags) if len(tags) <= 3 else f"{tags[0]} and {len(tags) - 1} more"), "ask": tags, "where": f"This step holds {', '.join(f'{m.tag} ({m.label})' for m in many)}"[:160],
                          "facts": [["Outlet", f"{out.T:.0f} °C, {out.P:.3g} bar"], *([["Heat added" if heat > 0 else "Heat removed", _MW(abs(heat))]] if abs(heat) > .001 else []), *([["Power", _MW(power)]] if abs(power) > .001 else [])], "inputs": list(dict.fromkeys(m.input for m in many if m.input))})
        for s in self.real:
            a = home.get(s.source) if s.source else s.end
            b = s.end if s.role == "product" else home.get(goes(s))
            if a and b and a != b:
                arrows.setdefault((a, b), []).append(s)
        ends = {s.end: f"{s.end} " if s.end in find else s.end for s in (*self.feeds, *self.products)}  # A stream and a unit never share a name.
        tons, lines = lambda m: f"{m / 1000:.3g} t/h" if m < 1e6 else f"{m / 1000:,.0f} t/h", []
        for (a, b), many in sorted(arrows.items(), key=lambda x: min(s.role in ("return", "feed", "product") for s in x[1])):
            big = max(many, key=lambda s: s.mass)
            outside = big.role in ("feed", "product")
            lines.append({"from": ends.get(a, a) if a not in find else a, "to": ends.get(b, b) if b not in find else b, "label": "" if outside or re.sub(r" outlet$", "", big.name) in (*find, *(u.label for u in self.units)) else big.name, "note": tons(sum(s.mass for s in many)),
                          "about": self._say(big) if len(many) == 1 else {"name": " and ".join(dict.fromkeys(s.name for s in many[:3])), "facts": [[f"Stream {s.number}", f"{tons(s.mass)}, {s.T:.0f} °C, {s.P:.3g} bar"] for s in many[:8]], "ask": []}})
        uei.blocks(f"{title or self.title}, block flow diagram", boxes, lines, notes=["Each block is one step of the plant. The flow diagram shows every item of equipment."], about={b["id"]: {"facts": b["facts"], "inputs": b["inputs"]} for b in boxes})

    def flow(self, title=None):
        """The process flow diagram. A large plant, or one with several recycles, is drawn as a main line and its services."""
        if len(self.units) > 14 or sum(s.role == "return" for s in self.real) > 1:
            return self._long_flow(title or self.title)
        units, streams = [], []
        for s in self.feeds:
            units.append({"id": f"in {s.number}", "kind": "feed", "label": s.end})
        for u in self.units:
            units.append({"id": u.tag, **self._drawn(u)})
        for s in self.products:
            units.append({"id": f"out {s.number}", "kind": "product", "label": s.end})
        for s in self.real:
            a = s.source or f"in {s.number}"
            b = f"out {s.number}" if s.role == "product" else s.joins.goes if s.role == "return" else s.goes
            if a and b and b != "recycle":
                streams.append({"id": str(s.number), "from": a, "to": b, "tone": "hot" if s.T > 250 else "cold" if s.vapour < .5 else None})
        uei.flowsheet(f"{title or self.title}, process flow diagram", units, streams, notes=["Numbers in the diamonds are the streams of the stream table."], **({"about": self._about()} if uei.BRAND == "Nucle" else {}))

    @staticmethod
    def _drawn(u):
        """How a unit appears on the flow diagram."""
        out = u.outs[0]
        what = f"{out.T:.0f} °C, {out.P:.0f} bar" if u.kind in ("reactor", "heater", "cooler", "exchanger") else _MW(u.power) if u.kind == "compressor" else f"{u.power * 1000:.3g} kW" if u.kind == "pump" else ""
        return {"kind": {"drum": "vessel", "psa": "filter"}.get(u.kind, u.kind), "label": u.label, **({"note": what, **({"input": u.input} if u.input else {})} if what else {})}

    def _long_flow(self, title, wide=5, deep=3):
        """Units in rows, read like text. What comes from or goes to somewhere else is marked with where."""
        from sheets import UNITS, Sheet, _symbol
        find = {u.tag: u for u in self.units}
        line = list(dict.fromkeys(s.source for s in self.path() if s.source))
        rest = [u.tag for u in self.units if u.tag not in line]
        size = wide * deep
        pages = [p[k:k + size] for p in (line, rest) for k in range(0, len(p), size)]
        sheet_of = {t: n for n, p in enumerate(pages, 1) for t in p}
        goes = lambda s: None if s.role == "product" else s.joins.goes if s.role == "return" else s.goes
        for n, page in enumerate(pages, 1):
            what = "main line" if n <= math.ceil(len(line) / size) else "services"
            d = Sheet(f"{title}, flow diagram {n} of {len(pages)}: {what}" if len(pages) > 1 else f"{title}, process flow diagram")
            d.free, d.about = True, self._about()
            at = {t: (57 + 74 * (k % wide), 240 - 82 * (k // wide)) for k, t in enumerate(page)}
            half = {t: [v * .42 for v in UNITS[self._drawn(find[t])["kind"]][:2]] for t in page}
            place = lambda t: f"{t}, sheet {sheet_of[t]}" if sheet_of[t] != n else t
            def mark(s, x, y):
                w = 3.8 + len(str(s.number)) * .8
                d.poly([(x - w, y), (x, y + 3.8), (x + w, y), (x, y - 3.8)], "thin", "butter", part=str(s.number))
                d.text(x, y - 1.1, str(s.number), 2.1, "middle", part=str(s.number))
            tone = lambda s: "hot" if s.T > 250 else "cold" if s.vapour < .5 else "pipe"
            joined = set()
            for a, b in zip(page, page[1:]):  # The line from each unit to the next one.
                s = next((s for s in self.real if s.source == a and goes(s) == b), None)
                if s is None:
                    continue
                joined.add(s.number)
                (x, y), (X, Y) = at[a], at[b]
                if y == Y:
                    d.arrow(x + half[a][0], y, X - half[b][0], Y, tone(s))
                    mark(s, (x + half[a][0] + X - half[b][0]) / 2, y)
                else:
                    right, left, mid = x + half[a][0] + 6, X - half[b][0] - 11, Y + 41
                    d.poly([(x + half[a][0], y), (right, y), (right, mid), (left, mid), (left, Y), (X - half[b][0] - 5, Y)], tone(s), closed=False)
                    d.arrow(X - half[b][0] - 5, Y, X - half[b][0], Y, tone(s))
                    mark(s, (right + left) / 2, mid)
            for t in page:
                (x, y), (w, h), u = at[t], half[t], find[t]
                for k, s in enumerate(s for s in self.real if goes(s) == t and s.number not in joined):
                    high, drop = y + h + 9 + 9 * k, x - 2.5 * k + 1
                    d.poly([(x - 42, high), (drop, high), (drop, y + h + 4)], tone(s), closed=False)
                    d.arrow(drop, y + h + 4, drop, y + h * (.55 if u.kind == "mixer" else 1), tone(s))
                    mark(s, x - 5.5 - 2.5 * k, high)
                    d.text(x - 42, high + 1.4, f"From {place(s.source)}" if s.source else s.end, 2.2, bold=not s.source, part=s.end or s.name)
                for k, s in enumerate(s for s in self.real if s.source == t and s.number not in joined):
                    low, side = y - 13 - 10 * k, x + w + 5 - 2 * k
                    start = y - h * (.3 + .25 * k)
                    d.poly([(x + w, start), (side, start), (side, low), (side + 25, low)], tone(s), closed=False)
                    d.arrow(side + 25, low, side + 30, low, tone(s))
                    mark(s, side + 9, low)
                    to = goes(s)
                    d.text(side + 15, low + 1.4, f"To {place(to)}" if to else s.end, 2.2, bold=not to, part=s.end or s.name)
                _symbol(d, {"id": t, **self._drawn(u)}, (x, y), (2 * w, 2 * h), .84, .85, 17)
            d.note("Numbers in the diamonds are the streams of the stream table.")
            d.done()

    def pid(self, title=None, per=3):
        from pid import draw
        draw(self, title or self.title, per)
