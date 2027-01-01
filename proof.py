"""Finds what cannot be trusted in a solution, in any field, without an AI: checks that prove nothing, numbers in the text that no
calculation gave, and written arithmetic that does not add up. What it finds goes to the AI, or to the one that checks its work."""
import ast
import bisect
import math
import re

# ---------- Checks that prove nothing ----------

CALLS = {"bool", "abs", "float", "int", "round", "min", "max"}


def _uei(n, name):
    return isinstance(n, ast.Call) and isinstance(n.func, ast.Attribute) and isinstance(n.func.value, ast.Name) and n.func.value.id == "uei" and n.func.attr == name


def _once(tree):
    """Names that get a value exactly once, at the top of the script, and what they get."""
    times, value = {}, {}
    for n in ast.walk(tree):
        if isinstance(n, ast.Name) and isinstance(n.ctx, ast.Store):
            times[n.id] = times.get(n.id, 0) + 1
        elif isinstance(n, ast.arg):
            times[n.arg] = times.get(n.arg, 0) + 2
    for n in tree.body:
        if isinstance(n, ast.Assign) and len(n.targets) == 1:
            t = n.targets[0]
            pairs = [(t, n.value)] if isinstance(t, ast.Name) else list(zip(t.elts, n.value.elts)) if isinstance(t, ast.Tuple) and isinstance(n.value, ast.Tuple) and len(t.elts) == len(n.value.elts) else []
            value.update({a.id: b for a, b in pairs if isinstance(a, ast.Name)})
    return {k: v for k, v in value.items() if times.get(k) == 1}


def _only_scaled(v, typed):
    """Is this one typed value, changed by nothing but constants, such as a change of units?"""
    names = [m.id for m in ast.walk(v) if isinstance(m, ast.Name)]
    left = [n for n in names if n not in CALLS]
    return len(left) == 1 and left[0] in typed and not any(isinstance(m, (ast.Attribute, ast.Subscript, ast.Pow, ast.IfExp, ast.Compare)) for m in ast.walk(v)) and all(isinstance(m.func, ast.Name) and m.func.id in CALLS for m in ast.walk(v) if isinstance(m, ast.Call))


def _form(n, value, deep=0):
    """An expression in one standard form, with the names replaced by how they were worked out, so that the same formula always looks the same."""
    if isinstance(n, ast.Name) and n.id in value and deep < 12:
        return _form(value[n.id], value, deep + 1)
    if isinstance(n, ast.Constant):
        return repr(float(n.value)) if isinstance(n.value, (int, float)) else repr(n.value)
    if isinstance(n, ast.BinOp) and isinstance(n.op, (ast.Mult, ast.Div, ast.Add, ast.Sub)):
        times, parts = isinstance(n.op, (ast.Mult, ast.Div)), []

        def gather(m, back):
            while isinstance(m, ast.Name) and m.id in value and isinstance(value[m.id], ast.BinOp):
                m = value[m.id]
            if isinstance(m, ast.BinOp) and isinstance(m.op, (ast.Mult, ast.Div) if times else (ast.Add, ast.Sub)) and len(parts) < 400:
                gather(m.left, back)
                gather(m.right, back != isinstance(m.op, (ast.Div, ast.Sub)))
            else:
                parts.append(("/" if times else "-") * back + _form(m, value, deep + 1))
        gather(n, False)
        return ("*" if times else "+") + "(" + ",".join(sorted(parts)) + ")"
    if isinstance(n, ast.Call):
        return f"{ast.unparse(n.func)}({','.join(_form(a, value, deep + 1) for a in n.args)};{','.join(sorted(f'{k.arg}={_form(k.value, value, deep + 1)}' for k in n.keywords))})"
    return f"{type(n).__name__}[{','.join(_form(c, value, deep + 1) for c in ast.iter_child_nodes(n) if isinstance(c, ast.expr))}]{type(getattr(n, 'op', None)).__name__}" if isinstance(n, (ast.BinOp, ast.UnaryOp)) else ast.dump(n)


