"""Block diagrams of anything: a plant, a control loop, a power system, a machine, a method.
The blocks are placed so that the arrows are short and run forwards, and the arrows go round the blocks, never through them."""
import heapq
import math
import random
import textwrap

import uei
from sheets import Sheet

wrap = lambda text, long: textwrap.wrap(str(text), max(4, long)) or [str(text)]

STEP = 4  # The arrows run on a grid of this many millimetres.
LEFT, RIGHT, LOW, HIGH = 14, 406, 34, 282


def place(blocks, arrows):
    """A column and a row for each block."""
    n = len(blocks)
    where = {b: k for k, b in enumerate(blocks)}
    lines = [(where[a], where[b]) for a, b in arrows if a in where and b in where and a != b]
    ahead, back = [], []

    def reaches(a, goal, seen):
        return a == goal or any(y not in seen and not seen.add(y) and reaches(y, goal, seen) for x, y in ahead if x == a)
    for a, b in lines:  # The order in which the arrows are given decides which one closes a loop.
        (back if reaches(b, a, {b}) else ahead).append((a, b))
    depth = [0] * n
    for _ in range(n):
        for a, b in ahead:
            depth[b] = max(depth[b], depth[a] + 1)
    wide = min(5 if n <= 20 else 7, max(1, max(depth) + 1 if max(depth) + 1 <= 5 else 4 if n <= 8 else 5))
    tall = min(8, math.ceil(n / wide) + (1 if max(depth) + 1 < n else 0))

    first = min(range(n), key=lambda k: (depth[k], -max((depth[b] for b in range(n) if reaches(k, b, {k})), default=0), k))  # The drawing begins at the top left.

    def cost(at):
        here, total = {p: k for k, p in enumerate(at)}, 0.0
        for a, b in lines:
            (x, y), (u, v) = at[a], at[b]
            loop = (a, b) in back
            dx, dy = u - x, v - y
            total += abs(dx) + 1.5 * abs(dy) + (0 if dx > 0 else .7 if dx == 0 else (.2 if loop else 1.9))
            if dy < 0 and not loop:
                total += 1.1
            if dy == 0:
                total += 1.2 * sum((c, y) in here for c in range(min(x, u) + 1, max(x, u)))
            if dx == 0:
                total += 1.2 * sum((x, r) in here for r in range(min(y, v) + 1, max(y, v)))
        return total + .4 * at[first][0] + .8 * at[first][1] + .35 * len({y for _, y in at}) + .12 * sum(y for _, y in at)
    order = sorted(range(n), key=lambda k: (depth[k], k))
    best, rng = None, random.Random(4)
    for turn in range(10):
        cells = [(x, y) for y in range(tall) for x in range(wide)]
        at = [None] * n
        if turn == 0:
            for k, cell in zip(order, cells):
                at[k] = cell
        elif turn == 1 and max(depth) < wide:
            used = {}
            for k in order:
                y = used.get(depth[k], 0)
                used[depth[k]] = y + 1
                at[k] = (depth[k], y) if y < tall else None
            spare = [c for c in cells if c not in at]
            at = [a or spare.pop(0) for a in at]
        else:
            rng.shuffle(cells)
            at = cells[:n]
            cells = [(x, y) for y in range(tall) for x in range(wide)]
        now, moved = cost(at), True
        while moved:
            moved = False
            for k in range(n):
                for cell in cells:
                    if cell == at[k]:
                        continue
                    new = at[:]
                    if cell in new:
                        new[new.index(cell)] = at[k]
                    new[k] = cell
                    c = cost(new)
                    if c < now - 1e-9:
                        at, now, moved = new, c, True
        if best is None or now < best[0] - 1e-9:
            best = (now, at)
    xs, ys = sorted({x for x, _ in best[1]}), sorted({y for _, y in best[1]})
    return {b: (xs.index(best[1][k][0]), ys.index(best[1][k][1])) for b, k in where.items()}, len(xs), len(ys)


