// The design side of the screen: drawings, the simulation, results, calculations, the values that can be changed, and downloads.
import { el } from "./app.js";
import { assumptions, checks, draw, show, steps, tiles } from "./views.js";

const TABS = [["drawing", "Design"], ["model", "Simulation"], ["results", "Results"], ["steps", "Calculations"]];
const WHERE = { sheet: "drawing", sketch: "drawing", mesh: "model", plot: "model", heatmap: "model", step: "steps", table: "steps" };

// The programs that simulate. The others are libraries of material and fluid data, or make shapes.
const SIMULATES = ["CalculiX", "OpenFOAM", "ngspice", "EPANET", "Cantera", "DWSIM"];

export function workspace(root, { change, back, save, project }) {
  let versions = [], at = -1, tab = "drawing", locked = false, fields = [];
  const now = () => versions[at], of = (kind, v = now()) => v.show.filter((s) => s.kind === kind);
  const title = el("h2"), chips = el("p", { className: "chips" }), verdict = el("button", { type: "button", className: "verdict", onclick: () => choose("results") }), tabs = el("div", { className: "tabs", role: "tablist" });
  const older = el("button", { type: "button", className: "round", textContent: "←", ariaLabel: "Earlier version", onclick: () => step(-1) }), newer = el("button", { type: "button", className: "round", textContent: "→", ariaLabel: "Later version", onclick: () => step(1) }), which = el("span");
  const menu = el("details", { className: "menu" }, el("summary", { textContent: "Download" }), el("div")), main = el("div", { className: "stage" }), side = el("form", { className: "inputs", ariaLabel: "Values you can change" }), said = el("p", { className: "said", role: "status", hidden: true });
  root.append(el("header", {}, el("div", {}, title, chips), el("nav", {}, el("div", { className: "versions" }, older, which, newer), menu)), el("div", { className: "bar" }, tabs, verdict), el("div", { className: "split" }, main, side), said);
  side.addEventListener("submit", (e) => e.preventDefault());
  document.addEventListener("click", (e) => { if (!menu.contains(e.target)) menu.open = false; });

  async function step(by) {
    const to = at + by;
    if (locked || !versions[to] || !await back(versions[to].version)) return;
    at = to;
    paint();
  }
  function choose(name) { tab = name; paint(); main.scrollTop = 0; }

  async function set(key, value, field) {
    const input = now().inputs.find((i) => i.key === key);
    if (!input || String(input.value) === String(value)) return;
    said.hidden = true;
    root.classList.add("waiting");
    field?.classList.add("asked");
    const refused = await change({ [key]: value });
    root.classList.remove("waiting");
    if (refused) { inputs(); said.textContent = refused; said.hidden = false; }
  }
  function field(input, now_) {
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
      set(input.key, v, row);
    });
    return row;
  }
  function inputs() {
    const groups = Map.groupBy ? Map.groupBy(now().inputs, (i) => i.group) : now().inputs.reduce((m, i) => m.set(i.group, [...(m.get(i.group) ?? []), i]), new Map());
    side.replaceChildren(el("h3", { textContent: "Change the design" }), ...(now().inputs.length ? [...groups].map(([name, list]) => el("fieldset", {}, el("legend", { textContent: name }), ...list.map((i) => field(i)))) : [el("p", { textContent: "Ask UEI in the chat to change this design." })]));
  }

  // Changing a value right on the drawing.
  let spot = null;
  const closeSpot = () => { spot?.remove(); spot = null; };
  function editHere(key, element) {
    const input = now().inputs.find((i) => i.key === key);
    if (!input || locked) return;
    closeSpot();
    const box = element.getBoundingClientRect(), frame = main.getBoundingClientRect();
    spot = el("div", { className: "spot" }, field(input, true));
    main.append(spot);
    spot.style.left = `${Math.min(main.clientWidth - spot.offsetWidth - 8, Math.max(8, box.left - frame.left + main.scrollLeft + box.width / 2 - spot.offsetWidth / 2))}px`;
    spot.style.top = `${box.bottom - frame.top + main.scrollTop + 8}px`;
    const control = spot.querySelector("input,select");
    control.focus();
    control.select?.();
    spot.addEventListener("keydown", (e) => { if (e.key === "Escape") closeSpot(); if (e.key === "Enter") control.blur(); });
    spot.addEventListener("focusout", () => setTimeout(() => { if (spot && !spot.contains(document.activeElement)) closeSpot(); }, 80));
  }

  function downloads() {
    const v = now(), run = (label, note, act) => el("button", { type: "button", onclick: async (e) => { const b = e.currentTarget; b.disabled = true; try { await act(); } catch (error) { console.error(error); said.textContent = "That file could not be made. Please try again."; said.hidden = false; } b.disabled = false; menu.open = false; } }, el("b", { textContent: label }), el("span", { textContent: note }));
    const about = () => ({ title: v.title, version: v.version, fields, ...project() });
    menu.lastChild.replaceChildren(
      run("Report", "PDF with results, checks and drawings", async () => (await import("./report.js")).report(v, about())),
      ...(of("sheet").length ? [run("Drawings", "PDF, A3", async () => (await import("./report.js")).drawings(v, about()))] : []),
      ...v.files.map((f) => run(f.name, { dxf: "Drawing for CAD programs", inp: "CalculiX input", cir: "ngspice circuit", zip: "OpenFOAM case" }[f.name.split(".").pop()] ?? "File", () => save(f))),
      run("Results table", "CSV for Excel", () => {
        const cell = (c) => (typeof c === "string" && /[",\n]/.test(c) ? `"${c.replaceAll('"', '""')}"` : c), lines = [["Inputs"], ...v.inputs.map((i) => [i.name, i.value, i.unit]), [], ["Results"], ...of("result").map((r) => [r.name, r.value, r.unit]), ...of("table").flatMap((t) => [[], [t.title], t.columns, ...t.rows])];
        save({ name: `${v.title.replace(/[^\p{L}\p{N}]+/gu, "_")}.csv`, data: btoa(String.fromCharCode(...new TextEncoder().encode(`\ufeff${lines.map((l) => l.map(cell).join(",")).join("\n")}`))) });
      }));
  }

  // Says plainly which software simulated this, and gives its own file, so that an engineer can open it there.
  function simulated(v) {
    const ran = v.used.filter((u) => SIMULATES.includes(u.name)).map((u) => `${u.name} ${u.version}`.trim());
    const own = v.files.filter((f) => /\.(inp|cir|net|zip|dwxmz)$/i.test(f.name));
    return el("div", { className: `ran${ran.length ? "" : " own"}` },
      el("p", {}, ran.length ? "UEI ran " : "Simulated with UEI's own calculation. ", ran.length ? el("b", { textContent: ran.join(" and ") }) : "", ran.length ? " for this design. It runs again each time you change a value." : "No separate simulation software was used."),
      ...(ran.length ? own.map((f) => el("button", { type: "button", textContent: f.name, title: "Download the file the software used", onclick: () => save(f) })) : []));
  }

  function paint() {
    const v = now(), before = versions[at - 1], items = v.show.filter((s) => WHERE[s.kind] === tab), list = of("check"), failed = list.filter((c) => !c.passed).length;
    closeSpot();
    title.textContent = v.title;
    chips.replaceChildren(...fields.map((f) => el("b", { textContent: f })), ...v.used.map((u) => el("span", { textContent: `${u.name} ${u.version}`.trim() })));
    which.textContent = `Version ${v.version}`;
    which.title = v.change;
    older.disabled = at <= 0; newer.disabled = at >= versions.length - 1;
    verdict.className = `verdict${failed || !list.length ? " bad" : ""}`;
    verdict.textContent = failed ? `${failed} of ${list.length} checks failed` : list.length ? (list.length > 1 ? `All ${list.length} checks passed` : "The check passed") : "Not checked";
    const has = (name) => name === "results" || v.show.some((s) => WHERE[s.kind] === name);
    if (!has(tab)) { tab = TABS.find(([n]) => has(n))[0]; return paint(); }
    tabs.replaceChildren(...TABS.filter(([n]) => has(n)).map(([n, label]) => el("button", { type: "button", role: "tab", ariaSelected: String(n === tab), textContent: label, onclick: () => choose(n) })));
    const old = Object.fromEntries((before ? of("result", before) : []).map((r) => [r.name, r.value]));
    main.replaceChildren(...(tab === "results" ? [tiles(of("result"), old), list.length ? checks(list) : "", ...items.map((i) => draw(i))] : tab === "steps" ? [of("step").length ? steps(of("step")) : "", ...of("table").map((t) => draw(t)), of("assume").length ? assumptions(of("assume")) : "", el("details", { className: "code" }, el("summary", { textContent: "See what the AI wrote" }), el("pre", { textContent: v.code }))] : [tab === "model" ? simulated(v) : "", ...items.map((i) => draw(i, editHere))]));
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
      main.scrollTop = top;
    },
    fields(list) { fields = list; if (now()) paint(); },
    lock(on) { locked = on; for (const box of side.querySelectorAll("input,select")) box.disabled = on; },
    title: () => now()?.title, version: () => now()?.version, fresh() { versions = []; at = -1; }, clear() { versions = []; at = -1; fields = []; tab = "drawing"; root.classList.remove("waiting"); },
    resize() { if (now()) paint(); },
  };
}
