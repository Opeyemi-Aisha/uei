"""Changing a design by hand: from the drawing, from the list of values, or with a simple sentence in the chat. No AI is involved here."""
import ast
import re

LENGTH = {"mm": 1.0, "cm": 10.0, "m": 1000.0, "km": 1e6, "in": 25.4, "inch": 25.4, "inches": 25.4, "ft": 304.8, "um": .001, "µm": .001, "millimetres": 1.0, "millimeters": 1.0, "metres": 1000.0, "meters": 1000.0, "metre": 1000.0, "meter": 1000.0}
FAMILIES = [LENGTH, {"n": 1.0, "kn": 1e3, "mn": 1e6}, {"pa": 1.0, "kpa": 1e3, "mpa": 1e6, "gpa": 1e9, "bar": 1e5}, {"w": 1.0, "kw": 1e3, "mw": 1e6}, {"g": .001, "kg": 1.0, "t": 1000.0, "tonnes": 1000.0}, {"n/m": 1.0, "kn/m": 1e3}, {"v": 1.0, "mv": 1e-3, "kv": 1e3}, {"a": 1.0, "ma": 1e-3}, {"ohm": 1.0, "ω": 1.0, "kohm": 1e3, "kω": 1e3}, {"s": 1.0, "ms": 1e-3, "min": 60.0}, {"kg/s": 3600.0, "kg/h": 1.0, "t/h": 1000.0}, {"l/s": 1.0, "m³/s": 1000.0, "m³/h": 1 / 3.6, "m3/s": 1000.0, "m3/h": 1 / 3.6}]
SAME = {"°c": "c", "degc": "c", "celsius": "c", "degrees": "°", "deg": "°", "percent": "%", "newtons": "n", "watts": "w", "volts": "v"}


def _unit(unit):
    unit = str(unit or "").strip().lower()
    return SAME.get(unit, unit)


def convert(value, given, wanted):
    """The value in another unit, or None when the units do not belong together."""
    a, b = _unit(given), _unit(wanted)
    if a == b or not a:
        return value
    return next((value * f[a] / f[b] for f in FAMILIES if a in f and b in f), None)


# ---------- Sizes on the drawing ----------

SIZE = re.compile(r"(?:Ø|ø|⌀)?\s*(\d[\d,]*(?:\.\d+)?)\s*(mm|cm|km|m|in|ft)?(?![\w.])")


def read_size(text):
    """The size a dimension shows: (value in mm, half of its last digit in mm, the number, its unit)."""
    text = str(text)
    found = SIZE.search(text, max(text.find("Ø"), 0))
    if not found:
        return None
    number, unit = found[1].replace(",", ""), found[2] or "mm"
    digits = len(number.partition(".")[2])
    return float(number) * LENGTH[unit], .5001 * 10 ** -digits * LENGTH[unit], float(number), unit