def draw(title, blocks, arrows):
    """blocks: {id: (label, note)}. arrows: [{id, from, to, label, note}]. An end that is no block is where something comes in or goes out."""
    cell, wide, tall = place(list(blocks), [(a["from"], a["to"]) for a in arrows])
    sheet = Sheet(title)
    sheet.free = True
    ends = {}
    for a in arrows:
        outside = "in" if a["from"] not in blocks else "out" if a["to"] not in blocks else None
        if outside:
            ends.setdefault((a["to"] if outside == "in" else a["from"], outside), []).append(a)
    # Where something comes in or goes out: at the side if nothing is there, otherwise above or below.
    side, taken = {}, set(cell.values())
    joined = {(a["from"], a["to"]) for a in arrows}
    for (b, way), many in ends.items():
        x, y = cell[b]
        if way == "in":
            free = x == 0 and len(many) <= 2
            side[b, way] = "left" if free else "top"
        else:
            free = x == wide - 1 and len(many) <= 2
            side[b, way] = "right" if free else "bottom"
    f = 1.3 if wide <= 4 and tall <= 2 else 1.15 if wide <= 5 and tall <= 2 else 1.0  # Larger words where there is room for them.
    line_, letter = 3.4 * f, 1.42 * f
    grid = lambda v, low: low + STEP * round((v - low) / STEP)
    out_l, out_r = 40 if "left" in side.values() else 14, 40 if "right" in side.values() else 14
    room = RIGHT - LEFT - out_l - out_r
    w = STEP * 2 * int(min(52, max(30, (room - 24 * (wide - 1)) / wide)) / STEP / 2)
    pitch = min(w + 52, (room - w) / max(1, wide - 1)) if wide > 1 else 0
    x0 = LEFT + out_l + w / 2 + (room - w - pitch * (wide - 1)) / 2
    h = STEP * 2 * max(2, int(min(24 if f < 1.2 else 28, (HIGH - LOW) / tall * .42) / STEP / 2))
    up = max(24, 10 + 14 * any(v == "top" and cell[b][1] == 0 for (b, _), v in side.items()))
    down = 14 + 12 * any(v == "bottom" and cell[b][1] == tall - 1 for (b, _), v in side.items())
    high = min(86, (HIGH - LOW - up - down - h) / max(1, tall - 1)) if tall > 1 else 0
    y0 = (HIGH - up + LOW + down) / 2 + high * (tall - 1) / 2
    at = {b: (grid(x0 + pitch * x, LEFT), grid(y0 - high * y, LOW)) for b, (x, y) in cell.items()}

    nx, ny = (RIGHT - LEFT) // STEP + 1, (HIGH - LOW) // STEP + 1
    node = lambda x, y: (round((x - LEFT) / STEP), round((y - LOW) / STEP))
    real = lambda i, j: (LEFT + i * STEP, LOW + j * STEP)
    wall, near = set(), set()
    for b, (x, y) in at.items():
        i, j = node(x, y)
        a, c = round(w / 2 / STEP), round(h / 2 / STEP)
        wall |= {(i + p, j + q) for p in range(-a, a + 1) for q in range(-c, c + 1)}
        near |= {(i + p, j + q) for p in range(-a - 1, a + 2) for q in range(-c - 1, c + 2)}
    for i in range(nx):  # The title block.
        for j in range(ny):
            x, y = real(i, j)
            if x > 246 and y < 34:
                wall.add((i, j))
    ports, pieces, nodes = {}, {}, {}
    for b, (x, y) in at.items():
        i, j = node(x, y)
        a, c = round(w / 2 / STEP), round(h / 2 / STEP)
        ports[b] = {**{(i + a, j + q): ((1, 0), abs(q)) for q in range(-c + 1, c)}, **{(i - a, j + q): ((-1, 0), abs(q)) for q in range(-c + 1, c)},
                    **{(i + p, j + c): ((0, 1), abs(p)) for p in range(-a + 1, a)}, **{(i + p, j - c): ((0, -1), abs(p)) for p in range(-a + 1, a)}}
    boxes = [(x - w / 2, y - h / 2, x + w / 2, y + h / 2) for x, y in at.values()] + [(248, 8, 412, 30)]  # What words must not cover.
    paths, words = {}, []

    def use(path):
        for p, q in zip(path, path[1:]):
            pieces[p, q] = pieces[q, p] = True
            for v in (p, q):
                nodes.setdefault(v, set()).add((abs(q[0] - p[0]), abs(q[1] - p[1])))

    def write(x, y, lines, anchor, part, heavy=None):
        for k, line in enumerate(lines):
            words.append((x, y - line_ * k, line, anchor, part, heavy == k))

    def rect(x, y, lines, anchor):
        long = max(map(len, lines)) * letter + 1
        left = x - long / 2 if anchor == "middle" else x if anchor == "start" else x - long
        return left, y - line_ * (len(lines) - 1) - .8, left + long, y + 2.4 * f

    # First what comes in and goes out, straight to its block.
    for (b, way), many in ends.items():
        (i, j), a, c, s = node(*at[b]), round(w / 2 / STEP), round(h / 2 / STEP), side[b, way]
        for k, arrow in enumerate(many):
            if s in ("left", "right"):
                q = 0 if len(many) == 1 and (b, "in" if way == "out" else "out") else round((len(many) - 1) / 2 - k) * 2 or (2 if k == 0 else -2) if len(many) > 1 else 0
                q = max(-c + 1, min(c - 1, q))
                sign = -1 if s == "left" else 1
                far = [(i + sign * (a + m), j + q) for m in range(9)]
            else:
                lines = wrap(str(arrow["from"] if way == "in" else arrow["to"]), int(26 / f)) + [t for key in ("label", "note") if arrow.get(key) for t in wrap(str(arrow[key]), int(26 / f))]
                sign, tries = 1 if s == "top" else -1, []
                want = round(-a + 1 + (2 * a - 2) * (k + 1) / (len(many) + 1))
                for p in range(-a + 1, a):
                    if (i + p, j + sign * c) not in ports[b]:
                        continue
                    for long in (4, 6, 3, 8):
                        far = [(i + p, j + sign * (c + m)) for m in range(long)]
                        x, y = real(*far[-1])
                        r = rect(x, y + 1.6 + line_ * (len(lines) - 1) if s == "top" else y - 1.2 - 2.4 * f, lines, "middle")
                        hit = sum(max(0, min(r[2], q[2]) - max(r[0], q[0]) + 1.5) * max(0, min(r[3], q[3]) - max(r[1], q[1])) for q in boxes) + 40 * sum(v in wall or v in nodes for v in far[1:])
                        hit = 6 * hit + 30 * sum(q[0] - 1 < real(*v)[0] < q[2] + 1 and q[1] < real(*v)[1] < q[3] for q in boxes[len(at) + 1:] for v in far)
                        tries.append((hit + abs(p - want) + (0 if long == 4 else 1.5) + (300 if r[0] < 12 or r[2] > 408 or r[1] < 12 or r[3] > 285 else 0), p, far))
                far = min(tries)[2]
            path = far[::-1] if way == "in" else far
            use(path)
            ports[b].pop(far[0], None)
            paths[arrow["id"]] = [real(*v) for v in path]
            name = str(arrow["from"] if way == "in" else arrow["to"])
            x, y = real(*far[-1])
            if s in ("left", "right"):
                lines, mid = wrap(name, int(24 / f)), real(*far[len(far) // 2])[0]
                write(mid, y + 1.7 + line_ * (len(lines) - 1), lines, "middle", arrow["id"], None)
                boxes.append(rect(mid, y + 1.7 + line_ * (len(lines) - 1), lines, "middle"))
                if more := [t for key in ("label", "note") if arrow.get(key) for t in wrap(str(arrow[key]), int(24 / f))]:
                    write(mid, y - line_, more, "middle", arrow["id"])
                    boxes.append(rect(mid, y - line_, more, "middle"))
            else:
                top = y + 1.6 + line_ * (len(lines) - 1) if s == "top" else y - 1.2 - 2.4 * f
                write(x, top, lines, "middle", arrow["id"])
                boxes.append(rect(x, top, lines, "middle"))
            wall.update(far[1:])
            wall.add(far[-1])
            a0, b0, a1, b1 = boxes[-1]
            wall |= {(u, v) for u in range(nx) for v in range(ny) if a0 - 1 < real(u, v)[0] < a1 + 1 and b0 - 1 < real(u, v)[1] < b1 + 1}

    def route(a, b):
        loop = cell[b][0] <= cell[a][0]
        heap, best, came, count = [], {}, {}, 0
        for p, (d, off) in ports[a].items():
            q = (p[0] + d[0], p[1] + d[1])
            start = off * .8 + (0 if d == (1, 0) else 14 if d == (-1, 0) else 4 if loop or cell[a][1] != cell[b][1] else 9)
            count += 1
            heapq.heappush(heap, (start, count, p, d, None))
        goal = {p: ((-d[0], -d[1]), off * .8 + (0 if d == (-1, 0) else 14 if d == (1, 0) else 4 if loop or cell[a][1] != cell[b][1] else 9)) for p, (d, off) in ports[b].items()}
        final = None
        while heap:
            c, _, p, d, old = heapq.heappop(heap)
            if (p, d) in best:
                continue
            best[p, d], came[p, d] = c, old
            if p == "end":
                final = old
                break
            if p in goal and old is not None:
                if goal[p][0] == d:
                    count += 1
                    heapq.heappush(heap, (c + goal[p][1], count, "end", d, (p, d)))
                continue
            for e in ((1, 0), (-1, 0), (0, 1), (0, -1)):
                if e == (-d[0], -d[1]) or (old is None and e != d):
                    continue
                q = (p[0] + e[0], p[1] + e[1])
                if not (0 <= q[0] < nx and 0 <= q[1] < ny) or (q in wall and q not in goal) or (p, q) in pieces:
                    continue
                more = 1 + (7 if e != d else 0)
                if q in nodes and q not in goal:
                    if (abs(e[0]), abs(e[1])) in nodes[q]:
                        continue  # Never on top of another arrow.
                    more += 12
                if q in near and q not in goal:
                    more += .8
                more += .7 * sum((q[0] + s * e[1], q[1] + s * e[0]) in nodes for s in (1, -1))
                if e != d and p in nodes:
                    more += 30  # No corner where another arrow passes.
                count += 1
                heapq.heappush(heap, (c + more, count, q, e, (p, d)))
        if final is None:
            return None
        path = []
        while final:
            path.append(final[0])
            final = came[final]
        return path[::-1]
    inner = [a for a in arrows if a["from"] in blocks and a["to"] in blocks and a["from"] != a["to"]]
    inner.sort(key=lambda a: abs(cell[a["to"]][0] - cell[a["from"]][0]) + 1.5 * abs(cell[a["to"]][1] - cell[a["from"]][1]) + 3 * (cell[a["to"]][0] < cell[a["from"]][0]))
    for a in inner:
        path = route(a["from"], a["to"])
        if path is None:  # A sheet that is too full. A straight line is better than none.
            (x, y), (u, v) = at[a["from"]], at[a["to"]]
            paths[a["id"]] = [(x, y - h / 2), (x, v), (u - w / 2 if u > x else u + w / 2, v)]
            continue
        ports[a["from"]].pop(path[0], None)
        ports[a["to"]].pop(path[-1], None)
        use(path)
        paths[a["id"]] = [real(*p) for p in path]

    # Words on the arrows, where they cover nothing.
    legs = {k: [(p[n], p[n + 1]) for n in range(len(p) - 1)] for k, p in paths.items()}
    for k, p in paths.items():
        paths[k] = [q for n, q in enumerate(p) if n in (0, len(p) - 1) or (p[n - 1][0] != p[n + 1][0] and p[n - 1][1] != p[n + 1][1])]
    dots = {v for many in legs.values() for leg in many for v in leg}

    def covered(r, mine):
        a0, b0, a1, b1 = r
        bad = sum(max(0, min(a1, c1) - max(a0, c0)) * max(0, min(b1, d1) - max(b0, d0)) for c0, d0, c1, d1 in boxes)
        bad += 9 * sum(a0 < x < a1 and b0 < y < b1 for x, y in dots)
        return bad + (500 if a0 < 12 or a1 > 408 or b0 < 12 or b1 > 285 else 0)
    for a in inner:
        text = [str(a[k]) for k in ("label", "note") if a.get(k)]
        if not text:
            continue
        p, tries = paths[a["id"]], []
        for n in range(len(p) - 1):
            (x, y), (u, v) = p[n], p[n + 1]
            long = abs(u - x) + abs(v - y)
            for share in (.5, .3, .7):
                mx, my = x + (u - x) * share, y + (v - y) * share
                for letters in (30, 18, 12):
                    lines = [t for part in text for t in wrap(part, letters)]
                    away = 3 * abs(share - .5) + .12 * abs(n + .5 - (len(p) - 1) / 2) + .6 * (len(lines) - len(text))
                    if y == v:
                        fits = max(0, max(map(len, lines)) * letter - long)
                        tries += [(away + fits, mx, my + 1.6 + line_ * (len(lines) - 1), lines, "middle"), (away + fits + .5, mx, my - 1.2 - 2.4 * f, lines, "middle")]
                    else:
                        tries += [(away + 1.5, mx + 1.6, my + 1.7 * (len(lines) - 1) * f - .6, lines, "start"), (away + 1.7, mx - 1.6, my + 1.7 * (len(lines) - 1) * f - .6, lines, "end")]
        _, x, y, lines, anchor = min(tries, key=lambda t: t[0] + covered(rect(*t[1:]), a["id"]))
        write(x, y, lines, anchor, a["id"])
        boxes.append(rect(x, y, lines, anchor))

    for a in arrows:
        if a["id"] not in paths:
            continue
        p = paths[a["id"]]
        half = ((p[-2][0] + p[-1][0]) / 2, (p[-2][1] + p[-1][1]) / 2)
        sheet.poly([*p[:-1], half], "thin" if a.get("signal") else "pipe", closed=False, part=a["id"])
        sheet.arrow(*half, *p[-1], "thin" if a.get("signal") else "pipe", part=a["id"])
    for b, (x, y) in at.items():
        label, note = blocks[b]
        sheet.poly([(x - w / 2, y - h / 2), (x + w / 2, y - h / 2), (x + w / 2, y + h / 2), (x - w / 2, y + h / 2)], fill="paper", part=b)
        fits = max(3, int((h - 1) / (3.6 * f)))
        head = wrap(label, max(9, int((w - 1) / (2.06 * f))))[:3]
        text = [(t, True) for t in head] + [(t, False) for line in str(note or "").split("\n") if line for t in wrap(line, max(10, int((w - 1) / (1.36 * f))))][:max(0, fits - len(head))]
        for k, (line, heavy) in enumerate(text):
            sheet.text(x, y + ((len(text) - 1) * 1.75 - .8 - 3.5 * k) * f, line, (2.4 if heavy else 1.9) * f, "middle", bold=heavy, part=b)
    for x, y, line, anchor, part, _ in words:
        sheet.text(x, y, line, 2 * f, anchor, part=part)
    return sheet
