"""What UEI's AI uses inside a simulation: it drives real engineering programs and shows the results."""
import base64
import importlib
import importlib.metadata
import io
import json
import math
import os
import re
import shutil
import subprocess
import sys
import time
import zipfile
from pathlib import Path

import numpy as np

_show, _log, _files, _used, _inputs, _edits = [], [], [], {}, [], {}
_ready, _touched = set(), set()  # Libraries loaded in advance, and those really used.
_end = [time.time() + 170]  # The runner sets the real one.


def _need(ok, message):
    if not ok:
        raise ValueError(message)


def _short(text, limit=200):
    return str("" if text is None else text)[:limit]


def _number(value, name):
    value = float(value)
    _need(math.isfinite(value), f"{name} is not a finite number")
    return float(f"{value:.7g}")


def _list(values, name, blank=False):
    a = np.asarray(values, dtype=float).ravel()
    _need(a.size > 1, f"{name} needs at least 2 numbers")
    _need(blank or np.isfinite(a).all(), f"{name} contains a value that is not a finite number")
    return [float(f"{v:.6g}") if math.isfinite(v) else None for v in a]


def _add(item):
    _need(len(_show) < 160, "too many outputs in one run")
    _show.append(item)


# ---------- What the person sees ----------
BRAND = "UEI"  # The name in the title block of drawings.


def result(name, value, unit=""):
    _add({"kind": "result", "name": _short(name), "value": value if isinstance(value, str) else _number(value, f'result "{name}"'), "unit": _short(unit)})


def check(name, passed, detail=""):
    _need(isinstance(passed, (bool, np.bool_)), f'check "{name}" needs True or False')
    _add({"kind": "check", "name": _short(name), "passed": bool(passed), "detail": _short(detail, 600)})


def assume(text):
    _add({"kind": "assume", "text": _short(text, 600)})


def plot(title, x, series, x_label="", y_label="", marks=None, points=()):
    """points: names of series that are shown as separate points, such as measurements. marks: names to write along the x axis instead of the numbers. A series may have gaps (nan)."""
    xs = _list(x, "plot x")
    _need(isinstance(series, dict) and 1 <= len(series) <= 8, "plot series must be a dict with 1 to 8 named lists")
    pick = np.unique(np.linspace(0, len(xs) - 1, min(800, len(xs))).round().astype(int))
    lines = []
    for name, values in series.items():
        ys = _list(values, f'plot series "{name}"', blank=True)
        _need(sum(y is not None for y in ys) > 1, f'plot series "{name}" needs at least 2 finite numbers')
        _need(len(ys) == len(xs), f'plot series "{name}" has {len(ys)} values but x has {len(xs)}')
        lines.append({"name": _short(name), "y": [ys[i] for i in pick], **({"points": True} if name in points else {})})
    _add({"kind": "plot", "title": _short(title), "x": [xs[i] for i in pick], "series": lines, "marks": [_short(marks[i], 24) for i in pick] if marks else None, "xLabel": _short(x_label), "yLabel": _short(y_label)})


def heatmap(title, x, y, values=None, frames=None, times=None, unit="", x_label="", y_label="", time_label=""):
    xs, ys = np.asarray(x, float).ravel(), np.asarray(y, float).ravel()
    grids = [np.asarray(g, float) for g in (frames if frames is not None else [values])]
    _need(1 <= len(grids) <= 120 and xs.size > 1 and ys.size > 1, "heatmap needs x, y and up to 120 grids")
    for g in grids:
        _need(g.shape == (ys.size, xs.size), f"each heatmap grid must have shape (len(y), len(x)) = {(ys.size, xs.size)}, got {g.shape}")
    down, across = max(1, math.ceil(ys.size / 220)), max(1, math.ceil(xs.size / 220))
    flat = [_list(g[::down, ::across], "heatmap", blank=True) for g in grids]
    _need(any(v is not None for f in flat for v in f), "heatmap has no finite values")
    _add({"kind": "heatmap", "title": _short(title), "x": _list(xs[::across], "x"), "y": _list(ys[::down], "y"), "frames": flat, "times": [_number(t, "time") for t in times] if times is not None else None,
          "unit": _short(unit), "xLabel": _short(x_label), "yLabel": _short(y_label), "timeLabel": _short(time_label)})