def _pairs(test):
    """The two numbers that a check compares, for a check of the kind: these two agree."""
    for n in ast.walk(test):
        if isinstance(n, ast.Compare) and len(n.ops) == 1:
            side = n.left
            if isinstance(n.ops[0], ast.Eq):
                yield n.left, n.comparators[0]
            while isinstance(side, ast.BinOp) and isinstance(side.op, ast.Div) and isinstance(side.left, ast.Call):
                side = side.left  # abs(a - b) / a
            if isinstance(side, ast.Call) and side.args and ast.unparse(side.func).split(".")[-1] in ("abs", "fabs"):
                inner = side.args[0]
                if isinstance(inner, ast.BinOp) and isinstance(inner.op, ast.Div) and isinstance(inner.left, ast.BinOp):
                    inner = inner.left  # abs((a - b) / a)
                if isinstance(inner, ast.BinOp) and isinstance(inner.op, ast.Sub):
                    a, b = inner.left, inner.right
                    if isinstance(b, ast.Constant) and b.value == 1 and isinstance(a, ast.BinOp) and isinstance(a.op, ast.Div):
                        a, b = a.left, a.right
                    yield a, b
        elif isinstance(n, ast.Call) and ast.unparse(n.func).split(".")[-1] in ("isclose", "allclose") and len(n.args) > 1:
            yield n.args[0], n.args[1]


def empty_checks(code):
    """The names of the checks in a script that could never fail, or that say nothing about the result."""
    try:
        tree = ast.parse(code)
    except (SyntaxError, ValueError):
        return []
    value = _once(tree)
    typed = {k for k, v in value.items() if _uei(v, "input")}
    for _ in range(4):
        typed |= {k for k, v in value.items() if k not in typed and _only_scaled(v, typed)}
    value = {k: v for k, v in value.items() if k not in typed}
    found = []
    for n in ast.walk(tree):
        if not (_uei(n, "check") and len(n.args) > 1):
            continue
        name = n.args[0].value if isinstance(n.args[0], ast.Constant) else ast.unparse(n.args[0]).strip("f'\"")
        used = {m.id for m in ast.walk(n.args[1]) if isinstance(m, ast.Name)} - CALLS
        if used <= typed and not any(isinstance(m, (ast.Attribute, ast.Subscript)) for m in ast.walk(n.args[1])):
            found.append(str(name))
            continue
        try:
            if any(_form(a, value) == _form(b, value) for a, b in _pairs(n.args[1])):
                found.append(str(name))
        except RecursionError:
            pass
    return found


# ---------- Values that cannot be right, and parts that nobody checked ----------

CLOSE = re.compile(r"balance|agree|differ|equal|same|error|residual|closure|closes|converge|settled|match|second method|by hand|leak|tolerance|accura|mesh|steady|uplift|impurit|loss of|emission|probabil|failure rate|risk", re.I)
AMOUNT = re.compile(r"(?<![\w.])(-?\d[\d,]*(?:\.\d+)?(?:e-?\d+)?)\s*(%|°C|[A-Za-zµΩ·/²³^\d]*[A-Za-zµΩ²³])?")
MOVES = re.compile(r"deflection|drift|sway|sag\b|displacement|settlement|movement|bend(?:s|ing) down", re.I)


def unlikely(show):
    """Checked values that are nothing, or less than a thousandth of their limit, in any field. Most of them come from mixed-up units. Returns them in words."""
    out = []
    for i in show:
        if i["kind"] == "check" and i["passed"] and not CLOSE.search(i["name"] + " " + i["detail"]):
            found = [(float(v.replace(",", "")), (u or "").rstrip(".")) for v, u in AMOUNT.findall(i["detail"])]
            for n, (v, u) in enumerate(found):
                others = [w for k, (w, x) in enumerate(found) if k != n and u and x == u]
                if u and others and abs(v) < .001 * max(map(abs, others)):
                    out.append(f"{i['name']}: {i['detail'][:160]}")
                    break
        elif i["kind"] == "result" and isinstance(i["value"], (int, float)) and MOVES.search(i["name"]) and abs(i["value"]) * {"mm": 1, "cm": 10, "m": 1000}.get(i["unit"], 0) < .005 and i["unit"] in ("mm", "cm", "m"):
            out.append(f"{i['name']} = {i['value']:.3g} {i['unit']}")
    return out[:6]


NOT_PARTS = {"it", "them", "this", "that", "everything", "all", "building", "system", "plant", "structure", "solution", "design", "way", "method", "one", "best", "size", "cost", "drawing", "calculation", "simulation", "report", "result", "detail"}