def belongs(code):
    """Which values each named thing in a script uses: {name in the script: [keys of its values]}. A name can hold * for a part that is worked out.
    It follows the values through the script, but not through other things: what a compressor receives belongs to the unit before it."""
    try:
        tree = ast.parse(code)
    except (SyntaxError, ValueError):
        return {}
    functions = {n.name: n for n in ast.walk(tree) if isinstance(n, ast.FunctionDef)}
    scope, values, objects, out = {}, {}, set(), {}

    def visit(node, inside):
        for child in ast.iter_child_nodes(node):
            scope[child] = inside
            visit(child, child.name if isinstance(child, ast.FunctionDef) else inside)
    visit(tree, "")
    nodes = list(scope)
    root = lambda n: root(n.value) if isinstance(n, (ast.Attribute, ast.Subscript, ast.Starred)) else root(n.func) if isinstance(n, ast.Call) else n.id if isinstance(n, ast.Name) else None
    local = lambda name, inside: (inside, name) if (inside, name) in values or (inside, name) in objects else ("", name)
    ends = lambda t: [e for x in t.elts for e in ends(x)] if isinstance(t, (ast.Tuple, ast.List)) else [root(t)]

    def is_input(call):
        return isinstance(call.func, ast.Attribute) and call.func.attr == "input" and root(call.func) in ("uei", "nucle")

    def closed(call, inside):  # A call that makes or draws a thing. Its result is a thing, not a value.
        name = root(call.func)
        return isinstance(call.func, ast.Attribute) and not is_input(call) and (name in ("uei", "nucle") or local(name, inside) in objects)

    def used(node, inside):
        if isinstance(node, ast.Call):
            if is_input(node):
                words = [a.value for a in node.args[:1] if isinstance(a, ast.Constant)] + [k.value.value for k in node.keywords if k.arg == "key" and isinstance(k.value, ast.Constant)]
                return {re.sub(r"\W+", "_", str(words[-1]).lower()).strip("_")} if words else set()
            if closed(node, inside):
                return set()
        if isinstance(node, ast.Name):
            return values.get(local(node.id, inside), set())
        if isinstance(node, (ast.Attribute, ast.Subscript)) and local(root(node), inside) in objects:
            return set()
        return set().union(*(used(n, inside) for n in ast.iter_child_nodes(node))) if any(True for _ in ast.iter_child_nodes(node)) else set()

    def learn(name, inside, more, thing=False):
        if name is None:
            return False
        if thing:
            fresh = (inside, name) not in objects
            objects.add((inside, name))
            return fresh
        old = values.setdefault((inside, name), set())
        fresh = not more <= old
        old |= more
        return fresh
    for _ in range(12):
        moved = False
        for n in nodes:
            inside = scope[n]
            if isinstance(n, (ast.Assign, ast.AnnAssign, ast.AugAssign)) and n.value is not None:
                thing = isinstance(n.value, ast.Call) and closed(n.value, inside) or isinstance(n.value, (ast.Attribute, ast.Name)) and local(root(n.value), inside) in objects
                for t in n.targets if isinstance(n, ast.Assign) else [n.target]:
                    if isinstance(t, (ast.Tuple, ast.List)) and isinstance(n.value, (ast.Tuple, ast.List)) and len(t.elts) == len(n.value.elts):
                        for a, b in zip(t.elts, n.value.elts):
                            for name in ends(a):
                                moved |= learn(name, inside, used(b, inside), isinstance(b, ast.Call) and closed(b, inside))
                        continue
                    for name in ends(t):
                        moved |= learn(name, inside, used(n.value, inside), thing)
            elif isinstance(n, (ast.For, ast.comprehension)):
                for name in ends(n.target):
                    moved |= learn(name, inside, used(n.iter, inside))
            elif isinstance(n, ast.NamedExpr):
                moved |= learn(n.target.id, inside, used(n.value, inside))
            elif isinstance(n, ast.Call):
                build = next((functions[a.id] for a in n.args if isinstance(a, ast.Name) and a.id in functions), None) if closed(n, inside) else None
                f = build or (functions.get(n.func.id) if isinstance(n.func, ast.Name) else None)
                if f:
                    names = [a.arg for a in (*f.args.posonlyargs, *f.args.args)]
                    if build and names:
                        moved |= learn(names[0], f.name, set(), True)
                    for name, a in () if build else zip(names, n.args):
                        moved |= learn(name, f.name, used(a, inside), isinstance(a, ast.Name) and local(a.id, inside) in objects)
                    for k in n.keywords:
                        if k.arg in {*names, *(a.arg for a in f.args.kwonlyargs)}:
                            moved |= learn(k.arg, f.name, used(k.value, inside))
        if not moved:
            break
    for n in nodes:
        if not (isinstance(n, ast.Call) and closed(n, scope[n])) or n.func.attr in ("result", "step", "check", "assume", "table", "plot", "log", "match", "heatmap"):
            continue
        mine = set().union(*(used(a, scope[n]) for a in (*n.args, *(k.value for k in n.keywords))))
        words = ["@scale"] if n.func.attr == "scale" else []
        for a in (*n.args, *(k.value for k in n.keywords if k.arg in ("part", "tag", "name", "label", "id"))):
            if isinstance(a, ast.Constant) and isinstance(a.value, str):
                words.append(a.value)
            elif isinstance(a, ast.JoinedStr):
                words.append("".join(str(v.value) if isinstance(v, ast.Constant) else "*" for v in a.values))
        for w in words:
            if mine and len(w.strip("* ")) > 1:
                out.setdefault(w.lower(), set()).update(mine)
    for n in nodes:  # Things given as {"id": ..., ...}, such as the units of a diagram.
        if isinstance(n, ast.Dict):
            pairs = {k.value: v for k, v in zip(n.keys, n.values) if isinstance(k, ast.Constant)}
            name = pairs.get("id")
            if isinstance(name, ast.Constant) and (mine := set().union(*(used(v, scope[n]) for v in pairs.values()))):
                out.setdefault(str(name.value).lower(), set()).update(mine)
    return out