def mesh(title, nodes, triangles=(), quads=(), lines=(), values=None, displacement=None, unit=""):
    p = np.asarray(nodes, float)
    _need(p.ndim == 2 and p.shape[1] in (2, 3), "mesh nodes must be rows of [x, y] or [x, y, z]")
    p = p if p.shape[1] == 3 else np.column_stack([p, np.zeros(len(p))])
    tri = np.asarray(triangles, int).reshape(-1, 3)
    if len(quads):
        q = np.asarray(quads, int).reshape(-1, 4)
        tri = np.vstack([tri, q[:, [0, 1, 2]], q[:, [0, 2, 3]]])
    bars = np.asarray(lines, int).reshape(-1, 2)
    _need(len(tri) + len(bars) > 0, "mesh needs triangles, quads or lines")
    used = np.unique(np.concatenate([tri.ravel(), bars.ravel()]))
    _need(used[0] >= 0 and used[-1] < len(p), "mesh refers to a node that does not exist")
    _need(len(used) <= 40000, "mesh has too many nodes to show. Pass only the outside faces, or use a coarser mesh")
    place = np.zeros(len(p), int)
    place[used] = np.arange(len(used))
    item = {"kind": "mesh", "title": _short(title), "nodes": _list(p[used], "mesh nodes"), "triangles": place[tri].ravel().tolist(), "lines": place[bars].ravel().tolist(), "values": None, "displacement": None, "unit": _short(unit)}
    if values is not None:
        _need(len(values) == len(p), f"mesh values needs one number per node ({len(p)})")
        item["values"] = _list(np.asarray(values, float)[used], "mesh values")
    if displacement is not None:
        d = np.asarray(displacement, float)
        _need(len(d) == len(p), f"mesh displacement needs one vector per node ({len(p)})")
        item["displacement"] = _list((d if d.shape[1] == 3 else np.column_stack([d, np.zeros(len(d))]))[used], "mesh displacement")
    _add(item)


def sketch(title, shapes):
    sizes = {"line": 4, "arrow": 4, "rect": 4, "circle": 3, "text": 2}
    out = []
    for s in shapes:
        _need(s.get("type") in sizes and len(s.get("at", ())) == sizes[s["type"]], "sketch shapes are {type, at}: line and arrow [x1, y1, x2, y2], rect [x, y, width, height], circle [x, y, radius], text [x, y]")
        out.append({"type": s["type"], "at": [_number(v, "sketch position") for v in s["at"]], "text": _short(s.get("text")), "tone": s.get("tone") if s.get("tone") in ("hot", "cold", "good", "soft") else "", "fill": bool(s.get("fill"))})
    _need(1 <= len(out) <= 400, "sketch needs between 1 and 400 shapes")
    _add({"kind": "sketch", "title": _short(title), "shapes": out})


def sheet(title, project="", ticks=False):
    """A drawing sheet, A3 in millimetres. See sheets.Sheet."""
    from sheets import Sheet
    return Sheet(title, project, ticks)


def flowsheet(title, units, streams, instruments=(), notes=(), about=None):
    """Process flow diagram with standard symbols, laid out automatically."""
    from sheets import flowsheet as draw
    s = draw(title, units, streams, instruments)
    s.about = about or {}
    s.notes += [_short(n, 150) for n in notes]
    s.done()


def blocks(title, blocks, arrows, notes=(), about=None):
    """A block diagram of anything: a process, a control loop, a power system, a machine, a method."""
    from blocks import draw
    boxes = [{"id": b} if isinstance(b, str) else dict(b) for b in (blocks.values() if isinstance(blocks, dict) else blocks)]
    _need(1 <= len(boxes) <= 28, "a block diagram has 1 to 28 blocks. Join small steps into one block")
    known = {str(b["id"]): (str(b.get("label") or b["id"]), str(b.get("note") or "")) for b in boxes}
    _need(len(known) == len(boxes), "two blocks have the same id")
    lines = []
    for n, a in enumerate(arrows, 1):
        a = dict(zip(("from", "to", "label", "note"), a)) if isinstance(a, (list, tuple)) else dict(a)
        a = {**a, "id": f"arrow {n}", "from": str(a["from"]), "to": str(a["to"])}
        _need(a["from"] in known or a["to"] in known, f"the arrow from {a['from']} to {a['to']} touches no block. The blocks are {', '.join(known)}")
        lines.append(a)
    _need(len(lines) <= 60, "a block diagram has at most 60 arrows")
    s = draw(title, known, lines)
    name = lambda x: known[x][0] if x in known else x
    for b in boxes:
        s.about[str(b["id"])] = {"name": _short(b.get("label") or b["id"], 80), "facts": [["", _short(t, 80)] for t in str(b.get("note") or "").split("\n") if t], "ask": [str(b["id"]), str(b.get("label") or ""), *map(str, b.get("ask", ()))], "inputs": [b["input"]] if b.get("input") else [], **({"where": _short(b["where"], 200)} if b.get("where") else {})}
    for a in lines:
        outside = a["from"] if a["from"] not in known else a["to"] if a["to"] not in known else ""
        s.about[a["id"]] = {"name": _short(outside or a.get("label") or "Arrow", 80), "where": _short(f"From {name(a['from'])} to {name(a['to'])}", 200), "facts": [["", _short(a[k], 80)] for k in ("label", "note") if a.get(k) and (outside or k == "note")], "ask": [outside, *map(str, a.get("ask", ()))], "inputs": [a["input"]] if a.get("input") else [], **(a.get("about") or {})}
    for x, more in (about or {}).items():
        s.about.setdefault(x, {}).update(more)
    s.notes += [_short(n, 150) for n in notes]
    s.done()