def parts(text):
    """The separate things that the person asked to design, such as slabs, beams and stairs, when they named them in a list."""
    out = []
    for m in re.finditer(r"\b(?:design|size|dimension|select|specify)\b(?!\s+(?:load|life|temperature|pressure|code|speed|flow|of)\b)\s+([^.;:?!\n()]{4,300})", text, re.I):
        said = re.split(r"\b(?:so that|such that|which|that|to|using|with|for|under|according|in order|if|when|from|by|at|on|and (?:show|give|check|prove|calculate|find|explain|draw|simulate|tell|make|state))\b", m[1], maxsplit=1)[0]
        pieces = [p.strip() for p in re.split(r",|\band\b|&|\bplus\b", said) if p.strip()]
        if len(pieces) < 2:
            continue
        for p in pieces:
            words = re.findall(r"[A-Za-z][A-Za-z\-]+", p)
            if words and len(words) <= 5 and words[-1].lower() not in NOT_PARTS and len(words[-1]) > 3:
                out.append(" ".join(w for w in words if w.lower() not in ("the", "a", "an", "its", "their", "all", "every", "each", "main", "whole")))
    return list(dict.fromkeys(out))[:12]


ALSO = {"footing": ("foundation", "raft", "pile", "pad"), "foundation": ("raft", "footing", "pile", "pad"), "staircase": ("stair",), "girder": ("beam",), "controller": ("control", "loop", "margin"), "exchanger": ("heat", "cooler", "heater"), "earthing": ("earth", "ground"), "cable": ("conductor", "voltage drop"), "protection": ("fuse", "breaker", "trip", "relay")}


def unchecked(ask, show):
    """Parts that the person asked for by name, of which no check says anything."""
    said = " ".join(i["name"] + " " + i["detail"] for i in show if i["kind"] == "check").lower()

    def stem(w):
        w = w.lower()
        w = w[:-3] + "y" if w.endswith("ies") else w[:-1] if w.endswith("s") and not w.endswith("ss") else w
        return w
    out = []
    for p in parts(ask):
        last = stem(p.split()[-1])
        if not any(w[:max(4, len(w) - 2)] in said for w in (last, *ALSO.get(last, ()))):
            out.append(p)
    return out


# ---------- Numbers in the text ----------

UNIT = (r"(?:%|°\s?C|°\s?F|°|K\b|[kMGmµμn]?Pa\b|bar\b|psi\b|atm\b|[kMG]?N(?:/m[²³2]?|/mm[²2]|·?m)?\b|[kMGm]?W(?:/m[²2]?K?)?\b|[kM]?VA[r]?\b|[kMGm]?Wh\b|[kMm]?V\b|[kmµμ]?A\b|[kM]?Ω|ohms?\b|[kMG]?Hz\b|[mµμnp]?F\b|[mµμ]?H\b|[kMG]?J(?:/k[gm]\w*)?\b|"
        r"[kcmµμ]?m(?:[²³23]|/s[²2]?|/h)?\b|m³/[shd]\b|mm\b|L(?:/s|/min|/h)?\b|litres?\b|[km]?g(?:/s|/h|/m[³3])?\b|tonnes?\b|t(?:/h|/d|/day|/y)?\b|kmol(?:/h)?\b|mol%?|rpm\b|rad(?:/s)?\b|dB\b|[mµ]?s\b|min(?:utes)?\b|hours?\b|days?\b|years?\b|"
        r"trays?\b|stages?\b|plates?\b|tubes?\b|bolts?\b|turns?\b|teeth\b|poles?\b|blades?\b|piles?\b|panels?\b|modules?\b|layers?\b|bars of\b|stirrups?\b|wells?\b|pumps?\b|stb\b|STB\b|scf\b|bbl\b|bopd\b|cP\b|mD\b|ft\b|in\b|USD\b)")
NUMBER = r"(?<![\w.,/^_\-{])[-−]?(\d{1,3}(?:[ ,]\d{3})+(?:\.\d+)?|\d+(?:\.\d+)?)(?:\s*(?:\\times|×|x)\s*10\^?\{?([-−]?\d+)\}?)?"
COMMON = (0, 1, 2, 3, 4, 5, 10, 100, 1000, 25, 20, 15, 273.15, 298.15, 9.81, 9.80665, 8.314, 1.013, 1.01325, 101.325, 3600, 60, 24, 1.4, 50, 95, 99, 90, 180, 360)
SCALES = (1, 10, .1, 100, .01, 1e3, 1e-3, 1e5, 1e-5, 1e6, 1e-6, 1e9, 1e-9, 60, 1 / 60, 3600, 1 / 3600, 3.6, 1 / 3.6, 24, 1 / 24)


