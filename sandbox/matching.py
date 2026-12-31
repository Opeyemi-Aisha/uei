"""Matches a model to measured data: system identification, parameter estimation, calibration, history matching."""
import datetime
import math
import time
from pathlib import Path

import numpy as np

import readfile
import uei


class Data(dict):
    """The columns of a file by their names. Columns can also be asked for by number, from 0."""

    def __missing__(self, key):
        names = list(self)
        if isinstance(key, int) and -len(names) <= key < len(names):
            return self[names[key]]
        near = [n for n in names if str(key).lower().strip() in n.lower()]
        if len(near) == 1:
            return self[near[0]]
        raise KeyError(f"there is no column {key!r}. The columns are {names}")


def data(name=None):
    """A file that the person gave. A table comes as columns, any other text as text."""
    files = sorted(Path("files").glob("*")) if Path("files").is_dir() else []
    uei._need(files, "the person gave no file")
    found = [f for f in files if name is None or f.name.lower() == str(name).lower()] or [f for f in files if str(name).lower() in f.name.lower()]
    uei._need(len(found) == 1, f"say which file: {', '.join(f.name for f in files)}")
    text = found[0].read_text(encoding="utf-8")
    columns = readfile.table(text)
    if columns is None:
        return text
    return Data({k: np.array([math.nan if v is None else v for v in c]) if any(isinstance(v, float) for v in c) else c for k, c in columns.items()})


def seconds(cells):
    """Dates or times, written as words, as seconds since the first one."""
    ways = ("%H:%M:%S", "%H:%M", "%d/%m/%Y %H:%M:%S", "%d/%m/%Y %H:%M", "%d/%m/%Y", "%Y/%m/%d %H:%M:%S", "%Y/%m/%d", "%d-%m-%Y", "%d-%b-%Y", "%d %b %Y", "%b-%Y", "%b-%y", "%d.%m.%Y", "%m/%d/%Y %H:%M:%S", "%m/%d/%Y %H:%M", "%m/%d/%Y")

    def read(cell, way):
        return datetime.datetime.fromisoformat(cell) if way is None else datetime.datetime.strptime(cell, way)
    cells = [str(c).strip() for c in cells]
    for way in (None, *ways):
        try:
            when = [read(c, way) for c in cells]
        except ValueError:
            continue
        out = np.array([(w.replace(tzinfo=None) - when[0].replace(tzinfo=None)).total_seconds() for w in when])
        if way and "%d" not in way and "%b" not in way:  # Clock times go past midnight.
            out = out + 86400 * np.cumsum(np.r_[0, np.diff(out) < 0])
        return out
    raise ValueError(f"these are not dates or times that can be read: {cells[:3]}")


class Match:
    def __init__(self, values, plus_minus, model, rms, r2):
        self.values, self.plus_minus, self.model, self.rms, self.r2 = values, plus_minus, model, rms, r2

    def __getitem__(self, name):
        return self.values[name]

    def __call__(self, x):
        """What the matched model gives at x."""
        return np.asarray(self.model(np.atleast_1d(np.asarray(x, float)), *self.values.values()), float)