def step(name, formula, value, unit=""):
    """One line of the calculation, for people who want to follow it."""
    _add({"kind": "step", "name": _short(name), "formula": _short(formula, 300), "value": value if isinstance(value, str) else _number(value, f'step "{name}"'), "unit": _short(unit)})


def table(title, columns, rows, tab=None):
    """tab="balance" puts it with the material and energy balances, and tab="equipment" with the equipment lists."""
    clean = [[_number(v, f'table "{title}"') if isinstance(v, (int, float, np.number)) and not isinstance(v, bool) else _short(v) for v in r] for r in rows]
    _need(1 <= len(clean) <= 400 and all(len(r) == len(columns) for r in clean), "table needs 1 to 400 rows, each as long as the list of columns")
    _add({"kind": "table", "title": _short(title), "columns": [_short(c) for c in columns], "rows": clean, "tab": tab})


def input(name, value, unit="", low=None, high=None, *more, group=None, choices=None, key=None):
    """A value of the design that the person can change. Returns the value to use."""
    for extra in more:  # A group or a list of choices may also come without its name.
        group, choices = (group or extra, choices) if isinstance(extra, str) else (group, choices or extra)
    group = group or "Design"
    key = re.sub(r"\W+", "_", (key or name).lower()).strip("_")
    _need(all(i["key"] != key for i in _inputs), f'there are two inputs called "{name}"')
    _need(len(_inputs) < 60, "too many inputs")
    first = value
    if key in _edits:
        given = _edits[key]
        if choices:
            value = next((c for c in choices if str(c) == str(given)), value)
        elif isinstance(value, (int, float)):
            try:
                new = float(given)
                if new == new:  # A whole number may become a part of one, unless it counts things.
                    value = new if isinstance(first, float) or (unit and not new.is_integer()) else type(first)(round(new))
            except (TypeError, ValueError):
                pass
        else:
            value = str(given)
    if not choices and isinstance(value, (int, float)):
        value = max(value, low) if low is not None else value
        value = min(value, high) if high is not None else value
    _inputs.append({"key": key, "name": _short(name), "value": value if isinstance(value, (int, float)) else _short(value), "first": first if isinstance(first, (int, float)) else _short(first), "unit": _short(unit), "low": low, "high": high, "group": _short(group), "choices": [c if isinstance(c, (int, float)) else _short(c) for c in choices] if choices else None})
    return value


def Frame(*args, **options):
    from frames import Frame as F
    return F(*args, **options)


def Part(*args, **options):
    from parts import Part as P
    return P(*args, **options)


def lightest(*args, **options):
    from parts import lightest as go
    return go(*args, **options)


def Plant(title, build, **settings):
    from plants import Plant as P
    return P(title, build, **settings)


def __getattr__(name):
    """uei.ground, uei.concrete and uei.wells are loaded when a script first uses them."""
    if name in ("ground", "concrete", "wells"):
        return importlib.import_module(name)
    raise AttributeError(f"there is no uei.{name}")


def Building(*args, **options):
    from buildings import Building as B
    return B(*args, **options)


def shell_and_tube(**options):
    from exchangers import ShellAndTube
    return ShellAndTube(**options)


def data(name=None):
    from matching import data as read
    return read(name)


def seconds(cells):
    from matching import seconds as read
    return read(cells)


def match(*args, **options):
    from matching import match as go
    return go(*args, **options)


def log(*parts):
    if len(_log) < 300:
        _log.append(" ".join(str(p) for p in parts)[:1500])


# ---------- Running the programs ----------

def _record(name, version=""):
    _used.setdefault(name, {"name": name, "version": version, "runs": 0})["runs"] += 1


def _keep(name, data):
    """Offer the program's own input file, so an engineer can open it in the program."""
    data = data.encode() if isinstance(data, str) else data
    if len(_files) < 14 and len(data) <= 1_500_000 and all(f["name"] != name for f in _files):
        _files.append({"name": re.sub(r"[^\w.-]", "_", name), "data": base64.b64encode(data).decode()})


def _call(command, folder, env=None):
    if not shutil.which(command[0]):
        raise RuntimeError(f"{command[0]} is not installed on this server")
    timeout = max(1, _end[0] - time.time() - 3)
    try:
        done = subprocess.run(command, cwd=folder, capture_output=True, text=True, errors="replace", timeout=timeout, env={**os.environ, "PWD": str(folder), **(env or {})})
    except subprocess.TimeoutExpired:
        raise RuntimeError(f"{command[0]} was still running after {timeout:.0f} seconds. Use a coarser mesh or fewer steps") from None
    return done.returncode, done.stdout + done.stderr


def _folder(name):
    base, n = Path.cwd() / re.sub(r"\W", "_", name), 1
    folder = base
    while folder.exists():
        n += 1
        folder = base.with_name(f"{base.name}_{n}")
    folder.mkdir()
    return folder


# ---------- CalculiX: solids, structures, vibration, buckling, heat ----------

