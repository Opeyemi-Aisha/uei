"""Where things lie on the flow diagrams and P&IDs, when the person or the AI moves them. Nucle's page draws them there."""
import json
import math
import re

WIDE, HIGH = 420, 297


def key(title):
    """The short name of a sheet, which stays the same when the design is worked out again."""
    found = re.search(r"P&ID \d+|block flow diagram|flow diagram \d+|flow diagram", title)
    return found[0] if found else title.split(", ")[-1][:50]


def places(show):
    """The things that can be moved on each diagram, with their centres. Lines have no centre."""
    out = {}
    for sheet in show:
        if sheet["kind"] != "sheet" or not sheet.get("free"):
            continue
        things, lines = {}, []
        for i in sheet["items"]:
            name = i.get("part")
            if not name or i.get("x0"):
                continue
            if i["t"] == "circle":
                things.setdefault(name, []).append((i["x"], i["y"]))
            elif i["t"] == "poly" and i.get("c") and not (i.get("f") == "ink" and len(i["p"]) == 3):
                xs, ys = zip(*i["p"])
                things.setdefault(name, []).append(((min(xs) + max(xs)) / 2, (min(ys) + max(ys)) / 2))
            elif i["t"] == "poly" and (line := re.search(r"-(\d{4,})-", name)) and line[1] not in lines:
                lines.append(line[1])
        out[key(sheet["title"])] = {"things": {k: [round(v) for v in p[0]] for k, p in things.items()}, "lines": lines}
    return out


def note(places, layout):
    """Tells the AI where things are now."""
    said = []
    for sheet, here in (places or {}).items():
        shifts = ((layout or {}).get(sheet) or {}).get("m", {})
        at = [f"{k} ({p[0] + shifts.get(k, [0, 0])[0]:.0f}, {p[1] + shifts.get(k, [0, 0])[1]:.0f})" for k, p in here["things"].items() if not k.isdigit()]
        streams = [k for k in here["things"] if k.isdigit()]
        said.append(f"{sheet}: {', '.join(at)}" + (f"; streams {', '.join(streams)}" if streams else "") + (f"; lines {', '.join(here['lines'])}" if here["lines"] else ""))
    return ("\nWhere things are on the diagrams, in millimetres from the lower left corner (use arrange to move them): " + ". ".join(said))[:6000] if said else ""


def moves(places, layout, wanted):
    """The layout after the AI moved things."""
    new = json.loads(json.dumps(layout or {}))
    if not isinstance(wanted, list) or not 1 <= len(wanted) <= 60:
        raise ValueError("moves must be a list of 1 to 60 moves")
    for move in wanted:
        named = str(move["sheet"])
        sheet = next((s for s in places if s.lower() == named.lower().strip()), None) or key(named)
        if sheet not in places:
            raise ValueError(f"there is no diagram {named!r}. There are: {', '.join(places) or 'none'}")
        thing, by = str(move["thing"]).strip(), [float(move["right"]), float(move["up"])]
        if not all(math.isfinite(v) and abs(v) <= WIDE for v in by):
            raise ValueError("right and up must be millimetres on the sheet")
        here = places[sheet]
        line = re.fullmatch(r"(?:line|stream)\s+(\S+)", thing, re.I)
        if line and (line[1] in here["lines"] or line[1] in here["things"]):
            kind, thing = "s", line[1]
        elif thing in here["lines"]:
            kind = "s"
        else:
            kind, thing = "m", next((t for t in here["things"] if t.lower() == thing.lower()), None)
            if thing is None:
                raise ValueError(f"{move['thing']!r} is not on {sheet}. There are: {', '.join(here['things'])[:900]}; lines {', '.join(here['lines'])}")
            x, y = (a + b + c for a, b, c in zip(here["things"][thing], new.get(sheet, {}).get("m", {}).get(thing, [0, 0]), by))
            if not (12 <= x <= WIDE - 12 and 12 <= y <= HIGH - 12):
                raise ValueError(f"that would put {thing} at ({x:.0f}, {y:.0f}), which is off the sheet")
        old = new.setdefault(sheet, {}).setdefault(kind, {}).get(thing, [0, 0])
        new[sheet][kind][thing] = [round(old[0] + by[0], 2), round(old[1] + by[1], 2)]
    return clean(new)


def clean(layout):
    """Keeps only what a layout can hold, since it comes from outside."""
    def pair(p):
        a, b = p
        if any(isinstance(v, bool) or not isinstance(v, (int, float)) or not math.isfinite(v) or abs(v) > 5000 for v in (a, b)):
            raise ValueError("not a place")
        return [round(a, 2), round(b, 2)]

    def line(r):
        if not 2 <= len(r["p"]) <= 80 or len(r["e"]) != 2:
            raise ValueError("not a line")
        return {"p": [pair(p) for p in r["p"]], "e": [pair(p) for p in r["e"]]}
    if not isinstance(layout, dict) or len(layout) > 80:
        raise ValueError("not a layout")
    out = {}
    for sheet, given in layout.items():
        mine = {}
        for kind, read in (("m", pair), ("r", line), ("t", pair), ("s", pair)):
            things = given.get(kind) or {}
            if len(things) > 400:
                raise ValueError("too many things")
            if things:
                mine[kind] = {str(k)[:120]: read(v) for k, v in things.items()}
        if mine:
            out[str(sheet)[:60]] = mine
    return out