def _plain(text):
    """The text without its live values, pictures and formatting, so that only typed numbers are left."""
    text = re.sub(r"\[\[[^\[\]]*\]\]", " ", text)
    text = re.sub(r"\\ce\{(?:[^{}]|\{[^{}]*\})*\}", " ", text)
    text = re.sub(r"\\(?:text|mathrm|operatorname|rm|unit)\s*\{([^{}]*)\}", r" \1 ", text)
    text = re.sub(r"\\[,;:! ]|\\quad|~|\$|\*\*", " ", text).replace("^\\circ", "°").replace("^{\\circ}", "°").replace("\\circ", "°").replace("\\%", "%").replace("\\Omega", "Ω").replace("\\mu", "µ").replace("^2", "²").replace("^3", "³").replace("{,}", ",")
    return text


def known_numbers(*things):
    """Every number that was given or worked out: in the question, the values, the results, the tables and the curves."""
    out = []

    def add(v, deep=0):
        if isinstance(v, bool) or v is None or deep > 9:
            return
        if isinstance(v, (int, float)):
            if math.isfinite(v):
                out.append(abs(float(v)))
        elif isinstance(v, str):
            for m in re.finditer(r"\d[\d,]*(?:\.\d+)?(?:e[-+]?\d+)?", v):
                try:
                    out.append(float(m[0].replace(",", "")))
                except ValueError:
                    pass
        elif isinstance(v, dict):
            for k, x in v.items():
                if k not in ("data", "about", "views"):
                    add(k, deep + 1)
                    add(x, deep + 1)
        elif isinstance(v, (list, tuple)):
            if len(v) > 400 and isinstance(v[0], (int, float, type(None))):
                v = [x for x in v if x is not None]
                v = [min(v), max(v), v[0], v[-1]] if v else []
            for x in v:
                add(x, deep + 1)
    for t in things:
        add(t)
    return sorted(set(out))


def loose_numbers(text, known, most=30):
    """The typed numbers with a unit that agree with nothing that was given or worked out, each with the words around it."""
    text = _plain(text)
    have = sorted({*map(float, known)})
    found, seen = [], set()
    for m in re.finditer(NUMBER + r"\s*" + UNIT, text):
        said, unit = m[1].replace(",", "").replace(" ", ""), text[m.end(2) if m[2] else m.end(1):m.end()].strip(" }")
        value = float(said)
        off = .5 * 10 ** -(len(said.split(".")[1]) if "." in said else 0)
        if "." not in said and said.endswith("0"):  # 1500 may be 1523 rounded.
            off = max(off, .5 * 10 ** min(len(said) - len(said.rstrip("0")), len(said) - 2)) if len(said) > 2 else off
        if m[2]:
            power = 10.0 ** int(m[2].replace("−", "-"))
            value, off = value * power, off * power
        off = max(off * 1.01, .002 * value)
        near = lambda v: (lambda i: i < len(have) and have[i] <= v + (off if v == value else off * v / value if value else off))(bisect.bisect_left(have, v - (off if v == value else off * v / value if value else off)))
        if value == 0 or any(abs(value - c) < 1e-9 for c in COMMON) or any(near(value * k) for k in SCALES) or (unit.startswith("°") and near(value + 273.15)) or (unit == "K" and value > 273.15 and near(value - 273.15)) or (unit.startswith("%") and near(100 - value)):
            continue
        if (said, unit) in seen:
            continue
        seen.add((said, unit))
        around = " ".join(text[max(0, m.start() - 70):m.end() + 30].split())
        found.append(f"{said}{' × 10^' + m[2] if m[2] else ''} {unit}: \"{around}\"")
    return found[:most]


# ---------- Written arithmetic ----------

FACTORS = [10.0 ** k for k in range(-12, 13)] + [a * b for a in (60, 3600, 3.6, 24, 86400, 8760, 2 * math.pi / 60, 1.01325, 9.81, 6.89476, 1.8, .3048, 25.4, 5.614583, math.pi / 180) for k in (-6, -3, 0, 3, 6) for b in (10.0 ** k,)]