def match(title, x, measured, model, start, x_label="", y_label="", unit="", editable=True, good=0.95):
    """Find the values that make a model agree with measured data as well as possible.
    model(x, *values) gives the model at every x. start: {"Name": (first guess, low, high, "unit")}. The person can overrule each value found."""
    from scipy.optimize import least_squares
    x, y = np.asarray(x, float).ravel(), np.asarray(measured, float).ravel()
    uei._need(x.size == y.size, f"there are {x.size} values of x but {y.size} measured values")
    keep = np.isfinite(x) & np.isfinite(y)
    order = np.argsort(x[keep], kind="stable")
    x, y = x[keep][order], y[keep][order]
    uei._need(isinstance(start, dict) and 1 <= len(start) <= 12, "start must be a dict with 1 to 12 values to find")
    names, guess, low, high, units = list(start), [], [], [], []
    for name, given in start.items():
        given = given if isinstance(given, (tuple, list)) else (given,)
        g = float(given[0])
        lo = given[1] if len(given) > 1 and given[1] is not None else (g / 1000 if g > 0 else g - 1000 * (abs(g) or 1))
        hi = given[2] if len(given) > 2 and given[2] is not None else (g * 1000 if g > 0 else g + 1000 * (abs(g) or 1))
        uei._need(lo < hi and lo <= g <= hi, f"{name}: the first guess must lie between its limits")
        guess.append(g), low.append(float(lo)), high.append(float(hi)), units.append(str(given[3]) if len(given) > 3 else "")
    guess, low, high = map(np.array, (guess, low, high))
    uei._need(y.size > len(names), f"{len(names)} values cannot be found from {y.size} measured points")
    spread = float(np.std(y)) or 1.0
    # A coarse look first, so that a poor first guess does not end in the wrong place.
    wide = (low > 0) & (high / np.where(low > 0, low, 1) > 30)
    place = lambda u: np.where(wide, np.exp(np.log(np.where(wide, low, 1)) + u * np.log(np.where(wide, high / np.where(low > 0, low, 1), 1))), low + u * (high - low))
    size = np.where(np.abs(guess) > 0, np.abs(guess), (high - low) / 100)

    def left_over(p, at, want):
        out = np.asarray(model(at, *p), float).ravel()
        uei._need(out.size == want.size, f"the model gives {out.size} values for {want.size} values of x")
        return np.where(np.isfinite(out), (out - want) / spread, 1e3)

    def fit(at, want, fixed, starts, limit):
        free, best, same, end = [k for k in range(len(names)) if k not in fixed], None, 0, time.time() + limit
        whole = lambda q: np.array([fixed[k] if k in fixed else q[free.index(k)] for k in range(len(names))])
        if not free:
            return whole([]), None
        for n, s in enumerate(starts):
            if best is not None and time.time() > end:
                break
            try:
                r = least_squares(lambda q: left_over(whole(q), at, want), np.clip(s[free], low[free] + 1e-9 * (high - low)[free], high[free] - 1e-9 * (high - low)[free]), bounds=(low[free], high[free]), x_scale=size[free], diff_step=1e-5, max_nfev=200)
            except (ArithmeticError, np.linalg.LinAlgError):
                continue
            if best is None or r.cost < best.cost * (1 - 1e-6):
                same, best = (same + 1 if best is not None and r.cost > best.cost * 0.999 else 1), r
            elif r.cost < best.cost * 1.001 + 1e-15:
                same += 1
            if same >= 4:
                break
        uei._need(best is not None, "the model could not be worked out anywhere between the limits")
        return whole(best.x), best

    rng = np.random.default_rng(1)
    tries = [place(u) for u in rng.random((60 * len(names), len(names)))]
    budget, begun = min(45.0, max(5.0, (uei._end[0] - time.time()) / 4)), time.time()
    scored = []
    for p in tries:
        try:
            scored.append((float(np.sum(left_over(p, x, y) ** 2)), p))
        except (ArithmeticError, np.linalg.LinAlgError):
            pass
        if time.time() - begun > budget / 3:
            break
    starts = [guess, *(p for _, p in sorted(scored, key=lambda s: s[0])[:14])]
    found, fitted = fit(x, y, {}, starts, budget)
    tidy = lambda v: float(f"{v:.5g}")
    values = np.array([tidy(v) for v in found])
    chosen = {}
    if editable:  # The values found are the first values of inputs, so that the person can try others and see the curve move.
        for k, name in enumerate(names):
            v = uei.input(name, float(values[k]), units[k], float(low[k]), float(high[k]), "Matched to the data")
            if v != values[k]:
                chosen[k] = v
    if chosen:
        found, fitted = fit(x, y, chosen, [values, *starts[:4]], budget / 2)
        values = np.array([chosen[k] if k in chosen else tidy(v) for k, v in enumerate(found)])
        for k, shown in enumerate(uei._inputs[-len(names):]):  # What was not held has moved with it.
            if k not in chosen:
                shown["value"] = shown["first"] = float(values[k])
    out = np.asarray(model(x, *values), float).ravel()
    rest = out - y
    rms, r2 = float(np.sqrt(np.mean(rest ** 2))), 1 - float(np.sum(rest ** 2) / (np.sum((y - y.mean()) ** 2) or 1))
    free, plus = [k for k in range(len(names)) if k not in chosen], np.zeros(len(names))
    if fitted is not None:
        J = fitted.jac * size[free]
        s2 = 2 * fitted.cost / max(1, y.size - len(free))
        _, sizes, ways = np.linalg.svd(J, full_matrices=False)
        blind = ways[sizes < 1e-5 * sizes[0]]  # Changes of the values that do not change the model at all.
        tied = [names[k] for n, k in enumerate(free) if blind.size and np.abs(blind[:, n]).max() > 0.05]
        sure = sizes >= 1e-5 * sizes[0]
        plus[free] = 1.96 * np.sqrt((ways[sure] ** 2 / sizes[sure, None] ** 2).sum(0) * s2) * size[free]
        for k in range(len(names)):
            plus[k] = 0 if names[k] in tied else plus[k]
        weak = [names[k] for k in free if plus[k] > 0.5 * abs(values[k])]
        if tied:
            uei.assume(f"These data cannot tell {' and '.join(tied)} apart: many combinations agree equally well, so do not trust them one by one. Hold one at a known value, or measure something else as well.")
        at_end = [names[k] for k in free if min(values[k] - low[k], high[k] - values[k]) < 1e-4 * (high[k] - low[k])]
        if weak:
            uei.assume(f"The measured data say little about {', '.join(weak)}: other values would agree almost as well. More data, or data under other conditions, would settle it.")
        if at_end:
            uei.assume(f"{', '.join(at_end)} ended at the edge of the range that was allowed, so the best value may lie outside it.")
    for k, name in enumerate(names):
        uei.result(f"{name}, matched" if editable else name, float(values[k]), units[k])
        if k not in chosen and plus[k] > 0:
            uei.result(f"{name}, uncertainty (95%)", float(plus[k]), f"± {units[k]}".strip())
    uei.result("Average difference between model and data", rms, unit)
    uei.result("Share of the variation that the model explains", 100 * r2, "%")
    uei.check("The model follows the measured data", r2 >= good, f"It explains {100 * r2:.1f}% of the variation. At least {100 * good:g}% is wanted. The average difference is {rms:.3g} {unit}".strip() + ".")
    if y.size >= 3 * len(names) + 4 and not chosen:  # A model that only bends to the points fails on points it has not seen.
        some = np.random.default_rng(2).permutation(y.size) % 2 == 0
        p, _ = fit(x[some], y[some], {}, [values], budget / 3)
        seen, unseen = (float(np.sqrt(np.mean((np.asarray(model(x, *p), float).ravel() - y)[m] ** 2))) for m in (some, ~some))
        uei.check("It also predicts points that were kept back", unseen <= 2 * seen + 1e-6 * spread, f"Matched to half of the points, the average difference is {seen:.3g} on those and {unseen:.3g} {unit} on the others".strip() + ".")
    if y.size >= 12 and rms > 1e-6 * spread:
        signs = np.sign(rest)
        n1, n2 = int((signs > 0).sum()), int((signs <= 0).sum())
        runs, mean = 1 + int((np.diff(signs > 0) != 0).sum()), 1 + 2 * n1 * n2 / max(1, n1 + n2)
        sd = math.sqrt(max(1e-9, (mean - 1) * (mean - 2) / max(1, n1 + n2 - 1)))
        if (runs - mean) / sd < -3.5 and r2 < 0.9999:
            uei.assume("The differences that are left are not random: the model stays above the data in some places and below it in others. It may leave out something real.")
    show = np.unique(np.linspace(0, x.size - 1, min(400, x.size)).round().astype(int))
    fine = np.unique(np.r_[x[show], np.linspace(x[0], x[-1], 250)])
    dots = np.full(fine.size, np.nan)
    dots[np.searchsorted(fine, x[show])] = y[show]
    uei.plot(title, fine, {"Measured": dots, "Model": np.asarray(model(fine, *values), float).ravel()}, x_label, y_label, points=["Measured"])
    if show.size > 1:
        uei.plot(f"{title}: what is left, model minus measured", x[show], {"Difference": rest[show]}, x_label, y_label, points=["Difference"])
    uei.log(f"match {title}: " + ", ".join(f"{n} = {v:.5g} ± {e:.2g} {u}" for n, v, e, u in zip(names, values, plus, units)) + f"; R2 {r2:.5f}, RMS {rms:.4g}")
    return Match(dict(zip(names, map(float, values))), dict(zip(names, map(float, plus))), model, rms, r2)
