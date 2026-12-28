import { backdrop } from "./backdrop.js";
import { output } from "./views.js";
import { words } from "./words.js";
import { workspace } from "./workspace.js";

const $ = (id) => document.getElementById(id);
export const el = (tag, props = {}, ...children) => { const node = Object.assign(document.createElement(tag), props); node.append(...children.filter((c) => c !== null && c !== undefined && c !== false)); return node; };
const wait = (ms) => new Promise((done) => setTimeout(done, ms));
const speed = backdrop($("field")), body = document.body;
let chat = null, busy = null, ready = false, project = null;

// ---------- Talking to the server ----------

async function call(path, data) {
  let reply;
  try { reply = await fetch(path, data === undefined ? {} : { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(data) }); }
  catch { throw new Error("The connection to UEI was lost. Check your internet and try again."); }
  const given = await reply.json().catch(() => null);
  if (!reply.ok || !given) throw Object.assign(new Error(given?.error ?? "UEI did not answer. Please try again."), { status: reply.status });
  return given;
}
/** Start one piece of work and pass on what happens until it ends. */
async function follow(path, data, job, handle, live) {
  let given;
  try { given = await call(path, chat ? { ...data, chat } : data); }
  catch (error) {
    if (error.status !== 404 || !project?.saved) throw error;
    // The server has forgotten this chat, which happens after a long pause. The browser kept a copy.
    chat = null;
    await reopen(project.saved, job);
    given = await call(path, { ...data, chat, version: 1 });
  }
  const id = chat = given.chat;
  for (let seen = 0, misses = 0, working = true; working;) {
    await wait(job.quick ? 250 : 500);
    if (busy !== job) { fetch(`api/stop?id=${id}`, { method: "POST" }).catch(() => {}); throw Object.assign(new Error(), { left: true }); }
    if (job.stopping === true) { job.stopping = "sent"; fetch(`api/stop?id=${id}`, { method: "POST" }).catch(() => {}); }
    let now;
    try { now = await call(`api/chat?id=${id}&from=${seen}`); misses = 0; } catch (error) { if (error.status || ++misses > 8) throw error; continue; }
    if (busy !== job) continue;
    seen += now.events.length;
    for (const e of now.events) handle[e.kind]?.(e);
    live?.(now);
    working = now.busy || now.events.length > 0;
  }
}
async function reopen(saved, job) {
  let failed = "";
  await follow("api/open", { saved }, job, { design: (e) => { e.version = 1; work.fresh(); work.show(e); }, refused: (e) => { failed = e.text; } });
  if (failed) throw new Error(failed);
}

// ---------- Projects kept in this browser ----------

const shelf = {
  all() { try { return JSON.parse(localStorage.getItem("uei.projects")) ?? []; } catch { return []; } },
  put(list) { for (let n = Math.min(12, list.length); n >= 0; n--) try { return localStorage.setItem("uei.projects", JSON.stringify(list.slice(0, n))); } catch { /* Full: keep fewer. */ } },
};
async function keep() {
  if (!chat || !project) return;
  try { project.saved = await call(`api/save?id=${chat}`); } catch { return; }
  project.title = work.title() ?? project.title;
  project.when = Date.now();
  shelf.put([project, ...shelf.all().filter((p) => p.id !== project.id)]);
}
function shelves() {
  const list = shelf.all();
  $("recent").hidden = !list.length;
  $("recent").replaceChildren(el("h2", { textContent: "Your designs" }), el("ul", {}, ...list.map((p) => el("li", {},
    el("button", { type: "button", textContent: p.title, onclick: () => open(p) }),
    el("button", { type: "button", className: "gone", textContent: "×", ariaLabel: `Remove ${p.title}`, onclick: () => { shelf.put(shelf.all().filter((o) => o.id !== p.id)); shelves(); } })))));
}
async function open(p) {
  if (busy) return;
  fresh();
  project = p;
  $("ask").placeholder = "Change it or ask why";
  body.classList.add("talking");
  const job = busy = { quick: true, stopping: false };
  setBusy(true);
  let turns = [];
  try { turns = JSON.parse(p.saved.body).turns; } catch { /* The server will explain. */ }
  for (const t of turns) $("talk").append(el("article", {}, el("div", { className: "ask", textContent: t.ask }), el("div", { className: "answer" }, el("div", { className: "words" }, words(t.answer || "This answer was not finished.")))));
  const status = el("p", { className: "status", textContent: "Opening the design" });
  $("talk").append(status);
  try { await reopen(p.saved, job); } catch (error) { if (error.left) return; $("talk").append(el("p", { className: "note bad", textContent: error.message })); }
  status.remove();
  if (busy !== job) return;
  busy = null;
  setBusy(false);
  $("chat").scrollTop = $("chat").scrollHeight;
}

