// Makes the PDF files in the browser. Drawings stay sharp because they are drawn as lines, not pictures.
import { jsPDF } from "./vendor/jspdf.js";
import { LINES, draw, look, scale, show, ticks } from "./views.js";

const INK = "#10291d", SOFT = "#4b6257", MINT = "#c4f2d1";
let fonts = null;
async function start(format, orientation) {
  fonts ??= Promise.all(["report", "report-bold"].map(async (n) => { const bytes = new Uint8Array(await (await fetch(`vendor/${n}.ttf`)).arrayBuffer()); let s = ""; for (let i = 0; i < bytes.length; i += 8192) s += String.fromCharCode(...bytes.subarray(i, i + 8192)); return btoa(s); }));
  const [normal, bold] = await fonts, pdf = new jsPDF({ format, orientation, unit: "mm" });
  pdf.addFileToVFS("r.ttf", normal); pdf.addFont("r.ttf", "R", "normal");
  pdf.addFileToVFS("b.ttf", bold); pdf.addFont("b.ttf", "R", "bold");
  return pdf.setFont("R");
}
const file = (text) => text.replace(/[^\p{L}\p{N}]+/gu, "_").slice(0, 60);

/** One drawing sheet at a scale of k, its top left corner at x, y. */
function drawSheet(pdf, { items }, k, x0 = 0, y0 = 0) {
  const X = (x) => x0 + x * k, Y = (y) => y0 + (297 - y) * k;
  for (const i of items) {
    const { color, width, fill } = look(i);
    pdf.setDrawColor(color).setLineWidth(width * k).setLineDashPattern(i.d ? (i.l === "center" ? [5 * k, 1.2 * k, 1.2 * k, 1.2 * k] : [2 * k, 1.2 * k]) : [], 0);
    if (fill) pdf.setFillColor(fill);
    if (i.t === "poly") { if (i.p.length > 1) pdf.lines(i.p.slice(1).map(([x, y], n) => [(x - i.p[n][0]) * k, -(y - i.p[n][1]) * k]), X(i.p[0][0]), Y(i.p[0][1]), [1, 1], i.c && fill ? "FD" : "S", !!i.c); }
    else if (i.t === "circle") pdf.circle(X(i.x), Y(i.y), i.r * k, fill ? "FD" : "S");
    else pdf.setTextColor(color).setFont("R", i.b ? "bold" : "normal").setFontSize(i.z * k * 2.6).text(i.s, X(i.x), Y(i.y), { align: { start: "left", middle: "center", end: "right" }[i.a], angle: i.r ?? 0 });
  }
  pdf.setLineDashPattern([], 0);
}

/** Lists that belong to the drawings, on A3 pages after them. */
function lists(pdf, tables, about) {
  const L = 20, W = 380, END = 278;
  let y = END + 1;
  const page = () => { pdf.addPage("a3", "landscape"); y = 20; pdf.setFont("R", "normal").setFontSize(9).setTextColor(SOFT).text(`${about.title}. Preliminary design by UEI. Not for construction.`, L, 288); };
  for (const t of tables) {
    const size = (bold) => pdf.setFont("R", bold ? "bold" : "normal").setFontSize(10).setTextColor(INK);
    size(true);
    const need = t.columns.map((c, i) => Math.min(130, Math.max(...[c, ...t.rows.map((r) => r[i])].map((v) => pdf.getTextWidth(show(v)))) + 8)), k = W / need.reduce((a, b) => a + b), wide = need.map((n) => n * k);
    const row = (cells, bold) => {
      size(bold);
      const parts = cells.map((c, i) => pdf.splitTextToSize(show(c), wide[i] - 5)), h = Math.max(...parts.map((p) => p.length)) * 4.8 + 3;
      if (!bold && y + h > END) { page(); row(t.columns, true); size(false); }
      if (bold) pdf.setFillColor(MINT).rect(L, y, W, h, "F");
      let x = L;
      parts.forEach((p, i) => { p.forEach((s, n) => pdf.text(s, x + 2, y + 5.2 + n * 4.8)); x += wide[i]; });
      y += h;
      pdf.setDrawColor("#d3ecdb").setLineWidth(0.2).line(L, y, L + W, y);
    };
    if (y + 40 > END) page(); else y += 14;
    pdf.setFont("R", "bold").setFontSize(15).setTextColor(INK).text(t.title, L, y + 4);
    y += 9; row(t.columns, true); t.rows.forEach((r) => row(r, false));
  }
}