def _value(tex):
    """The value of a piece of LaTeX that holds only numbers. None if it holds anything else."""
    t = _plain(tex)
    t = t.replace("²", "^2").replace("³", "^3").replace("−", "-").replace("\\left", "").replace("\\right", "").replace("\\big", "").replace("\\Big", "").replace("\\displaystyle", "").replace("\\dfrac", "\\frac").replace("\\tfrac", "\\frac")
    t = re.sub(r"(?<=\d),(?=\d{3}(?!\d))", "", t)
    t = re.sub(r"(?<=\d)\s*\^?\{?°\}?\s*(?:C|F)?", "", t)
    t = re.sub(r"\\(?:times|cdot|ast)", "*", t).replace("×", "*").replace("·", "*").replace("\\div", "/").replace("\\pi", "(3.141592653589793)").replace("π", "(3.141592653589793)")

    def group(s, i):  # The part in braces that starts at i, and where it ends.
        depth = 0
        for j in range(i, len(s)):
            depth += (s[j] == "{") - (s[j] == "}")
            if depth == 0:
                return s[i + 1:j], j + 1
        raise ValueError
    try:
        for _ in range(60):
            m = re.search(r"\\frac\s*(?=\{)|\\sqrt\s*(?=\{)|\^\s*(?=\{)", t)
            if not m:
                break
            a, end = group(t, m.end())
            if m[0].startswith("\\frac"):
                start = end + len(t[end:]) - len(t[end:].lstrip())
                b, end = group(t, start)
                new = f"(({a})/({b}))"
            else:
                new = f"sqrt({a})" if m[0].startswith("\\sqrt") else f"**({a})"
            t = t[:m.start()] + new + t[end:]
    except (ValueError, IndexError):
        return None
    t = re.sub(r"\^\s*(-?\d+(?:\.\d+)?)", r"**(\1)", t).replace("[", "(").replace("]", ")").replace("{", "(").replace("}", ")")
    t = re.sub(r"\\(ln|log|exp|sin|cos|tan)\b", r"\1", t)
    t = re.sub(r"(?<=[\d.)])\s+" + UNIT + r"(?:\s*[/·*]?\s*(?:kg|K|m|s|h|N|mol|kmol|mm|°C)\b(?:\*\*\(-?\d\))?)*(?:\*\*\(-?\d\))?", " ", t + " ").strip().rstrip(".,;")
    if re.sub(r"\b(?:sqrt|ln|log|exp|sin|cos|tan)\b", "", t).strip() == "" or re.search(r"[A-Za-z_\\=<>≈]", re.sub(r"\b(?:sqrt|ln|log|exp|sin|cos|tan)\b", "", t)) or not re.search(r"\d", t):
        return None
    t = re.sub(r"(?<=[\d)])\s*(?=\()", "*", t)
    t = re.sub(r"\)\s*(?=[\d])", ")*", t)
    if re.search(r"\d\s+\d", t) or len(t) > 600:
        return None
    try:
        tree = ast.parse(t.strip(), mode="eval")
        if any(isinstance(n, ast.Pow) for n in ast.walk(tree)) and any(isinstance(n, ast.BinOp) and isinstance(n.op, ast.Pow) and len(ast.unparse(n.right)) > 24 for n in ast.walk(tree)):
            return None
        v = eval(compile(tree, "text", "eval"), {"__builtins__": {}}, {"sqrt": math.sqrt, "ln": math.log, "log": math.log10, "exp": math.exp, "sin": math.sin, "cos": math.cos, "tan": math.tan})
        return float(v) if isinstance(v, (int, float)) and math.isfinite(v) else None
    except Exception:
        return None


def slips(text, most=12):
    """Sums written out in the text whose two sides are not equal. A difference that is only a change of units does not count."""
    found = []
    for m in re.finditer(r"\$\$(.+?)\$\$|\$([^$\n]+?)\$|\\\[(.+?)\\\]", text, re.S):
        whole = m[1] or m[2] or m[3]
        if "[[" in whole or re.search(r"\\(?:sin|cos|tan)", whole):  # An angle may be in degrees.
            continue
        for line in re.split(r"\\\\|\\qquad|\\quad|\\implies|\\Rightarrow|\\rightarrow|\\text\{ ?and ?\}|(?<!\d),(?!\d)|, ", re.sub(r"\\begin\{\w+\*?\}|\\end\{\w+\*?\}|&", " ", whole)):
            sides = re.split(r"(?<![<>!])=|\\approx|≈|\\simeq|\\cong", line)
            values = [(s, _value(s)) for s in sides]
            for (a, x), (b, y) in zip(values, values[1:]):
                if x is None or y is None or not re.search(r"[*/+^]|\\frac|\\times|\\cdot|\\sqrt|×|·|\d\s*-\s*\d", a + b):
                    continue
                digits = max(len(re.sub(r"\D", "", re.split(r"\\times|×", b)[0]).strip("0")), 1)
                room = max(.012, .6 * 10 ** (1 - digits))
                if x == y or (y and any(abs(x / y / f - 1) < room for f in FACTORS)) or abs(x - y) < 1e-9 or (y == 0 and abs(x) < 1e-3):
                    continue
                found.append(f"{' '.join(a.split())[:160]} = {' '.join(b.split())[:80]} (it is {x:.5g})")
    return found[:most]