// ---------- The chat ----------

function save(file) {
  const bytes = Uint8Array.from(atob(file.data), (c) => c.charCodeAt(0)), url = URL.createObjectURL(new Blob([bytes])), link = el("a", { href: url, download: file.name });
  link.click();
  setTimeout(() => URL.revokeObjectURL(url), 5000);
}
const commands = (steps) => el("ol", { className: "steps" }, ...steps.map((s) => el("li", { className: s.ok ? "" : "bad" }, el("b", { textContent: s.command }), s.with !== "{}" ? el("span", { textContent: s.with.slice(1, -1).replaceAll('"', "") }) : null, s.said ? el("small", { textContent: s.said.replace(/[{}"[\]]/g, "").slice(0, 700) }) : null)));

function runCard({ title, code }) {
  const state = el("span", { className: "state", textContent: "Running" }), inside = el("div", { className: "body" }), card = el("details", { className: "run working" }, el("summary", {}, el("i"), el("b", { textContent: title }), state), inside);
  return {
    card, inside,
    finish({ ok, show, files, used, steps, image, error, design }) {
      const list = show.filter((s) => s.kind === "check"), failed = list.filter((c) => !c.passed).length;
      card.classList.remove("working");
      card.classList.toggle("trouble", !ok || failed > 0);
      state.textContent = !ok ? "Stopped with an error" : failed ? `${failed} of ${list.length} checks failed` : list.length ? `${list.length} ${list.length === 1 ? "check" : "checks"} passed` : steps ? `${steps.length} commands done` : "Not checked";
      if (used.length) inside.append(el("p", { className: "used" }, "Done with ", ...used.map((u) => el("b", { textContent: `${u.name} ${u.version}`.trim() }))));
      if (!ok && !steps) inside.append(el("p", { className: "bad fault", textContent: error }));
      if (image) inside.append(el("img", { src: `data:image/png;base64,${image}`, alt: "The flowsheet drawn by DWSIM" }));
      if (steps?.length) inside.append(commands(steps));
      if (show.length) inside.append(output(show));
      if (files.length) inside.append(el("div", { className: "files" }, ...files.map((f) => el("button", { type: "button", className: "small", textContent: `Download ${f.name}`, onclick: () => save(f) }))));
      if (!steps) inside.append(el("details", { className: "code" }, el("summary", { textContent: "See what the AI wrote" }), el("pre", { textContent: code })));
      if (ok && !design && show.some((s) => s.kind !== "check")) card.open = true;
    },
    stop() { if (card.classList.contains("working")) { card.classList.remove("working"); state.textContent = "Stopped"; } },
  };
}

function questions({ message, questions: list }) {
  const form = el("form", { className: "form" }, el("div", { className: "words" }, words(message)));
  const read = list.map((q, n) => {
    if (q.options.length) {
      const name = `q${n}-${Math.random().toString(36).slice(2)}`;
      const boxes = q.options.map((o, i) => el("label", { className: "option" }, el("input", { type: "radio", name, value: o, checked: q.suggestion ? o === q.suggestion : i === 0 }), el("span", { textContent: o })));
      form.append(el("fieldset", {}, el("legend", { textContent: q.question }), ...boxes));
      return () => form.querySelector(`input[name="${name}"]:checked`)?.value ?? q.options[0];
    }
    const box = el("input", { type: "text", value: q.suggestion, autocomplete: "off", inputMode: q.unit && /^-?[\d.,]*$/.test(q.suggestion) ? "decimal" : "text" });
    form.append(el("label", { className: "line" }, el("span", { textContent: q.question }), el("div", {}, box, q.unit ? el("i", { textContent: q.unit }) : null)));
    return () => `${box.value.trim() || "Please decide for me"}${box.value.trim() && q.unit ? ` ${q.unit}` : ""}`;
  });
  form.append(el("button", { className: "main", textContent: "Continue" }));
  form.addEventListener("submit", (event) => { event.preventDefault(); event.stopPropagation(); if (busy) return; form.inert = true; form.classList.add("sent"); solve(list.map((q, i) => `${q.question} ${read[i]()}`).join("\n")); });
  return form;
}

function setBusy(on, editing = false) {
  body.classList.toggle("busy", on && !editing);
  speed(on ? 7 : 1);
  $("send").textContent = on && !editing ? "Stop" : body.classList.contains("talking") ? "Send" : "Design it";
  $("send").disabled = editing || (!on && (!ready || !$("ask").value.trim()));
  work.lock(on);
  for (const f of document.querySelectorAll(".form:not(.sent) button")) f.disabled = on;
}

async function solve(ask, spot) {
  const job = { stopping: false }, status = el("p", { className: "status", role: "status", textContent: "Reading the problem" }), live = el("div", { className: "words", hidden: true });
  const answer = el("div", { className: "answer" }, live, status), article = el("article", {}, el("div", { className: "ask", textContent: ask }), answer);
  const add = (node) => { live.before(node); return node; }, note = (text, bad) => answer.append(el("p", { className: bad ? "note bad" : "note", textContent: text }));
  let last = null, result = null, text = "", quiet = false;
  busy = job;
  project ??= { id: crypto.randomUUID?.() ?? String(Date.now()), title: ask.slice(0, 80) };
  if (!body.classList.contains("talking")) { body.classList.add("talking"); view("chat"); }
  $("ask").placeholder = "Change it or ask why";
  $("talk").append(article);
  setBusy(true);
  article.scrollIntoView({ block: "start" });
  const down = () => { const c = $("chat"); if (c.scrollHeight - c.scrollTop - c.clientHeight < 240) c.scrollTop = c.scrollHeight; };

  const handle = {
    say(e) { add(el("div", { className: "words" }, words(e.text))); },
    plan(e) { add(el("div", { className: "plan" }, el("p", {}, ...e.disciplines.map((d) => el("b", { textContent: d }))), el("ol", {}, ...e.steps.map((s) => el("li", { textContent: s }))))); work.fields(e.disciplines); },
    ask(e) { quiet = true; add(questions(e)); },
    run(e) { last = runCard(e); add(last.card); },
    done(e) { result = e; last.finish(e); },
    design(e) { for (const d of answer.querySelectorAll("details[open]")) d.open = false; work.show(e); add(el("button", { type: "button", className: "made", onclick: () => view("work") }, el("b", { textContent: e.show.some((s) => s.kind === "check" && !s.passed) ? `Version ${e.version} failed a check` : e.version > 1 ? `Version ${e.version} is ready` : "The design is ready" }), el("span", { textContent: e.version > 1 && e.change ? e.change : e.title }))); if (body.dataset.view === "chat") body.classList.add("new"); },
    answer(e) { text = e.text; if (e.sure) quiet = true; add(el("div", { className: "words" }, words(text))); },
    note(e) { quiet = true; note(e.text, e.bad); },
  };
  try {
    await follow("api/chat", spot ? { text: ask, spot } : { text: ask }, job, handle, (now) => {
      live.hidden = !now.live;
      if (now.live) live.replaceChildren(words(now.live));
      status.textContent = job.stopping ? "Stopping" : now.status;
      down();
    });
  } catch (error) { if (error.left) return; quiet = true; note(error.message, true); }
  live.remove();
  status.remove();
  last?.stop();
  // These notes come from what really happened, not from what the AI says happened.
  if (!quiet) {
    const list = result?.show.filter((s) => s.kind === "check") ?? [];
    if (!last) { if (/\d/.test(text)) note("Nothing was calculated for this answer."); }
    else if (!result?.ok) note("The last run stopped with an error, so do not rely on these numbers.", true);
    else if (list.some((c) => !c.passed)) note("A check failed in the last run, so do not rely on this yet.", true);
    else if (!list.length) note("The last run did not check itself. Ask UEI to verify it.", true);
  }
  await keep();
  if (busy !== job) return;
  busy = null;
  setBusy(false);
  down();
}

// ---------- Changing the design by hand ----------

const work = workspace($("work"), {
  save,
  say(words, spot) { if (busy) return; if (matchMedia("(max-width:959px)").matches) view("chat"); solve(words, spot); },
  async change(values) {
    if (busy) return "UEI is still working on the last step.";
    const job = busy = { quick: true, stopping: false };
    let refused = "";
    setBusy(true, true);
    try { await follow("api/edit", { values, version: work.version() }, job, { design: (e) => work.show(e), refused: (e) => { refused = e.text; } }); }
    catch (error) { if (error.left) return ""; refused = error.message; }
    if (busy !== job) return "";
    if (!refused) await keep();
    busy = null;
    setBusy(false);
    return refused;
  },
  async back(version) { if (!chat || busy) return false; try { await call("api/back", { chat, version }); keep(); return true; } catch { return false; } },
  project: () => project && { ...project, problem: (() => { try { return JSON.parse(project.saved.body).turns[0]?.ask ?? ""; } catch { return project.title; } })() },
});

function view(name) { body.dataset.view = name; if (name === "work") { body.classList.remove("new"); work.resize(); } for (const b of document.querySelectorAll("#switch button")) b.ariaPressed = String(b.value === name); }
for (const b of document.querySelectorAll("#switch button")) b.addEventListener("click", () => view(b.value));

function fresh() {
  busy = chat = project = null;
  $("talk").replaceChildren();
  body.classList.remove("talking", "designed", "new");
  $("ask").placeholder = "Describe what you want to design or solve";
  work.clear();
  setBusy(false);
  shelves();
  scrollTo(0, 0);
}
function grow() { const box = $("ask"); box.style.height = "auto"; box.style.height = `${Math.min(box.scrollHeight, innerHeight * 0.4)}px`; if (!busy) setBusy(false); }
$("ask").addEventListener("input", grow);
$("ask").addEventListener("keydown", (event) => { if (event.key === "Enter" && !event.shiftKey && !event.isComposing && matchMedia("(pointer: fine)").matches) { event.preventDefault(); if (!busy) $("form").requestSubmit(); } });
$("form").addEventListener("submit", (event) => {
  event.preventDefault();
  if (busy) { busy.stopping ||= true; return; }
  const ask = $("ask").value.trim();
  if (!ask || !ready) return;
  $("ask").value = "";
  grow();
  solve(ask);
});
$("new").addEventListener("click", () => { fresh(); $("ask").focus(); });

fresh();
call("api/about").then((about) => {
  ready = about.ready;
  $("software").append(...about.software.map((s) => el("li", {}, el("b", { textContent: s.name }), s.does)));
  $("foot").textContent = ready ? `The AI is ${about.model}. An engineer should approve anything before it is built or used.` : "UEI has no AI key yet. Add one as the README explains.";
  setBusy(false);
}).catch((error) => { $("foot").textContent = error.message; });
