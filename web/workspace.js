// The design side of the screen: drawings, the simulation, results, calculations, the values that can be changed, and downloads.
import { el } from "./app.js";
import { assumptions, checks, draw, show, snap, steps, tiles } from "./views.js";

const TABS = [["drawing", "Design"], ["model", "Simulation"], ["balance", "Balances"], ["equipment", "Equipment"], ["results", "Results"], ["steps", "Calculations"]];
const WHERE = { sheet: "drawing", sketch: "drawing", mesh: "model", plot: "model", heatmap: "model", step: "steps", table: "steps" };
const home = (s) => s.tab ?? WHERE[s.kind];  // A table can say where it belongs.

// The programs that simulate. The others are libraries of material and fluid data, or make shapes.
const PIPING_LISTS = ["Line list", "Instrument list", "Relief valves", "Safety trips"];
const SIMULATES = ["CalculiX", "OpenFOAM", "ngspice", "EPANET", "Cantera", "DWSIM"];

export function workspace(root, { change, back, save, project, say }) {
  let versions = [], at = -1, tab = "drawing", locked = false, fields = [];
  const now = () => versions[at], of = (kind, v = now()) => v.show.filter((s) => s.kind === kind);
  const title = el("h2"), chips = el("p", { className: "chips" }), verdict = el("button", { type: "button", className: "verdict", onclick: () => choose("results") }), tabs = el("div", { className: "tabs", role: "tablist" });
  const older = el("button", { type: "button", className: "round", textContent: "←", ariaLabel: "Earlier version", onclick: () => step(-1) }), newer = el("button", { type: "button", className: "round", textContent: "→", ariaLabel: "Later version", onclick: () => step(1) }), which = el("span");
  const menu = el("details", { className: "menu" }, el("summary", { textContent: "Download" }), el("div")), main = el("div", { className: "stage" }), side = el("form", { className: "inputs", ariaLabel: "Values you can change" }), said = el("p", { className: "said", role: "status", hidden: true }), effect = el("div", { className: "effect", role: "status", hidden: true });
  root.append(el("header", {}, el("div", {}, title, chips), el("nav", {}, el("div", { className: "versions" }, older, which, newer), menu)), el("div", { className: "bar" }, tabs, verdict), effect, el("div", { className: "split" }, main, side), said);
  side.addEventListener("submit", (e) => e.preventDefault());
  document.addEventListener("click", (e) => { if (!menu.contains(e.target)) menu.open = false; });

  async function step(by) {
    const to = at + by;
    if (locked || !versions[to] || !await back(versions[to].version)) return;
    at = to;
    effect.hidden = true;
    paint();
  }
  function choose(name) { tab = name; paint(); main.scrollTop = 0; }

  /** where is given when UEI only guessed which value is behind a size, so that the guess can be checked. */
  async function set(key, value, field, where, what) {
    const input = now().inputs.find((i) => i.key === key), from = now().version;
    if (!input || String(input.value) === String(value)) return;
    said.hidden = true;
    root.classList.add("waiting");
    field?.classList.add("asked");
    const began = Date.now(), clock = el("span"), tick = () => { const s = Math.round((Date.now() - began) / 1000); clock.textContent = s > 3 ? ` ${s} s` : ""; }, timer = setInterval(tick, 1000);
    effect.replaceChildren(el("div", {}, el("p", {}, el("strong", { textContent: `${input.name}: ${show(input.value)} → ${show(value)} ${input.unit}`.trim() })), el("p", {}, "Redrawing and simulating again", clock)));
    effect.hidden = false;
    const refused = await change({ [key]: value });
    clearInterval(timer);
    root.classList.remove("waiting");
    if (refused) { effect.hidden = true; inputs(); said.textContent = refused; said.hidden = false; return; }
    if (where && now().version !== from && !of("sheet").some((s) => s.items.some((i) => i.i === key && i.n !== undefined))) {
      await step(-1);
      said.textContent = `That size does not come from "${input.name}", so I put it back. Ask UEI to change it instead.`;
      said.hidden = false;
      if (what) pick({ ...what, item: { ...what.item, i: undefined, o: undefined } }, value);
    }
  }
  function field(input, now_, where = "") {
    const id = `in-${input.key}-${now_ ? "now" : "side"}`;
    let box;
    if (input.choices) { box = el("select", { id }, ...input.choices.map((c) => el("option", { value: c, textContent: show(c), selected: String(c) === String(input.value) }))); }
    else {
      box = el("input", { id, value: typeof input.value === "number" ? Number(input.value.toPrecision(7)) : input.value, type: typeof input.value === "number" ? "number" : "text", step: "any" });
      if (input.low !== null) box.min = input.low;
      if (input.high !== null) box.max = input.high;
    }
    box.disabled = locked;
    const row = el("label", { className: String(input.value) !== String(input.first) ? "field changed" : "field", htmlFor: id }, el("span", { textContent: input.name }), el("div", {}, box, input.unit ? el("i", { textContent: input.unit }) : null));
    if (typeof input.value === "number" && !input.choices && input.low !== null && input.high !== null) row.title = `From ${show(input.low)} to ${show(input.high)} ${input.unit}`.trim();
    box.addEventListener("change", () => {
      const v = box.type === "number" ? box.valueAsNumber : typeof input.choices?.[0] === "number" ? Number(box.value) : box.value.trim();
      if (v === "" || Number.isNaN(v)) { inputs(); return; }
      if (typeof v === "number" && !input.choices && ((input.low !== null && v < input.low) || (input.high !== null && v > input.high))) { inputs(); said.textContent = `${input.name} must be between ${show(input.low ?? -Infinity)} and ${show(input.high ?? Infinity)} ${input.unit}.`; said.hidden = false; return; }
      closeSpot();
      set(input.key, v, row, where);
    });
    return row;
  }
  function inputs() {
    const groups = Map.groupBy ? Map.groupBy(now().inputs, (i) => i.group) : now().inputs.reduce((m, i) => m.set(i.group, [...(m.get(i.group) ?? []), i]), new Map());
    side.replaceChildren(el("h3", { textContent: "Change the design" }), ...(now().inputs.length ? [...groups].map(([name, list]) => el("fieldset", {}, el("legend", { textContent: name }), ...list.map((i) => field(i)))) : [el("p", { textContent: "Type in the chat what to change, or click it on the drawing." })]));
  }

  // Changing the design right on the drawing or the 3D model.
  let spot = null;
  const closeSpot = () => { spot?.remove(); spot = null; };
  const inputOf = (key) => now().inputs.find((i) => i.key === key);
  /** Open a small box beside what was clicked: the value behind it when there is one, and always a line to say what to change. */
  function pick(what, wish) {
    if (locked) return;
    closeSpot();
    const { item, where, name } = what, frame = main.getBoundingClientRect(), box = what.element?.getBoundingClientRect() ?? { left: what.x, bottom: what.y, width: 0, top: what.y };
    // A part brings the values that carry its name, such as the baffle cut for the baffles.
    const stem = item.i || item.n !== undefined ? "" : (item.part ?? "").toLowerCase().replace(/s$/, ""), kin = item.i || item.n !== undefined ? [] : [...new Set([...(what.links ?? []), ...(stem.length > 2 ? now().inputs.filter((i) => i.name.toLowerCase().includes(stem) || (stem.startsWith("load") && /load/i.test(i.group))).map((i) => i.key) : [])])].slice(0, 4);
    const known = (item.i ? [item.i] : item.o ?? kin).map(inputOf).filter(Boolean), loose = !known.length && item.n !== undefined;
    const ask = (words) => { closeSpot(); say(words, where); };
    const mm = { mm: 1, cm: 10, m: 1000, in: 25.4, ft: 304.8 };
    const parts = known.map((input) => {
      if (wish === undefined) return field(input, true, item.g ? where : "");
      const value = snap(wish * (mm[item.un] ?? 1) / (mm[input.unit] ?? mm[item.un] ?? 1), input, wish);
      return el("button", { type: "button", className: "choice", textContent: `${input.name}: ${show(value)} ${input.unit}`.trim(), onclick: () => { closeSpot(); set(input.key, value); } });
    });
    if (item.o && known.length) parts.unshift(el("p", { textContent: "Several values have this size. Which one?" }));
    if (loose) {
      const number = el("input", { type: "number", step: "any", min: 0, value: wish ?? item.n, ariaLabel: "New size" });
      const go = () => { if (number.valueAsNumber > 0 && number.valueAsNumber !== item.n) ask(`Change the size ${item.s} to ${show(number.valueAsNumber)} ${item.un}.`); };
      parts.push(el("form", { className: "row", onsubmit: (e) => { e.preventDefault(); go(); } }, number, el("i", { textContent: item.un }), el("button", { textContent: "Change" })), el("p", { textContent: "UEI worked this size out, so its AI makes the change." }));
    }
    const words = el("textarea", { rows: 2, placeholder: item.part === "hole" ? "For example: move this hole 10 mm up" : "Say what to change here", ariaLabel: "Say what to change here" }), send = el("button", { textContent: "Ask UEI" });
    const free = el("form", { className: "free", onsubmit: (e) => { e.preventDefault(); if (words.value.trim()) ask(words.value.trim()); } }, words, send);
    words.addEventListener("keydown", (e) => { if (e.key === "Enter" && !e.shiftKey) { e.preventDefault(); free.requestSubmit(); } });
    spot = el("div", { className: "spot", tabIndex: -1, role: "dialog", ariaLabel: `Change ${name}` }, known.length === 1 ? "" : el("b", { textContent: name }), ...parts, free);
    main.append(spot);
    spot.style.left = `${Math.min(main.clientWidth - spot.offsetWidth - 8, Math.max(8, box.left - frame.left + main.scrollLeft + box.width / 2 - spot.offsetWidth / 2))}px`;
    const below = box.bottom - frame.top + main.scrollTop + 8, above = box.top - frame.top + main.scrollTop - spot.offsetHeight - 8, seen = frame.top + main.clientHeight - 6;
    spot.style.top = `${box.bottom + 8 + spot.offsetHeight > Math.min(seen, innerHeight) && above > main.scrollTop ? above : below}px`;
    const control = spot.querySelector("input,select,textarea");
    control.focus({ preventScroll: true });
    if (control.type !== "textarea") control.select?.();
    spot.addEventListener("keydown", (e) => { if (e.key === "Escape") closeSpot(); if (e.key === "Enter" && control.closest(".field") && e.target === control) control.blur(); });
    spot.addEventListener("focusout", () => setTimeout(() => { if (spot && !spot.contains(document.activeElement)) closeSpot(); }, 80));
  }
  const hand = {
    input: inputOf, locked: () => locked, pick,
    drag(what, value) {
      const input = what.item.i && inputOf(what.item.i);
      if (input) set(input.key, value, null, what.item.g ? what.where : "", what); else pick(what, value);
    },
  };

  // After every change: what is different now, everywhere, and a way back.
  function effects(e, by) {
    effect.replaceChildren();
    effect.hidden = !e;
    if (!e) return;
    const line = (c) => el("span", {}, `${c.name} `, el("s", { textContent: show(c.from) }), " ", el("b", { textContent: `${show(c.to)} ${c.unit}`.trim() }));
    const seen = TABS.filter(([n]) => n === "results" || now().show.some((s) => home(s) === n)).map(([, label]) => label.toLowerCase());
    effect.append(el("div", {}, el("p", {}, e.changed.length ? el("strong", { textContent: by === "you" ? "You changed" : "UEI changed" }) : el("strong", { textContent: "UEI changed the design" }), ...e.changed.slice(0, 4).map(line)),
      el("p", {}, `Worked out again: ${seen.join(", ")} and downloads.`, ...e.results.slice(0, 4).map(line)),
      e.failed.length ? el("p", { className: "bad", textContent: `Fails now: ${e.failed.join(", ")}` }) : null),
      el("button", { type: "button", textContent: "Undo", onclick: () => step(-1) }), el("button", { type: "button", className: "gone", textContent: "×", ariaLabel: "Close", onclick: () => { effect.hidden = true; } }));
  }

  function downloads() {
    const v = now(), run = (label, note, act) => el("button", { type: "button", onclick: async (e) => { const b = e.currentTarget; b.disabled = true; try { await act(); } catch (error) { console.error(error); said.textContent = "That file could not be made. Please try again."; said.hidden = false; } b.disabled = false; menu.open = false; } }, el("b", { textContent: label }), el("span", { textContent: note }));
    const about = () => ({ title: v.title, version: v.version, fields, ...project() });
    const piping = of("sheet").filter((s) => /P&ID/.test(s.title)), flows = of("sheet").filter((s) => /flow diagram/i.test(s.title)), pdf = (...which) => async () => (await import("./report.js")).drawings(v, about(), ...which);
    menu.lastChild.replaceChildren(
      run("Report", "PDF with results, checks and drawings", async () => (await import("./report.js")).report(v, about())),
      ...(piping.length ? [run("P&ID", `PDF, A3, ${piping.length} sheets with the line, instrument and safety lists`, pdf("PID", piping, of("table").filter((t) => PIPING_LISTS.includes(t.title))))] : []),
      ...(piping.length && flows.length ? [run("Flow diagram", "PDF, A3", pdf("flow_diagram", flows))] : []),
      ...(of("sheet").length ? [run(piping.length ? "All drawings" : "Drawings", "PDF, A3", pdf("drawings"))] : []),
      ...v.files.map((f) => run(f.name, /_DXF\.zip$/.test(f.name) ? "Drawings for CAD programs" : { dxf: "Drawing for CAD programs", inp: "CalculiX input", cir: "ngspice circuit", zip: "OpenFOAM case" }[f.name.split(".").pop()] ?? "File", () => save(f))),
      run("Results table", "CSV for Excel", () => {
        const cell = (c) => (typeof c === "string" && /[",\n]/.test(c) ? `"${c.replaceAll('"', '""')}"` : c), lines = [["Inputs"], ...v.inputs.map((i) => [i.name, i.value, i.unit]), [], ["Results"], ...of("result").map((r) => [r.name, r.value, r.unit]), ...of("table").flatMap((t) => [[], [t.title], t.columns, ...t.rows])];
        save({ name: `${v.title.replace(/[^\p{L}\p{N}]+/gu, "_")}.csv`, data: btoa(String.fromCharCode(...new TextEncoder().encode(`\ufeff${lines.map((l) => l.map(cell).join(",")).join("\n")}`))) });
      }));
  }

  // Says plainly which software simulated this, and gives its own file, so that an engineer can open it there.
  function simulated(v) {
    const ran = v.used.filter((u) => SIMULATES.includes(u.name)).map((u) => `${u.name} ${u.version}`.trim());
    const own = v.files.filter((f) => /\.(inp|cir|net|zip|dwxmz)$/i.test(f.name) && !/_DXF\.zip$/.test(f.name));
    return el("div", { className: `ran${ran.length ? "" : " own"}` },
      el("p", {}, ran.length ? "UEI ran " : "Simulated with UEI's own calculation. ", ran.length ? el("b", { textContent: ran.join(" and ") }) : "", ran.length ? " for this design. It runs again each time you change a value." : "No separate simulation software was used."),
      ...(ran.length ? own.map((f) => el("button", { type: "button", textContent: f.name, title: "Download the file the software used", onclick: () => save(f) })) : []));
  }

  // Several drawings or tables under each other get a row of names to jump with.
  function pages(items) {
    const drawn = items.map((i) => draw(i, hand)), names = items.map((i) => i.title.split(", ").at(i.kind === "sheet" ? -1 : 0).replace(/^./, (c) => c.toUpperCase()));
    if (items.length < 3) return drawn;
    return [el("div", { className: "jump" }, ...names.map((n, k) => el("button", { type: "button", textContent: n, onclick: () => drawn[k].scrollIntoView({ behavior: "smooth", block: "start" }) }))), ...drawn];
  }

  function paint() {
    const v = now(), before = versions[at - 1], items = v.show.filter((s) => home(s) === tab), list = of("check"), failed = list.filter((c) => !c.passed).length;
    closeSpot();
    title.textContent = v.title;
    chips.replaceChildren(...fields.map((f) => el("b", { textContent: f })), ...v.used.map((u) => el("span", { textContent: `${u.name} ${u.version}`.trim() })));
    which.textContent = `Version ${v.version}`;
    which.title = v.change;
    older.disabled = at <= 0; newer.disabled = at >= versions.length - 1;
    verdict.className = `verdict${failed || !list.length ? " bad" : ""}`;
    verdict.textContent = failed ? `${failed} of ${list.length} checks failed` : list.length ? (list.length > 1 ? `All ${list.length} checks passed` : "The check passed") : "Not checked";
    const has = (name) => name === "results" || v.show.some((s) => home(s) === name);
    if (!has(tab)) { tab = TABS.find(([n]) => has(n))[0]; return paint(); }
    tabs.replaceChildren(...TABS.filter(([n]) => has(n)).map(([n, label]) => el("button", { type: "button", role: "tab", ariaSelected: String(n === tab), textContent: label, onclick: () => choose(n) })));
    const chosen = tabs.querySelector("[aria-selected=true]");
    tabs.scrollLeft = chosen.offsetLeft - tabs.offsetLeft - (tabs.clientWidth - chosen.offsetWidth) / 2;
    const old = Object.fromEntries((before ? of("result", before) : []).map((r) => [r.name, r.value]));
    main.replaceChildren(...(tab === "results" ? [tiles(of("result"), old), list.length ? checks(list) : "", ...items.map((i) => draw(i))] : tab === "steps" ? [of("step").length ? steps(of("step")) : "", ...items.filter((s) => s.kind === "table").map((t) => draw(t)), of("assume").length ? assumptions(of("assume")) : "", el("details", { className: "code" }, el("summary", { textContent: "See what the AI wrote" }), el("pre", { textContent: v.code }))] : [tab === "model" ? simulated(v) : "", ...pages(items)]));
    inputs();
    downloads();
  }

  return {
    show(design) {
      versions = [...versions.filter((v) => v.version < design.version), design];
      at = versions.length - 1;
      document.body.classList.add("designed");
      said.hidden = true;
      const top = main.scrollTop;
      paint();
      effects(design.effect, design.by);
      main.scrollTop = top;
    },
    fields(list) { fields = list; if (now()) paint(); },
    lock(on) { locked = on; for (const box of side.querySelectorAll("input,select")) box.disabled = on; },
    title: () => now()?.title, version: () => now()?.version, fresh() { versions = []; at = -1; }, clear() { versions = []; at = -1; fields = []; tab = "drawing"; effect.hidden = true; root.classList.remove("waiting"); },
    resize() { if (now()) paint(); },
  };
}