def describe(show, inputs, code):
    """Give everything with a name on the drawings its own details: what is known about it, and only the values that belong to it."""
    owns, order = belongs(code), [i["key"] for i in inputs]
    tables = [t for t in show if t["kind"] == "table" and t["columns"]]
    say = lambda v: short(v) if isinstance(v, (int, float)) and not isinstance(v, bool) else str(v)

    def values(names):
        found = set()
        for name in names:
            name = str(name).lower()
            found |= owns.get(name, set()) if name else set()
            for w, keys in owns.items():
                if "*" in w and name and re.fullmatch(".+".join(map(re.escape, w.split("*"))), name):
                    found |= keys
        return found
    for sheet in (s for s in show if s["kind"] == "sheet"):
        about, parts = sheet.setdefault("about", {}), list(dict.fromkeys(i["part"] for i in sheet["items"] if i.get("part") and not i.get("x0")))
        for part in {**dict.fromkeys(parts), **dict.fromkeys(about)}:
            one = about.setdefault(part, {})
            keys = {*(one.pop("inputs", None) or []), *values(one.pop("ask", None) or [part, one.get("name", "")]), *(i["i"] for i in sheet["items"] if i.get("part") == part and i.get("i"))}
            if not keys:  # A value named after the part, such as "Tube length" for the tubes.
                stems = {w.rstrip("s") for w in re.findall(r"[a-z]{4,}", part.lower())}
                keys = {i["key"] for i in inputs if stems & {w.rstrip("s") for w in re.findall(r"[a-z]{4,}", i["name"].lower())}} if stems else set()
            if keys & set(order):
                one["inputs"] = [k for k in order if k in keys][:8]
            if not one.get("facts"):  # A table that has a line for this part knows more about it.
                for t in tables:
                    row = next((r for r in t["rows"] if r and str(r[0]).strip().lower() == part.lower()), None)
                    if row and not part.isdigit():
                        one["facts"] = [[c, say(v)] for c, v in zip(t["columns"][1:], row[1:]) if str(v).strip()][:8]
                        break
            if not one.get("facts"):
                one.pop("facts", None)
            if not one:
                del about[part]
        for name in [n for n in about if n not in parts]:
            del about[name]
        if not about:
            del sheet["about"]


def link(show, inputs, everything=False):
    """Join each size on the drawings to the value behind it, so that the person can change it there.
    A size that the script did not join itself is joined when exactly one value of the design has that size."""
    results = {str(i["name"]).lower(): i for i in show if i["kind"] == "result"}
    lengths = []
    for i in inputs:
        value, unit = i["value"], i["unit"]
        if isinstance(value, str):  # A menu set to Automatic: use what the design chose.
            chosen = results.get(i["name"].lower()) if i["choices"] else None
            value, unit = (chosen["value"], chosen.get("unit") or unit) if chosen else (None, unit)
        if isinstance(value, (int, float)) and not isinstance(value, bool) and _unit(unit) in LENGTH and value > 0:
            lengths.append((i["key"], value * LENGTH[_unit(unit)]))
    keys = {i["key"] for i in inputs}
    for sheet in (s for s in show if s["kind"] == "sheet"):
        for item in sheet["items"]:
            if item.get("i") and item["i"] not in keys:
                del item["i"]
            if everything and item["t"] == "text" and not item.get("i") and not item.get("x0"):  # A label that shows a value, such as "200 bar", belongs to it too.
                shown = [i["key"] for i in inputs if isinstance(i["value"], (int, float)) and i["unit"] and re.search(rf"(?<![\d.]){re.escape(short(i['value']))}\s*{re.escape(i['unit'])}(?![\w/])", item["s"])]
                if len(shown) == 1:
                    item["i"] = shown[0]
            size = read_size(item["s"]) if item["t"] == "text" and ("u" in item or item.get("part") == "hole size") else None
            if not size:
                continue
            item["n"], item["un"] = size[2], size[3]
            if not item.get("i"):
                fits = list(dict.fromkeys(k for k, v in lengths if abs(v - size[0]) <= size[1]))
                if len(fits) == 1:
                    item["i"], item["g"] = fits[0], 1
                elif 1 < len(fits) <= 4:
                    item["o"] = fits
    return show


# ---------- Scripts that forgot to give the person anything to change ----------