/** Drawings as an A3 PDF: all of them, or only the ones given, with the lists that belong to them. */
export async function drawings(design, about, name = "drawings", sheets = design.show.filter((s) => s.kind === "sheet"), tables = []) {
  const pdf = await start("a3", "landscape");
  sheets.forEach((s, n) => { if (n) pdf.addPage("a3", "landscape"); drawSheet(pdf, s, 1); });
  lists(pdf, tables, about);
  pdf.save(`${file(about.title)}_${name}.pdf`);
}

/** Draw a 3D view or a field off the screen and return it as a picture. */
async function picture(item) {
  const place = Object.assign(document.createElement("div"), { style: "position:fixed;left:0;top:0;width:900px;opacity:0;pointer-events:none;z-index:-9" });
  const figure = draw(item);
  place.append(figure);
  document.body.append(place);
  await new Promise((done) => setTimeout(done, 350));
  const canvas = figure.querySelector("canvas"), bar = figure.querySelector(".scale"), flat = document.createElement("canvas");
  try {
    if (!canvas?.width) return null;
    flat.width = canvas.width; flat.height = canvas.height;
    const g = flat.getContext("2d");
    g.fillStyle = item.kind === "mesh" ? "#eefaf2" : "#fff";
    g.fillRect(0, 0, flat.width, flat.height);
    g.drawImage(canvas, 0, 0);
    return { data: flat.toDataURL("image/jpeg", 0.9), ratio: flat.height / flat.width, scale: bar ? [...bar.querySelectorAll("span")].map((s) => s.textContent) : null, values: item.kind === "mesh" ? item.values && scale([item.values]) : scale(item.frames) };
  } finally { place.remove(); }
}

