"""Reads the files that a person gives, such as measured data from a logger or a spreadsheet. Used by the server too, so it needs nothing else."""
import re

MARKS = ("\t", ";", ",")


def number(cell, comma=False):
    """The number in a cell, or None. comma: the file writes 1,5 for one and a half."""
    cell = cell.strip().strip('"').replace("\u2212", "-").replace("\u00a0", "")
    if comma:
        cell = cell.replace(".", "").replace(",", ".")
    elif re.fullmatch(r"[-+]?\d{1,3}(,\d{3})+(\.\d+)?", cell):
        cell = cell.replace(",", "")
    try:
        value = float(cell)
    except ValueError:
        return None
    return value if value == value and abs(value) != float("inf") else None


def split(line, mark):
    if mark is None:
        return line.split()
    if '"' not in line:
        return line.split(mark)
    out, now, inside = [], "", False
    for c in line:
        if c == '"':
            inside = not inside
        elif c == mark and not inside:
            out.append(now)
            now = ""
        else:
            now += c
    return [*out, now]


def table(text):
    """{column name: list of numbers and None, or list of words}, or None when the text is not a table."""
    lines = [line for line in text.lstrip("\ufeff").splitlines() if line.strip()]
    if len(lines) < 3:
        return None
    middle = lines[len(lines) // 3: len(lines) // 3 + 40]
    mark = next((m for m in MARKS if sum(m in line for line in middle) > 0.8 * len(middle)), None)
    comma = mark != "," and sum(bool(re.search(r"\d,\d", line)) for line in middle) > 0.5 * len(middle) and not any(re.search(r"\d\.\d", line) for line in middle)
    rows = [[c.strip() for c in split(line, mark)] for line in lines]
    wide = max(set(map(len, rows[-len(middle):])), key=[len(r) for r in rows[-len(middle):]].count)
    while wide > 1 and all(len(r) < wide or not r[wide - 1] for r in rows):
        wide -= 1  # A mark at the end of every line makes an empty column.
    filled = lambda r: [number(c, comma) for c in r[:wide]]
    first = next((n for n, r in enumerate(rows) if len(r) >= wide and any(v is not None for v in filled(r))), None)
    if first is None or len(rows) - first < 2:
        return None
    body = [(r + [""] * wide)[:wide] for r in rows[first:]]
    if sum(any(v is not None for v in filled(r)) for r in body) < 0.8 * len(body):
        return None
    heads = [r[:wide] for r in rows[:first] if len(r) >= wide]
    names = [" ".join(h[k] for h in heads[-2:] if k < len(h) and h[k]).strip() for k in range(wide)] if heads else [""] * wide
    out = {}
    for k in range(wide):
        cells = [r[k] for r in body]
        values = [number(c, comma) for c in cells]
        name = names[k] or f"Column {k + 1}"
        while name in out:
            name += " again"
        out[name] = values if sum(v is not None for v in values) >= 0.6 * sum(bool(c) for c in cells) and any(v is not None for v in values) else cells
    return out


def about(name, text, room=12000):
    """What a file holds, in a few lines."""
    found = table(text)
    if not found:
        return f"{name}, a text:\n{text[:room]}" + ("\n(cut here, the rest is in the file)" if len(text) > room else "")
    rows, said = len(next(iter(found.values()))), []
    for column, cells in found.items():
        numbers = [c for c in cells if isinstance(c, float)]
        said.append(f"  {column!r}: {len(numbers)} numbers from {min(numbers):.6g} to {max(numbers):.6g}, beginning {', '.join('blank' if c is None else f'{c:.6g}' for c in cells[:4])}" if numbers else f"  {column!r}: words, beginning {', '.join(map(repr, cells[:4]))}")
    return f"{name}, a table with {rows} rows and these columns:\n" + "\n".join(said[:40])