UNITS = {"mm": "mm", "cm": "cm", "m": "m", "bar": "bar", "mpa": "MPa", "gpa": "GPa", "kpa": "kPa", "pa": "Pa", "kn": "kN", "n": "N", "kw": "kW", "mw": "MW", "w": "W", "kg": "kg", "c": "°C", "degc": "°C", "k": "K", "deg": "°", "v": "V", "a": "A", "hz": "Hz", "s": "s", "min": "min", "h": "h", "l": "L", "rpm": "rpm"}


def open_values(code):
    """Turn the plain numbers at the top of a script into values that the person can change. A script that has such values already is left alone."""
    if re.search(r"\buei\.input\(", code):
        return code
    try:
        tree = ast.parse(code)
    except SyntaxError:
        return code
    lines, found = code.split("\n"), []
    counted = [t.id for n in ast.walk(tree) if isinstance(n, (ast.Assign, ast.AugAssign, ast.For)) for t in (n.targets if isinstance(n, ast.Assign) else [n.target]) for t in ast.walk(t) if isinstance(t, ast.Name)]
    for n in tree.body:
        if not (isinstance(n, ast.Assign) and len(n.targets) == 1 and isinstance(n.targets[0], ast.Name) and isinstance(n.value, ast.Constant) and type(n.value.value) in (int, float) and n.lineno == n.end_lineno):
            continue
        name, value = n.targets[0].id, n.value.value
        if counted.count(name) > 1 or value == 0 or re.fullmatch(r"(n|N|num|i|j|k)(_.*|[a-z]?)|tol\w*|eps\w*|pi|g|R", name):
            continue
        note = lines[n.lineno - 1][len(lines[n.lineno - 1].encode()[:n.end_col_offset].decode()):].partition("#")[2].strip()
        words, unit, m = name.split("_"), "", None
        if len(words) > 1 and words[-1].lower() in UNITS:
            unit = UNITS[words.pop().lower()]
        elif m := re.search(r"(?:^|[\s\[(,])(mm|cm|m|bar|MPa|GPa|kPa|Pa|kN|N|kW/m2|kW|MW|W/m2|W|kg|°C|C|K|deg|V|A|Hz|s|rpm|m/s|kg/s)(?=$|[\s\]),.;])", note):
            unit = {"C": "°C", "deg": "°", "kW/m2": "kW/m²", "W/m2": "W/m²"}.get(m[1], m[1])
        label = re.split(r"[\[(,;.]", note)[0].strip() if len(note) > 3 else ""
        if unit:
            written = rf"(?:{re.escape(unit)}|{re.escape(m[1]) if m else re.escape(unit)})"
            label = re.sub(rf"^{written}\s+|(?:\s+in)?\s+{written}$", "", label)
        label = (label if 2 < len(label) <= 40 else " ".join(words)) or name
        found.append((n, label[0].upper() + label[1:], unit, value))
    used = set()
    for n, label, unit, value in reversed(found[:20]):
        key = re.sub(r"\W+", "_", label.lower()).strip("_")
        if not key or key in used:
            continue
        used.add(key)
        row = lines[n.lineno - 1].encode()
        lines[n.lineno - 1] = (row[:n.value.col_offset] + f"uei.input({label!r}, {value!r}, {unit!r})".encode() + row[n.value.end_col_offset:]).decode()
    return "\n".join(lines)


# ---------- What a change did ----------

def short(value):
    return f"{value:.4g}" if isinstance(value, float) and abs(value) < 1e4 else f"{value:,.0f}" if isinstance(value, float) else str(value)


def keep(done):
    """The few things about a design that are needed later to say what a change did."""
    return {"inputs": [[i["key"], i["name"], i["value"], i["unit"]] for i in done["inputs"]], "results": [[i["name"], i["value"], i.get("unit") or ""] for i in done["show"] if i["kind"] == "result"], "failed": [i["name"] for i in done["show"] if i["kind"] == "check" and not i["passed"]]}


def effect(before, after):
    """What is different between two designs."""
    if not before:
        return None
    old, was = {k: v for k, _, v, _ in before["inputs"]}, {n: v for n, v, _ in before["results"]}
    return {"changed": [{"name": n, "from": old[k], "to": v, "unit": u} for k, n, v, u in after["inputs"] if k in old and str(old[k]) != str(v)],
            "results": [{"name": n, "from": was[n], "to": v, "unit": u} for n, v, u in after["results"] if n in was and short(was[n]) != short(v)],
            "failed": after["failed"], "fixed": [n for n in before["failed"] if n not in after["failed"]]}