_CORNERS = {1: [(0, 1, 2, 3), (4, 5, 6, 7), (0, 1, 5, 4), (1, 2, 6, 5), (2, 3, 7, 6), (3, 0, 4, 7)], 2: [(0, 1, 2), (3, 4, 5), (0, 1, 4, 3), (1, 2, 5, 4), (2, 0, 3, 5)], 3: [(0, 1, 2), (0, 1, 3), (1, 2, 3), (2, 0, 3)], 7: [(0, 1, 2)], 9: [(0, 1, 2, 3)]}
_CORNERS |= {4: _CORNERS[1], 5: _CORNERS[2], 6: _CORNERS[3], 8: _CORNERS[7], 10: _CORNERS[9]}


class CalculixResult:
    """ids: node numbers. xyz: their positions. steps: one dict per saved result, with "time" and arrays such as DISP, STRESS, NDTEMP."""

    def __init__(self, folder, name):
        self.dat = (folder / f"{name}.dat").read_text(errors="replace") if (folder / f"{name}.dat").exists() else ""
        self.ids, self.xyz, self.faces, self.bars, self.steps = np.array([], int), np.zeros((0, 3)), [], [], []
        self._read(folder / f"{name}.frd")
        self.frequencies = self._table("E I G E N V A L U E   O U T P U T", 3)
        self.buckling_factors = self._table("B U C K L I N G   F A C T O R   O U T P U T", 1)

    def _read(self, path):
        ids, xyz, cells, step, rows, name, mode, time = [], [], [], None, None, "", "", 0.0
        for line in path.read_text(errors="replace").splitlines():
            key = line[:5]
            if key == "    2":
                mode = "nodes"
            elif key == "    3":
                mode = "cells"
            elif key == "  100":
                mode, time = "", float(line[12:24])
            elif key == " -4  ":
                name, rows, mode = line[5:13].strip(), {}, "data"
                if step is None or name in step or step["time"] != time:
                    step = {"time": time}
                    self.steps.append(step)
                step[name] = rows
            elif key[:3] == " -3":
                mode = ""
            elif key[:3] == " -1" and mode == "nodes":
                ids.append(int(line[3:13]))
                xyz.append([float(line[i:i + 12]) for i in (13, 25, 37)])
            elif key[:3] == " -1" and mode == "cells":
                cells.append((int(line[13:18]), []))
            elif key[:3] == " -2" and mode == "cells":
                cells[-1][1].extend(int(line[i:i + 10]) for i in range(3, len(line.rstrip()), 10))
            elif key[:3] == " -1" and mode == "data":
                last = int(line[3:13])
                rows[last] = [float(line[i:i + 12]) for i in range(13, len(line.rstrip()), 12)]
            elif key[:3] == " -2" and mode == "data":
                rows[last] += [float(line[i:i + 12]) for i in range(13, len(line.rstrip()), 12)]
        self.ids, self.xyz = np.array(ids), np.array(xyz)
        where = {n: i for i, n in enumerate(ids)}
        for s in self.steps:
            for key, rows in list(s.items()):
                if key != "time":
                    width = max((len(r) for r in rows.values()), default=1)
                    a = np.full((len(ids), width), np.nan)
                    for n, r in rows.items():
                        if n in where:
                            a[where[n], :len(r)] = r
                    s[key] = a[:, 0] if width == 1 else a
        seen = {}
        for kind, nodes in cells:
            if kind in (11, 12):
                self.bars.append((where[nodes[0]], where[nodes[1]]))
            for face in _CORNERS.get(kind, ()):
                f = tuple(where[nodes[i]] for i in face)
                seen.setdefault(tuple(sorted(f)), []).append(f)
        self.faces = [f[0] for f in seen.values() if len(f) == 1]

    def _table(self, title, column):
        out = []
        if title in self.dat:
            for line in self.dat.split(title, 1)[1].splitlines():
                cells = line.split()
                if len(cells) > column and cells[0].isdigit():
                    out.append(float(cells[column].replace("D", "E")))
                elif out:
                    break
        return out

    def last(self, name):
        """The newest result of one kind: DISP (x, y, z), STRESS (SXX, SYY, SZZ, SXY, SYZ, SZX), NDTEMP, FORC, FLUX."""
        for step in reversed(self.steps):
            if name in step:
                return step[name][:, :3] if name in ("DISP", "FORC", "FLUX") else step[name]
        raise KeyError(f"CalculiX saved no {name}. It saved {sorted({k for s in self.steps for k in s} - {'time'})}. Ask for it with *NODE FILE or *EL FILE")

    def von_mises(self, step=None):
        s = (self.last("STRESS") if step is None else self.steps[step]["STRESS"]).T
        return np.sqrt(0.5 * ((s[0] - s[1]) ** 2 + (s[1] - s[2]) ** 2 + (s[2] - s[0]) ** 2) + 3 * (s[3] ** 2 + s[4] ** 2 + s[5] ** 2))

    def nearest(self, x, y, z=0.0):
        """Row number of the node closest to a point."""
        return int(np.argmin(((self.xyz - [x, y, z]) ** 2).sum(1)))

    def show(self, title, values=None, unit="", displacement=None):
        """Draw the model. values: one number per node, such as von_mises() / 1e6."""
        keep = lambda n: [f for f in self.faces if len(f) == n]
        clean = None if values is None else np.nan_to_num(np.asarray(values, float))
        mesh(title, self.xyz, keep(3), keep(4), self.bars, clean, None if displacement is None else np.nan_to_num(np.asarray(displacement)[:, :3]), unit)