export async function report(design, about) {
  const pdf = await start("a4", "portrait"), L = 18, W = 174, END = 275, of = (kind) => design.show.filter((s) => s.kind === kind);
  let y = 20;
  const room = (h) => { if (y + h > END) { pdf.addPage("a4", "portrait"); y = 20; } };
  const type = (size, bold, color = INK) => pdf.setFont("R", bold ? "bold" : "normal").setFontSize(size).setTextColor(color);
  const para = (text, { size = 10, bold = false, color = INK, x = L, w = W, after = 2 } = {}) => { type(size, bold, color); for (const line of pdf.splitTextToSize(String(text), w)) { room(size * 0.5); type(size, bold, color); pdf.text(line, x, y + size * 0.35); y += size * 0.5; } y += after; };
  const head = (text, need = 22) => { room(need); y += 5; para(text, { size: 14, bold: true, after: 2.5 }); };
  function grid(columns, rows, widths) {
    // A column is lined up on the right only when everything in it is a number.
    const numbers = widths.map((_, i) => rows.length > 0 && rows.every((r) => typeof r[i] === "number"));
    const line = (cells, bold) => {
      type(8.5, bold);
      const parts = cells.map((c, i) => pdf.splitTextToSize(show(c), widths[i] - 3)), h = Math.max(...parts.map((p) => p.length)) * 4 + 2.4;
      const before = pdf.getNumberOfPages();
      room(h);
      if (columns && !bold && pdf.getNumberOfPages() > before) line(columns, true);  // Repeat the headings on a new page.
      type(8.5, bold);
      if (bold) pdf.setFillColor(MINT).rect(L, y, widths.reduce((a, b) => a + b), h, "F");
      let x = L;
      parts.forEach((p, i) => { const right = numbers[i]; p.forEach((t, n) => pdf.text(t, right ? x + widths[i] - 2 : x + 1.5, y + 4.2 + n * 4, { align: right ? "right" : "left" })); x += widths[i]; });
      y += h;
      pdf.setDrawColor("#d3ecdb").setLineWidth(0.2).line(L, y, x, y);
    };
    const height = (rows.length + (columns ? 1 : 0)) * 6.6;
    if (height < 110) room(height);  // Keep a short table on one page.
    if (columns) line(columns, true);
    rows.forEach((r) => line(r, false));
    y += 4;
  }
  const fit = (columns, rows) => { type(8.5); const cells = columns.map((c, i) => [c, ...rows.map((r) => r[i])].map(show)), wide = (t) => pdf.getTextWidth(t) + 5, sum = (a) => a.reduce((x, y) => x + y, 0);
    const least = cells.map((c) => Math.min(40, Math.max(9, ...c.flatMap((t) => t.split(" ")).map(wide)))), want = cells.map((c, i) => Math.max(least[i], Math.min(70, ...[Math.max(...c.map(wide))])));  // No word is broken when there is room for it.
    if (sum(least) >= W) return least.map((n) => n * W / sum(least));
    const more = want.map((n, i) => n - least[i]), spare = W - sum(least), k = sum(more) > spare ? spare / sum(more) : 1, out = least.map((n, i) => n + more[i] * k), left = (W - sum(out)) / out.length;
    return out.map((n) => n + left); };

  pdf.setFillColor(MINT).rect(0, 0, 210, 46, "F");
  type(22, true); const lines = pdf.splitTextToSize(about.title, W).slice(0, 2); pdf.text(lines, L, 20);
  type(10); pdf.text(`Design report, version ${about.version}. ${new Date().toLocaleDateString("en-GB", { day: "numeric", month: "long", year: "numeric" })}.${about.fields.length ? ` ${about.fields.join(", ")}.` : ""}`, L, lines.length > 1 ? 40 : 30);
  y = 54;
  para("Preliminary design made by UEI, an AI engineering assistant. A qualified engineer must review and approve it before anything is built or used.", { size: 9, color: SOFT, after: 1 });
  if (about.problem) { head("The problem"); para(about.problem.slice(0, 1500)); }
  const checks = of("check"), failed = checks.filter((c) => !c.passed).length;
  head("Results"); grid(null, of("result").map((r) => [r.name, `${show(r.value)} ${r.unit}`]), [110, 64]);
  head("Checks");
  if (!checks.length) para("No independent check was made. Do not rely on this design yet.", { color: "#b3322a" });
  else if (failed) para(`${failed} of ${checks.length} checks failed. Do not use this design as it is.`, { bold: true, color: "#b3322a" });
  for (const c of checks) { room(11); type(10, true, c.passed ? "#0f7f48" : "#b3322a"); pdf.text(c.passed ? "✓" : "✗", L, y + 3.6); para(c.name, { bold: true, x: L + 6, w: W - 6, after: 0.3 }); if (c.detail) para(c.detail, { size: 9, color: SOFT, x: L + 6, w: W - 6, after: 1.8 }); }
  if (design.inputs.length) { head("Design values", Math.min(130, 24 + design.inputs.length * 6.6)); grid(["Value", "Used", "Unit"], design.inputs.map((i) => [i.name, i.value, i.unit]), [100, 44, 30]); }
  if (of("assume").length) { head("Assumptions"); for (const a of of("assume")) para(`•  ${a.text}`, { after: 1 }); }

  for (const item of design.show.filter((s) => ["mesh", "heatmap"].includes(s.kind))) {
    const p = await picture(item);
    if (!p) continue;
    const h = Math.min(105, W * p.ratio), w = h / p.ratio;
    room(h + 24); y += 4; para(item.title, { size: 11, bold: true });
    pdf.addImage(p.data, "JPEG", L + (W - w) / 2, y, w, h); y += h + 2;
    if (p.values && p.scale) { for (let i = 0; i < 60; i++) { pdf.setFillColor(...p.values.color(p.values.low + (p.values.high - p.values.low) * i / 59).map(Math.round)); pdf.rect(L + 32 + i * 1.8, y, 1.9, 3, "F"); } type(8.5, false, SOFT); pdf.text(p.scale[0], L + 30, y + 2.7, { align: "right" }); pdf.text(p.scale[1], L + 142, y + 2.7); y += 7; }
  }
  for (const p of of("plot")) {
    room(78); y += 4; para(p.title, { size: 11, bold: true, after: 5 });
    const ys = p.series.flatMap((s) => s.y), x0 = L + 16, x1 = L + W - 4, top = y, low = y + 52, xs = [Math.min(...p.x), Math.max(...p.x)];
    let a = Math.min(...ys.filter((v) => v !== null)), b = Math.max(...ys);
    if (a > 0 && a < 0.35 * b) a = 0;
    if (b < 0 && b > 0.35 * a) b = 0;
    if (a === b) { a -= Math.abs(a) || 1; b += Math.abs(b) || 1; }
    const px = (v) => x0 + (x1 - x0) * (v - xs[0]) / (xs[1] - xs[0] || 1), py = (v) => low - (low - top) * (v - a) / (b - a);
    type(8, false, SOFT); pdf.setLineWidth(0.15).setDrawColor("#cfe3d6");
    for (const v of ticks(a, b, 5)) { pdf.line(x0, py(v), x1, py(v)); pdf.text(show(v), x0 - 2, py(v) + 1, { align: "right" }); }
    if (p.marks) p.x.forEach((v, i) => pdf.text(p.marks[i], px(v), low + 4.5, { align: "center" }));
    else for (const v of ticks(...xs, 7)) pdf.text(show(v), px(v), low + 4.5, { align: "center" });
    pdf.text(p.yLabel, L, top - 2.5); pdf.text(p.xLabel, x1, low + 9, { align: "right" });
    p.series.forEach((s, n) => { pdf.setDrawColor(LINES[n]).setLineWidth(0.5); const k = Math.max(1, Math.floor(p.x.length / 300)), pts = p.x.map((v, i) => [px(v), s.y[i] === null ? null : py(s.y[i])]).filter((q, i) => q[1] !== null && (i % k === 0 || i === p.x.length - 1)); pdf.lines(pts.slice(1).map((q, i) => [q[0] - pts[i][0], q[1] - pts[i][1]]), ...pts[0]); });
    y = low + 13;
    if (p.series.length > 1) { let x = L; p.series.forEach((s, n) => { type(8.5, false); const w = pdf.getTextWidth(s.name) + 9; if (x + w > L + W) { x = L; y += 5; } pdf.setFillColor(LINES[n]).circle(x + 1.5, y - 1, 1.1, "F"); pdf.text(s.name, x + 4, y); x += w; }); y += 5; }
  }
  if (of("step").length) { head("Main calculation steps"); grid(["Step", "Method", "Value"], of("step").map((s) => [s.name, s.formula, `${show(s.value)} ${s.unit}`]), [58, 72, 44]); }
  for (const t of of("table")) { room(Math.min(130, 24 + t.rows.length * 6.6)); y += 3; para(t.title, { size: 11, bold: true });
    for (let from = 2; from < t.columns.length || from === 2; from += 7) {  // A wide table goes on below, with its first two columns again.
      const wide = t.columns.length > 10, part = (r) => (wide ? [r[0], r[1], ...r.slice(from, from + 7)] : r);
      grid(part(t.columns), t.rows.map(part), fit(part(t.columns), t.rows.map(part)));
      if (!wide) break;
    }
  }
  if (design.used.length) { head("Software used"); para(design.used.map((u) => `${u.name} ${u.version}`.trim()).join(", ")); }
  for (const s of of("sheet")) { pdf.addPage("a4", "landscape"); drawSheet(pdf, s, 297 / 420, 0, 0); }
  const pages = pdf.getNumberOfPages();
  for (let n = 1; n <= pages; n++) { pdf.setPage(n); if (pdf.internal.pageSize.getWidth() < 250) { type(8, false, SOFT); pdf.text(`${about.title}, version ${about.version}`, L, 288); pdf.text(`${n} of ${pages}`, 192, 288, { align: "right" }); } }
  pdf.save(`${file(about.title)}_report.pdf`);
}