def tell(e):
    """The same in words."""
    line = lambda c: f'{c["name"]}: {short(c["from"])} → **{short(c["to"])}** {c["unit"]}'.strip()
    out = ["Done. " + "; ".join(line(c) for c in e["changed"]) + "."]
    out.append("The drawing, the simulation and the calculations were all worked out again." + (" What moved:\n" + "\n".join(f"- {line(c)}" for c in e["results"]) if e["results"] else " The main results stayed the same."))
    if e["failed"]:
        out.append(f'**Now failing:** {", ".join(e["failed"])}. Ask me to correct it, or go back a version.')
    elif e["fixed"]:
        out.append(f'Now passing: {", ".join(e["fixed"])}.')
    return "\n\n".join(out)


# ---------- Simple sentences ----------

VERBS = {"change": 0, "set": 0, "make": 0, "use": 0, "put": 0, "adjust": 0, "update": 0, "have": 0, "increase": 1, "raise": 1, "extend": 1, "lengthen": 1, "widen": 1, "decrease": -1, "reduce": -1, "lower": -1, "shorten": -1, "cut": -1}
WORDS = {"long": "length", "longer": "length", "wide": "width", "thick": "thickness", "tall": "height", "high": "height", "deep": "depth"}
SKIP = {"the", "a", "an", "of", "my", "its", "it", "value", "size", "to", "be", "is", "for", "please", "now"}
SENTENCE = re.compile(r"(?:(?P<verb>[a-z]+)\s+)?(?P<name>[^\d=]+?)\s*(?:\bfrom\s+[\d.,]+\s*[^\s\d]*\s+)?(?P<how>\bto\b|\bby\b|=|\bis\b|\bbe\b|\bat\b|:)?\s*(?P<number>-?\d[\d,]*(?:\.\d+)?)\s*(?P<unit>[a-zµω°%/³0-9]*)(?:\s+(?P<tail>long|wide|thick|tall|high|deep|instead))?")


def _one(sentence, inputs):
    found = SENTENCE.fullmatch(sentence)
    if not found:
        return None
    verb, name = found["verb"], found["name"]
    if verb not in VERBS:
        verb, name = None, f'{verb or ""} {name}'
    if not verb and not found["how"] and not found["unit"]:
        return None
    words = {WORDS.get(w, w) for w in [*re.findall(r"[a-zµ0-9]+", name), *([found["tail"]] if found["tail"] and found["tail"] != "instead" else [])]} - SKIP
    if not words:
        return None
    number, fits = float(found["number"].replace(",", "")), []
    for i in inputs:
        label = set(re.findall(r"[a-zµ0-9]+", i["name"].lower())) | set(i["key"].split("_"))
        if not all(any(w == n or w.rstrip("s") == n.rstrip("s") for n in label) for w in words):
            continue
        numeric = isinstance(i["value"], (int, float)) or any(isinstance(c, (int, float)) for c in i["choices"] or [])
        share = found["how"] == "by" and found["unit"] in ("%", "percent") and _unit(i["unit"]) != "%"
        value = number if share else convert(number, found["unit"], i["unit"])
        if numeric and value is not None:
            fits.append((i, value, share, len(words) / len(label)))
    if len(fits) != 1:
        return None
    i, value, share, _ = fits[0]
    if found["how"] == "by":
        if not VERBS.get(verb) or not isinstance(i["value"], (int, float)):
            return None
        value = i["value"] * (1 + VERBS[verb] * value / 100) if share else i["value"] + VERBS[verb] * value
    if i["choices"]:
        value = next((c for c in i["choices"] if isinstance(c, (int, float)) and abs(c - value) < 1e-9), None)
        if value is None:
            return None
    elif (i["low"] is not None and value < i["low"]) or (i["high"] is not None and value > i["high"]):
        return None  # Outside the usual range is for the AI to judge.
    return i["key"], round(value, 9)


def plain_change(words, inputs):
    """The new values, when a message only sets values of the design. Anything less certain is left to the AI."""
    text = " ".join(words.lower().split()).rstrip(".!")
    if not inputs or len(text) > 160 or "?" in text or "\n" in words:
        return None
    text = re.sub(r"^(?:(?:please|ok|okay|now|then|can you|could you|i want you to|i want to|i want|let's|kindly)\s+)+", "", text)
    text = re.sub(r"\s+(?:please|for me|now)$", "", text)
    out = {}
    for part in re.split(r"\s*(?:,\s*(?:and\s+)?|;\s*|\s+and\s+)(?=[a-z])", text):
        got = _one(part, inputs)
        if not got or got[0] in out:
            return None
        out[got[0]] = got[1]
    return out or None