def calculix(deck, name="model"):
    """Run a CalculiX input deck (Abaqus-style text) and read its results."""
    folder = _folder(f"calculix_{name}")
    (folder / f"{name}.inp").write_text(deck)
    _keep(f"{name}.inp", deck)
    version = re.search(r"[\d.]+", _call(["ccx", "-v"], folder)[1])
    _record("CalculiX", version[0] if version else "")
    code, text = _call(["ccx", "-i", name], folder)
    errors = re.findall(r"\*ERROR.*(?:\n(?!\s*\n).*){0,4}", text)
    done = folder / f"{name}.frd"
    if code or errors or not done.exists() or "Job finished" not in text:
        raise RuntimeError("CalculiX stopped: " + ("\n".join(errors)[:1500] or text[-1200:]))
    for w in dict.fromkeys(re.findall(r"\*WARNING.*(?:\n(?!\s*\n).*){0,2}", text)):
        if len(_log) < 12:
            log("CalculiX warning:", " ".join(w.split())[:300])
    found = CalculixResult(folder, name)
    if not found.steps and not found.dat:
        raise RuntimeError("CalculiX ran but saved no results. Add *NODE FILE and *EL FILE to the step")
    return found


def gmsh_deck(element=None):
    """Turn the mesh now in gmsh into CalculiX text: *NODE, *ELEMENT, and for each named physical group an *ELSET (volumes),
    an *NSET, and a *SURFACE for pressure or heat (surfaces of a solid). Names are in capitals."""
    import gmsh
    _record("Gmsh", gmsh.option.getString("General.Version"))
    kinds = {4: ("C3D4", range(4)), 11: ("C3D10", (0, 1, 2, 3, 4, 5, 6, 7, 9, 8)), 5: ("C3D8", range(8)), 17: ("C3D20", (0, 1, 2, 3, 4, 5, 6, 7, 8, 11, 13, 9, 16, 18, 19, 17, 10, 12, 14, 15)), 6: ("C3D6", range(6)), 2: ("S3", range(3)), 9: ("S6", range(6)), 3: ("S4", range(4)), 16: ("S8", range(8))}
    tags, xyz, _ = gmsh.model.mesh.getNodes()
    out = ["*NODE, NSET=NALL"] + [f"{t},{a:.9g},{b:.9g},{c:.9g}" for t, (a, b, c) in zip(tags, xyz.reshape(-1, 3))]
    dim = 3 if len(gmsh.model.mesh.getElements(3)[0]) else 2
    face_of, rows = {}, lambda v: [", ".join(map(str, v[i:i + 12])) for i in range(0, len(v), 12)]
    corner = {4: [(0, 1, 2), (0, 3, 1), (1, 3, 2), (2, 3, 0)], 5: [(0, 1, 2, 3), (4, 7, 6, 5), (0, 4, 5, 1), (1, 5, 6, 2), (2, 6, 7, 3), (3, 7, 4, 0)]}
    corner[11], corner[17] = corner[4], corner[5]
    for kind, elements, nodes in zip(*gmsh.model.mesh.getElements(dim)):
        _need(int(kind) in kinds, f"gmsh made an element type ({kind}) that this helper cannot pass to CalculiX")
        name, order = kinds[int(kind)]
        nodes = np.asarray(nodes).reshape(len(elements), -1)
        out.append(f"*ELEMENT, TYPE={element or name}, ELSET=EALL")
        for e, row in zip(elements, nodes):
            cells = [str(e)] + [str(row[i]) for i in order]
            out += [",".join(cells[:16]) + ("," if len(cells) > 16 else "")] + ([",".join(cells[16:])] if len(cells) > 16 else [])
            for n, f in enumerate(corner.get(int(kind), ()), 1):
                face_of.setdefault(frozenset(row[i] for i in f), (e, n))
    for d, tag in gmsh.model.getPhysicalGroups():
        name = re.sub(r"\W", "_", gmsh.model.getPhysicalName(d, tag) or f"GROUP{tag}").upper()
        out += [f"*NSET, NSET={name}"] + rows(sorted(gmsh.model.mesh.getNodesForPhysicalGroup(d, tag)[0].tolist()))
        inside, faces = [], []
        for entity in gmsh.model.getEntitiesForPhysicalGroup(d, tag):
            for kind, elements, nodes in zip(*gmsh.model.mesh.getElements(d, entity)):
                if d == dim:
                    inside += [int(e) for e in elements]
                elif d == 2 and dim == 3:
                    n = 4 if int(kind) in (3, 16) else 3
                    faces += [face_of[k] for k in (frozenset(r[:n]) for r in np.asarray(nodes).reshape(len(elements), -1)) if k in face_of]
        if inside:
            out += [f"*ELSET, ELSET={name}"] + rows(inside)
        if faces:
            out += [f"*SURFACE, NAME={name}, TYPE=ELEMENT"] + [f"{e}, S{n}" for e, n in faces]
    return "\n".join(out) + "\n"


# ---------- ngspice: circuits ----------

def ngspice(netlist, name="circuit"):
    """Run a SPICE netlist. Returns one dict per analysis: "plot" is its name, the rest are arrays such as d["time"], d["v(out)"]."""
    folder = _folder(f"ngspice_{name}")
    lines = netlist.strip().splitlines()
    if lines and re.match(r"\s*([RLCVIDQMXBEFGHSK]\w*\s|\.)", lines[0], re.I):
        lines.insert(0, f"* {name}")  # SPICE always reads the first line as a title.
    if not any(line.strip().lower() == ".end" for line in lines):
        lines.append(".end")
    text = "\n".join(lines) + "\n"
    (folder / "circuit.cir").write_text(text)
    _keep(f"{name}.cir", text)
    version = re.search(r"ngspice-([\d.]+)", _call(["ngspice", "-v"], folder)[1])
    _record("ngspice", version[1] if version else "")
    code, said = _call(["ngspice", "-b", "-r", "out.raw", "circuit.cir"], folder)
    bad = [line for line in said.splitlines() if re.search(r"error|fatal|singular|aborted|unknown|no such", line, re.I)]
    raw = folder / "out.raw"
    if not raw.exists() or not raw.stat().st_size:
        fault = [line for line in said.splitlines() if line.strip() and not re.match(r"\s*(Note|Total|Maximum|Current|DRAM|Shared|Text|Stack|Library|Doing|Circuit|Using)\b.*(=|:|Solver)", line)]
        raise RuntimeError("ngspice stopped: " + "\n".join(fault)[:1500])
    for line in bad[:6]:
        log("ngspice:", line)
    for line in re.findall(r"^\w+\s+=\s+[-+\d.]+e[-+]\d+.*$", said, re.M)[:20]:
        log("ngspice measured:", line.strip())
    data, plots, at = raw.read_bytes(), [], 0
    while (start := data.find(b"Binary:\n", at)) >= 0:
        head = data[at:start].decode(errors="replace")
        get = lambda key: re.search(rf"^{key}:\s*(.*)$", head, re.M)[1].strip()
        many, points, is_complex = int(get(r"No\. Variables")), int(get(r"No\. Points")), "complex" in get("Flags")
        names = [line.split()[1].lower() for line in head.split("Variables:\n")[-1].splitlines()[:many]]
        start += 8
        size = many * points * (16 if is_complex else 8)
        block = np.frombuffer(data[start:start + size], complex if is_complex else float).reshape(points, many)
        plot_ = {n: block[:, i].copy() for i, n in enumerate(names)}
        if "frequency" in plot_:
            plot_["frequency"] = plot_["frequency"].real
        plots.append({"plot": get("Plotname"), **plot_})
        at = start + size
    return plots


# ---------- EPANET: water networks ----------

def epanet(network, name="network"):
    """Run an EPANET network (.inp text). Returns times in seconds and arrays by name:
    pressure, head, demand for each node, and flow, velocity, headloss for each link, in the network's own units."""
    from epanet import toolkit as tk
    folder = _folder(f"epanet_{name}")
    (folder / "net.inp").write_text(network)
    _keep(f"{name}.inp", network)
    p = tk.createproject()
    _record("EPANET", "2.3")
    try:
        tk.open(p, str(folder / "net.inp"), str(folder / "net.rpt"), "")
        nodes = [tk.getnodeid(p, i + 1) for i in range(tk.getcount(p, tk.NODECOUNT))]
        links = [tk.getlinkid(p, i + 1) for i in range(tk.getcount(p, tk.LINKCOUNT))]
        out = {"time": [], **{k: {n: [] for n in nodes} for k in ("pressure", "head", "demand")}, **{k: {n: [] for n in links} for k in ("flow", "velocity", "headloss")}}
        tk.openH(p)
        tk.initH(p, tk.NOSAVE)
        while True:
            out["time"].append(tk.runH(p))
            for key, code in (("pressure", tk.PRESSURE), ("head", tk.HEAD), ("demand", tk.DEMAND)):
                for i, n in enumerate(nodes, 1):
                    out[key][n].append(tk.getnodevalue(p, i, code))
            for key, code in (("flow", tk.FLOW), ("velocity", tk.VELOCITY), ("headloss", tk.HEADLOSS)):
                for i, n in enumerate(links, 1):
                    out[key][n].append(tk.getlinkvalue(p, i, code))
            if tk.nextH(p) <= 0:
                break
        tk.closeH(p)
        return {k: np.array(v) if k == "time" else {n: np.array(a) for n, a in v.items()} for k, v in out.items()}
    except Exception as error:
        try:
            tk.close(p)
        except Exception:
            pass
        report = (folder / "net.rpt").read_text(errors="replace") if (folder / "net.rpt").exists() else ""
        raise RuntimeError(f"EPANET stopped: {error}\n" + "\n".join(line.strip() for line in report.splitlines() if "rror" in line or "arning" in line)[:1200]) from None


# ---------- OpenFOAM: fluid flow ----------

class FoamResult:
    """times: the saved times. centres: cell centres (n, 3). field(name, time=None): values per cell. logs: text by command."""

    def __init__(self, folder, logs):
        self.folder, self.logs = folder, logs
        self.times = sorted((float(d.name) for d in folder.iterdir() if d.is_dir() and re.fullmatch(r"[\d.]+(e-?\d+)?", d.name)), key=float)
        self._names = {float(d.name): d.name for d in folder.iterdir() if d.is_dir() and re.fullmatch(r"[\d.]+(e-?\d+)?", d.name)}
        self.centres = self._cell_centres(folder / "constant" / "polyMesh")

    @staticmethod
    def _cell_centres(path):
        body = lambda name: (path / name).read_text().split("}", 1)[1]
        points = np.array([m.split() for m in re.findall(r"\(([^()]+)\)", body("points"))], float)
        faces = [np.array(m.split(), int) for m in re.findall(r"\d+\(([^()]+)\)", body("faces"))]
        cells = lambda name: np.array(re.search(r"\n\((.*?)\)", body(name), re.S)[1].split(), int)
        middle = np.array([points[f].mean(0) for f in faces])
        owner, neighbour = cells("owner"), cells("neighbour")
        total, count = np.zeros((owner.max() + 1, 3)), np.zeros(owner.max() + 1)
        for who, m in ((owner, middle), (neighbour, middle[:len(neighbour)])):
            np.add.at(total, who, m)
            np.add.at(count, who, 1)
        return total / count[:, None]

    def field(self, name, time=None):
        time = self.times[-1] if time is None else min(self.times, key=lambda t: abs(t - time))
        path = self.folder / self._names[time] / name
        if not path.exists():
            raise KeyError(f"OpenFOAM saved no {name} at time {time}. It saved {sorted(p.name for p in path.parent.iterdir())}")
        text = path.read_text(errors="replace")
        same = re.search(r"internalField\s+uniform\s+(\([^)]*\)|[^;\s]+)\s*;", text)
        if same:
            v = np.array([float(t) for t in same[1].strip("()").split()])
            count = len(self.centres) if getattr(self, "centres", None) is not None else 1
            return np.full(count, v[0]) if v.size == 1 else np.tile(v, (count, 1))
        block = re.search(r"internalField\s+nonuniform\s+List<(\w+)>\s*\n?(\d+)\s*\n?\((.*?)\n\)\s*;", text, re.S)
        if not block:
            raise RuntimeError(f"could not read {name}. Set writeFormat ascii in controlDict")
        numbers = np.array(block[3].replace("(", " ").replace(")", " ").split(), float)
        return numbers if block[1] == "scalar" else numbers.reshape(int(block[2]), -1)

    def grid(self, values, nx=120, ny=80, plane="xy", at=None):
        """Put cell values on an even grid for a heatmap. Returns x, y, grid. Places outside the flow are blank."""
        from scipy.spatial import cKDTree
        i, j = ["xyz".index(c) for c in plane]
        k = 3 - i - j
        c, v = self.centres, np.asarray(values, float)
        level = np.unique(c[:, k].round(9))
        near = np.abs(c[:, k] - level[np.argmin(np.abs(level - (np.median(c[:, k]) if at is None else at)))]) < 1e-7 if len(level) < 200 else np.ones(len(c), bool)
        p, v = c[near][:, [i, j]], v[near]
        x, y = np.linspace(p[:, 0].min(), p[:, 0].max(), nx), np.linspace(p[:, 1].min(), p[:, 1].max(), ny)
        X, Y = np.meshgrid(x, y)
        tree = cKDTree(p)
        d, n = tree.query(np.column_stack([X.ravel(), Y.ravel()]), k=min(4, len(p)))
        gap = tree.query(p, k=2)[0][:, 1]
        w = 1 / np.maximum(d, 1e-12) ** 2
        g = (v[n] * w).sum(1) / w.sum(1)
        g[d[:, 0] > 1.6 * np.maximum(gap[n].max(1), np.median(gap))] = np.nan
        return x, y, g.reshape(ny, nx)


_FOAM = {"WM_PROJECT_DIR": "/usr/share/openfoam", "FOAM_ETC": "/usr/share/openfoam/etc", "WM_PROJECT": "OpenFOAM", "FOAM_SIGFPE": "false"}


def openfoam(files, commands=("blockMesh", "icoFoam"), name="case"):
    """Run an OpenFOAM case. files: {"system/controlDict": text, ...}. commands: programs to run in order."""
    folder = _folder(f"openfoam_{name}")
    pack = io.BytesIO()
    with zipfile.ZipFile(pack, "w", zipfile.ZIP_DEFLATED) as z:
        for path, text in files.items():
            _need(not Path(path).is_absolute() and ".." not in Path(path).parts, "case files must use paths inside the case")
            text = text.lstrip("\n")
            if "FoamFile" not in text:
                kind = {"U": "volVectorField", "blockMeshDict": "dictionary"}.get(Path(path).name, "volScalarField" if path.startswith("0") else "dictionary")
                text = f"FoamFile {{ version 2.0; format ascii; class {kind}; object {Path(path).name}; }}\n{text}"
            (folder / path).parent.mkdir(parents=True, exist_ok=True)
            (folder / path).write_text(text)
            z.writestr(path, text)
    _keep(f"{name}_openfoam.zip", pack.getvalue())
    logs = {}
    for command in commands:
        parts = command.split() if isinstance(command, str) else list(command)
        code, text = _call(parts, folder, _FOAM)
        logs[parts[0]] = text
        if "OpenFOAM" not in _used:
            version = re.search(r"\((\d{4})\)", _call([parts[0], "-help"], folder, _FOAM)[1])
            _record("OpenFOAM", version[1] if version else "")
        if code or "FOAM FATAL" in text:
            fault = re.search(r"--> FOAM FATAL.*", text, re.S)
            raise RuntimeError(f"{parts[0]} stopped: " + " ".join((fault[0] if fault else text[-1200:]).split())[:1500])
    return FoamResult(folder, logs)


# ---------- Finishing ----------

def _describe():
    f = lambda v: v if isinstance(v, str) else f"{v:.6g}"
    span = lambda a: (lambda n: f"{f(min(n))} to {f(max(n))}")([v for v in a if v is not None])
    lines = []
    for s in sorted(_show, key=lambda s: (s["kind"] == "table") + (s.get("tab") == "equipment")):  # The long tables come last, in case they are cut.
        k = s["kind"]
        if k == "result":
            lines.append(f"Result: {s['name']} = {f(s['value'])} {s['unit']}")
        elif k == "check":
            lines.append(f"Check {'PASSED' if s['passed'] else 'FAILED'}: {s['name']}. {s['detail']}")
        elif k == "assume":
            lines.append(f"Assumption: {s['text']}")
        elif k == "plot":
            lines.append(f"Plot \"{s['title']}\": " + "; ".join(f"{l['name']} from {f(y[0])} to {f(y[-1])}, range {span(y)}" for l in s["series"] for y in [[v for v in l["y"] if v is not None]]))
        elif k == "heatmap":
            lines.append(f"Heatmap \"{s['title']}\": {len(s['frames'])} frame(s), last frame range {span(s['frames'][-1])} {s['unit']}" if any(v is not None for v in s["frames"][-1]) else f"Heatmap \"{s['title']}\"")
        elif k == "mesh":
            lines.append(f"3D model \"{s['title']}\": {len(s['nodes']) // 3} nodes" + (f", values {span(s['values'])} {s['unit']}" if s["values"] else ""))
        elif k == "step":
            lines.append(f"Step: {s['name']} = {f(s['value'])} {s['unit']}")
        elif k == "table":
            lines.append(f"Table \"{s['title']}\": " + " | ".join(s["columns"]) + "".join("\n  " + " | ".join(f(v) for v in r) for r in s["rows"][:25 if s["tab"] != "equipment" else 12]))
        else:
            lines.append(f"{'Drawing' if k == 'sheet' else 'Sketch'} \"{s['title']}\"")
    if not any(s["kind"] == "check" for s in _show):
        lines.append("Warning: this run made no independent check.")
    return "\n".join(lines + [f"Log: {line}" for line in _log])[:12000]


def _finish(error=None):
    more = (("pandapower", "pandapower", "pandapower"), ("control", "Python Control", "control"), ("fluids", "fluids", "fluids"), ("ht", "ht", "ht"), ("thermo", "thermo", "thermo"), ("sectionproperties", "sectionproperties", "sectionproperties")) if BRAND == "Nucle" else ()
    for module, name, package in (("cantera", "Cantera", "cantera"), ("CoolProp", "CoolProp", "CoolProp"), *(m for m in more if m[1] in _touched)):
        if module in sys.modules and (module not in _ready or name in _touched):
            _record(name, importlib.metadata.version(package))
    used = [{"name": u["name"], "version": u["version"]} for u in _used.values()]
    summary = _describe() if error is None else f"The run failed: {error}\n" + "\n".join(_log[-15:])
    return json.dumps({"ok": error is None, "show": _show, "files": _files, "used": used, "inputs": _inputs, "summary": summary[:12000]}, allow_nan=False)
