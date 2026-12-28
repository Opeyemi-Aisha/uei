// Draws whatever a simulation shows: numbers, checks, charts, fields, 3D models and sketches.
import * as T from "./vendor/three.js";

export const LINES = ["#16975a", "#f26b4e", "#3b7ff0", "#d79a00", "#9560dd", "#0f9fae", "#d94f95", "#5f736a"];
const RAMP = ["#d8f7e4", "#c9f0a8", "#ffe680", "#ffb066", "#f0697a", "#a8428f", "#5b2a77"].map(rgb);
const BOTH = ["#2563c9", "#7fb4f5", "#f4f7f2", "#ffa98a", "#d63f3a"].map(rgb);
const el = (tag, props = {}, ...children) => { const node = Object.assign(document.createElement(tag), props); node.append(...children.filter((c) => c !== null)); return node; };
const svg = (tag, attributes = {}, text) => { const node = document.createElementNS("http://www.w3.org/2000/svg", tag); for (const [k, v] of Object.entries(attributes)) node.setAttribute(k, v); if (text !== undefined) node.textContent = text; return node; };

function rgb(hex) { return [1, 3, 5].map((i) => parseInt(hex.slice(i, i + 2), 16)); }
function shade(ramp, t) {
  const at = Math.min(0.9999, Math.max(0, t)) * (ramp.length - 1), i = Math.floor(at), f = at - i;
  return ramp[i].map((v, k) => v + (ramp[i + 1][k] - v) * f);
}
/** A colour scale for some values. Data on both sides of zero gets blue below and red above. */
export function scale(lists) {
  let low = Infinity, high = -Infinity;
  for (const list of lists) for (const v of list) if (v !== null) { if (v < low) low = v; if (v > high) high = v; }
  const split = low < 0 && high > 0 && Math.min(-low, high) > 0.08 * Math.max(-low, high);
  if (split) { high = Math.max(-low, high); low = -high; }
  const wide = high - low || 1, ramp = split ? BOTH : RAMP;
  return { low, high, ramp, color: (v) => shade(ramp, (v - low) / wide) };
}

export function show(value) {
  if (typeof value === "string") return value;
  const size = Math.abs(value);
  if (size !== 0 && (size >= 1e7 || size < 1e-4)) { const [a, b] = value.toExponential(2).split("e"); return `${Number(a)} × 10${[...String(Number(b))].map((c) => "⁰¹²³⁴⁵⁶⁷⁸⁹"[c] ?? "⁻").join("")}`; }
  return size >= 10000 ? Math.round(value).toLocaleString("en") : String(Number(value.toPrecision(size >= 1000 ? 4 : 3)));
}
export function ticks(low, high, count) {
  const raw = (high - low) / count, power = 10 ** Math.floor(Math.log10(raw)), step = [1, 2, 2.5, 5, 10].map((m) => m * power).find((s) => s >= raw * 0.999), out = [];
  for (let v = Math.ceil(low / step - 1e-9) * step; v <= high + step * 1e-9; v += step) out.push(Math.abs(v) < step * 1e-9 ? 0 : v);
  return out;
}
function legend(s, unit) {
  const stops = Array.from({ length: 13 }, (_, i) => `rgb(${shade(s.ramp, i / 12).map(Math.round)})`).join(",");
  const bar = el("i");
  bar.style.background = `linear-gradient(90deg,${stops})`;
  return el("div", { className: "scale" }, el("span", { textContent: show(s.low) }), bar, el("span", { textContent: `${show(s.high)} ${unit}`.trim() }));
}
/** Redraw when the width changes. */
function fit(node, draw) {
  let width = 0;
  const watch = new ResizeObserver(() => { if (node.clientWidth && node.clientWidth !== width) { width = node.clientWidth; draw(width); } });
  watch.observe(node);
}
const figure = (title, ...children) => el("figure", {}, title ? el("figcaption", { textContent: title }) : null, ...children);

function plot({ title, x, series, marks: names, xLabel, yLabel }) {
  const box = el("div", { className: "chart" }), tip = el("div", { className: "tip", hidden: true });
  const keys = series.length > 1 ? el("div", { className: "keys" }, ...series.map((s, i) => { const dot = el("i"); dot.style.background = LINES[i]; return el("span", {}, dot, s.name); })) : null;
  let xl = Math.min(...x), xh = Math.max(...x), yl = Math.min(...series.flatMap((s) => s.y.filter((v) => v !== null))), yh = Math.max(...series.flatMap((s) => s.y));
  if (yl > 0 && yl < 0.35 * yh) yl = 0;
  if (yh < 0 && yh > 0.35 * yl) yh = 0;
  const pad = (yh - yl || Math.abs(yh) || 1) * 0.06;
  if (yl !== 0) yl -= pad;
  if (yh !== 0) yh += pad;
  if (xh === xl) xh = xl + 1;
  fit(box, (w) => {
    const h = Math.min(340, Math.max(230, w * 0.46)), marks = ticks(yl, yh, 5), left = 18 + 8 * Math.max(...marks.map((v) => show(v).length)), top = 26, bottom = h - 46, right = w - 14;
    const px = (v) => left + (right - left) * (v - xl) / (xh - xl), py = (v) => bottom - (bottom - top) * (v - yl) / (yh - yl);
    const pic = svg("svg", { viewBox: `0 0 ${w} ${h}`, width: w, height: h, role: "img", "aria-label": `${title}. ${series.map((s) => s.name).join(", ")}` });
    for (const v of marks) pic.append(svg("line", { x1: left, x2: right, y1: py(v), y2: py(v), class: v === 0 ? "zero" : "grid" }), svg("text", { x: left - 8, y: py(v) + 4.5, "text-anchor": "end" }, show(v)));
    if (names) x.forEach((v, i) => pic.append(svg("text", { x: px(v), y: bottom + 20, "text-anchor": "middle" }, names[i])));
    else for (const v of ticks(xl, xh, Math.max(3, Math.floor(w / 110)))) pic.append(svg("text", { x: px(v), y: bottom + 20, "text-anchor": "middle" }, show(v)));
    pic.append(svg("text", { x: left, y: 13, class: "name" }, yLabel || (series.length === 1 ? series[0].name : "")), svg("text", { x: right, y: h - 5, "text-anchor": "end", class: "name" }, xLabel));
    series.forEach((s, i) => {
      const d = s.y.map((v, k) => (v === null ? "" : `${k && s.y[k - 1] !== null ? "L" : "M"}${px(x[k]).toFixed(1)} ${py(v).toFixed(1)}`)).join("");
      if (series.length === 1) { const base = py(Math.min(yh, Math.max(yl, 0))); pic.append(svg("path", { d: `${d}L${px(x.at(-1))} ${base}L${px(x[0])} ${base}Z`, fill: LINES[0], opacity: 0.1 })); }
      pic.append(svg("path", { d, fill: "none", stroke: LINES[i], "stroke-width": 2.5, "stroke-linejoin": "round", "stroke-linecap": "round" }));
      if (names) s.y.forEach((v, k) => v !== null && pic.append(svg("circle", { cx: px(x[k]), cy: py(v), r: 3, fill: LINES[i] })));
    });
    const guide = svg("line", { y1: top, y2: bottom, class: "guide", visibility: "hidden" }), dots = series.map((_, i) => svg("circle", { r: 5, fill: LINES[i], stroke: "#fff", "stroke-width": 2, visibility: "hidden" }));
    pic.append(guide, ...dots);
    pic.addEventListener("pointermove", (event) => {
      const at = xl + (xh - xl) * (event.clientX - pic.getBoundingClientRect().left - left) / (right - left);
      let k = 0;
      x.forEach((v, i) => { if (Math.abs(v - at) < Math.abs(x[k] - at)) k = i; });
      guide.setAttribute("x1", px(x[k])); guide.setAttribute("x2", px(x[k])); guide.setAttribute("visibility", "visible");
      dots.forEach((dot, i) => { const v = series[i].y[k]; dot.setAttribute("cx", px(x[k])); dot.setAttribute("cy", py(v ?? yl)); dot.setAttribute("visibility", v === null ? "hidden" : "visible"); });
      tip.replaceChildren(el("b", { textContent: names ? `${xLabel} ${names[k]}` : `${show(x[k])} ${xLabel}`.trim() }), ...series.map((s, i) => { const dot = el("i"); dot.style.background = LINES[i]; return s.y[k] === null ? "" : el("div", {}, dot, `${s.name}: ${show(s.y[k])}`); }));
      tip.hidden = false;
      const half = tip.offsetWidth / 2;
      tip.style.left = `${Math.min(w - half - 4, Math.max(half + 4, px(x[k])))}px`;
    });
    pic.addEventListener("pointerleave", () => { tip.hidden = true; for (const n of [guide, ...dots]) n.setAttribute("visibility", "hidden"); });
    box.replaceChildren(pic, tip);
  });
  return figure(title, keys, box);
}

function heatmap({ title, x, y, frames, times, unit, xLabel, yLabel, timeLabel }) {
  const s = scale(frames), canvas = el("canvas"), small = document.createElement("canvas"), box = el("div", { className: "chart" }, canvas), nx = x.length, ny = y.length;
  small.width = nx; small.height = ny;
  const inner = small.getContext("2d"), image = inner.createImageData(nx, ny), read = el("div", { className: "tip", hidden: true });
  box.append(read);
  let frame = frames.length - 1, area = null, timer = 0;
  const range = el("input", { type: "range", min: 0, max: frames.length - 1, value: frame, ariaLabel: timeLabel || "Time" }), when = el("output"), button = el("button", { type: "button", className: "small", textContent: "Play" });
  function paint() {
    const data = frames[frame], w = box.clientWidth, g = canvas.getContext("2d"), ratio = Math.min(2, devicePixelRatio || 1);
    if (!w) return;
    for (let j = 0; j < ny; j++) for (let i = 0; i < nx; i++) { const v = data[(y[ny - 1] > y[0] ? ny - 1 - j : j) * nx + i], [r, gg, b] = s.color(v ?? 0), k = 4 * (j * nx + i); image.data[k] = r; image.data[k + 1] = gg; image.data[k + 2] = b; image.data[k + 3] = v === null ? 0 : 255; }
    inner.putImageData(image, 0, 0);
    // Keep the true shape when both directions are lengths of similar size.
    const real = Math.abs((y[ny - 1] - y[0]) / (x[nx - 1] - x[0])), left = 58, wide = w - left - 14, tall = real > 0.12 && real < 1.6 ? wide * real : wide * 0.5, h = Math.min(460, Math.max(110, tall)), used = tall > 460 && real < 1.6 ? 460 / real : wide;
    canvas.width = w * ratio; canvas.height = (h + 62) * ratio; canvas.style.height = `${h + 62}px`;
    g.scale(ratio, ratio);
    g.imageSmoothingQuality = "high";
    const x0 = left + (wide - used) / 2;
    area = { x0, y0: 18, w: used, h };
    g.save(); g.beginPath(); g.roundRect(x0, 18, used, h, 8); g.clip(); g.drawImage(small, x0, 18, used, h); g.restore();
    g.fillStyle = "#4b6257"; g.font = "13px Geist, sans-serif"; g.textAlign = "center";
    for (const v of ticks(Math.min(x[0], x[nx - 1]), Math.max(x[0], x[nx - 1]), Math.max(3, Math.floor(used / 110)))) g.fillText(show(v), x0 + used * (v - x[0]) / (x[nx - 1] - x[0]), h + 36);
    g.textAlign = "right";
    for (const v of ticks(Math.min(y[0], y[ny - 1]), Math.max(y[0], y[ny - 1]), Math.max(2, Math.floor(h / 60)))) { const t = (v - y[0]) / (y[ny - 1] - y[0]); g.fillText(show(v), x0 - 8, 22 + h * (y[ny - 1] > y[0] ? 1 - t : t)); }
    g.fillText(xLabel, x0 + used, h + 56); g.textAlign = "left"; g.fillText(yLabel, 0, 11);
    range.value = frame;
    range.style.setProperty("--at", `${100 * frame / Math.max(1, frames.length - 1)}%`);
    when.textContent = times ? `${show(times[frame])} ${timeLabel}`.trim() : `${frame + 1} of ${frames.length}`;
  }
  canvas.addEventListener("pointermove", (event) => {
    const r = canvas.getBoundingClientRect(), u = (event.clientX - r.left - area.x0) / area.w, v = (event.clientY - r.top - area.y0) / area.h;
    read.hidden = u < 0 || u > 1 || v < 0 || v > 1;
    if (read.hidden) return;
    const i = Math.round(u * (nx - 1)), j = Math.round((y[ny - 1] > y[0] ? 1 - v : v) * (ny - 1));
    if (frames[frame][j * nx + i] === null) { read.hidden = true; return; }
    read.replaceChildren(el("b", { textContent: `${show(frames[frame][j * nx + i])} ${unit}` }), el("div", { textContent: `at ${show(x[i])}, ${show(y[j])}` }));
    read.style.left = `${Math.min(r.width - 80, Math.max(80, event.clientX - r.left))}px`;
  });
  canvas.addEventListener("pointerleave", () => { read.hidden = true; });
  const stop = () => { clearInterval(timer); timer = 0; button.textContent = "Play"; };
  range.oninput = () => { stop(); frame = Number(range.value); paint(); };
  button.onclick = () => {
    if (timer) return stop();
    if (frame === frames.length - 1) frame = 0;
    button.textContent = "Pause";
    timer = setInterval(() => { if (!canvas.isConnected || frame >= frames.length - 1) return stop(); frame++; paint(); }, Math.max(60, 4000 / frames.length));
  };
  fit(box, paint);
  return figure(title, box, legend(s, unit), frames.length > 1 ? el("div", { className: "play" }, button, range, when) : null);
}

// One WebGL renderer draws every 3D model in turn, because browsers allow only a few at a time.
let shared = null;
function studio() {
  if (!shared) {
    const probe = document.createElement("canvas");
    if (!(probe.getContext("webgl2") || probe.getContext("webgl"))) return null;
    try {
      const renderer = new T.WebGLRenderer({ antialias: true, alpha: true, preserveDrawingBuffer: true });
      renderer.outputColorSpace = T.SRGBColorSpace;
      shared = renderer;
    } catch { return null; }
  }
  return shared;
}
/** Draw the triangles and bars back to front on a plain canvas, for devices whose browser cannot do 3D. */
function paint2d(canvas, group, camera, position, color, triangles, lines, ratio) {
  const g = canvas.getContext("2d"), w = canvas.width, h = canvas.height, count = position.count, x = new Float32Array(count), y = new Float32Array(count), z = new Float32Array(count), v = new T.Vector3();
  group.updateMatrixWorld(true); camera.updateMatrixWorld(true);
  for (let i = 0; i < count; i++) { v.fromBufferAttribute(position, i).applyMatrix4(group.matrixWorld).project(camera); x[i] = (v.x + 1) / 2 * w; y[i] = (1 - v.y) / 2 * h; z[i] = v.z; }
  const parts = [], c = new T.Color();
  for (let i = 0; i < triangles.length; i += 3) parts.push([(z[triangles[i]] + z[triangles[i + 1]] + z[triangles[i + 2]]) / 3, triangles[i], triangles[i + 1], triangles[i + 2]]);
  for (let i = 0; i < lines.length; i += 2) parts.push([(z[lines[i]] + z[lines[i + 1]]) / 2, lines[i], lines[i + 1]]);
  parts.sort((p, q) => q[0] - p[0]);
  g.clearRect(0, 0, w, h);
  g.lineJoin = g.lineCap = "round";
  for (const [, ...n] of parts) {
    c.setRGB(...[0, 1, 2].map((k) => n.reduce((sum, i) => sum + color[3 * i + k], 0) / n.length));
    g.fillStyle = g.strokeStyle = `#${c.getHexString()}`;
    g.lineWidth = n.length === 3 ? ratio : 5 * ratio;
    g.beginPath();
    n.forEach((i, k) => (k ? g.lineTo(x[i], y[i]) : g.moveTo(x[i], y[i])));
    if (n.length === 3) { g.closePath(); g.fill(); }
    g.stroke();
  }
}
function mesh({ title, nodes, triangles, lines, values, displacement, unit }, edit) {
  triangles = Uint32Array.from(triangles);
  lines = Uint32Array.from(lines);
  const canvas = el("canvas", { className: "model" }), count = nodes.length / 3, low = [Infinity, Infinity, Infinity], high = [-Infinity, -Infinity, -Infinity];
  nodes.forEach((v, i) => { low[i % 3] = Math.min(low[i % 3], v); high[i % 3] = Math.max(high[i % 3], v); });
  const flat = high[2] - low[2] < 1e-9 * Math.max(high[0] - low[0], high[1] - low[1]) && (!displacement || displacement.every((v, i) => i % 3 !== 2 || v === 0));
  const size = Math.hypot(...high.map((v, i) => v - low[i])) || 1, middle = high.map((v, i) => (v + low[i]) / 2), s = values ? scale([values]) : null;
  let most = 0;
  if (displacement) for (let i = 0; i < count; i++) most = Math.max(most, Math.hypot(displacement[3 * i], displacement[3 * i + 1], displacement[3 * i + 2]));
  const natural = most ? 0.08 * size / most : 0, position = new T.BufferAttribute(new Float32Array(nodes.length), 3), color = new Float32Array(nodes.length), tint = new T.Color();
  for (let i = 0; i < count; i++) { const [r, g, b] = s ? s.color(values[i]) : [150, 214, 178]; tint.setRGB(r / 255, g / 255, b / 255, T.SRGBColorSpace); color.set([tint.r, tint.g, tint.b], 3 * i); }
  const scene = new T.Scene(), camera = new T.PerspectiveCamera(28, 1, 0.01, 100), group = new T.Group(), paint = new T.BufferAttribute(color, 3);
  function bend(share) {
    for (let i = 0; i < count; i++) for (let k = 0; k < 3; k++) position.array[3 * i + k] = (nodes[3 * i + k] - middle[k] + (displacement ? displacement[3 * i + k] * natural * share : 0)) / size;
    position.needsUpdate = true;
  }
  bend(1);
  const add = (index, build) => { if (!index.length) return; const g = new T.BufferGeometry(); g.setAttribute("position", position); g.setAttribute("color", paint); g.setIndex(new T.BufferAttribute(index, 1)); group.add(build(g)); };
  add(triangles, (g) => new T.Mesh(g, new T.MeshStandardMaterial({ vertexColors: true, flatShading: true, roughness: 0.75, metalness: 0, side: T.DoubleSide, polygonOffset: true, polygonOffsetFactor: 1, polygonOffsetUnits: 1 })));
  if (triangles.length && count <= 6000) {
    // Outline every element, leaving out the diagonals that only split a quad.
    const seen = new Map();
    for (let i = 0; i < triangles.length; i += 3) for (const [a, b] of [[0, 1], [1, 2], [2, 0]]) { const p = triangles[i + a], q = triangles[i + b], key = p < q ? `${p},${q}` : `${q},${p}`; seen.set(key, [p, q]); }
    add(Uint32Array.from([...seen.values()].flat()), (g) => new T.LineSegments(g, new T.LineBasicMaterial({ color: "#0d3b28", transparent: true, opacity: 0.16 })));
  }
  add(lines, (g) => new T.LineSegments(g, new T.LineBasicMaterial({ vertexColors: true })));
  // Bars need real thickness to be seen, so each one also gets a slim tube.
  const bars = [];
  if (lines.length && lines.length <= 4000) for (let i = 0; i < lines.length; i += 2) {
    const [a, b] = [lines[i], lines[i + 1]], tube = new T.Mesh(new T.CylinderGeometry(0.006, 0.006, 1, 10), new T.MeshStandardMaterial({ roughness: 0.5 }));
    tube.material.color.setRGB(...[0, 1, 2].map((k) => (color[3 * a + k] + color[3 * b + k]) / 2));
    bars.push({ a, b, tube });
    group.add(tube);
  }
  const from = new T.Vector3(), to = new T.Vector3(), up = new T.Vector3(0, 1, 0);
  function place() {
    for (const { a, b, tube } of bars) { from.fromBufferAttribute(position, a); to.fromBufferAttribute(position, b); tube.position.copy(from).lerp(to, 0.5); tube.scale.y = from.distanceTo(to) || 1e-6; tube.quaternion.setFromUnitVectors(up, to.sub(from).normalize()); }
  }
  place();
  if (!flat) group.rotation.x = -Math.PI / 2; // z is up in the model, y is up on screen.
  const sun = new T.DirectionalLight("#ffffff", 2.1);
  sun.position.set(1.5, 3, 2.5);
  scene.add(group, sun, new T.HemisphereLight("#ffffff", "#cfe9d8", 2.1));
  camera.position.copy(flat ? new T.Vector3(0, 0, 2.2) : new T.Vector3(-1.25, 0.95, 1.65));
  const orbit = new T.OrbitControls(camera, canvas);
  Object.assign(orbit, { enableZoom: false, enablePan: false });
  canvas.style.touchAction = "pan-y";
  // Zoom so that the model fills the picture from whichever side it is seen.
  const away = camera.position.length(), tilt = Math.asin(camera.position.y / away);
  let across = 0, tall = 0;
  for (let c = 0; c < 8; c++) {
    const [x, y, z] = [0, 1, 2].map((k) => (c >> k & 1 ? 0.5 : -0.5) * (high[k] - low[k]) / size);
    if (flat) { across = Math.max(across, Math.abs(x) / away); tall = Math.max(tall, Math.abs(y) / away); continue; }
    for (let turn = 0; turn < 6.28; turn += 0.2) {
      const u = x * Math.cos(turn) - y * Math.sin(turn), v = x * Math.sin(turn) + y * Math.cos(turn), depth = away - v * Math.cos(tilt) - z * Math.sin(tilt);
      across = Math.max(across, Math.abs(u) / depth); tall = Math.max(tall, Math.abs(z * Math.cos(tilt) - v * Math.sin(tilt)) / depth);
    }
  }
  let waiting = 0;
  function draw() {
    waiting = 0;
    const w = canvas.clientWidth, h = canvas.clientHeight, ratio = Math.min(2, devicePixelRatio || 1);
    if (!w) return;
    const r = studio();
    camera.aspect = w / h;
    camera.fov = 2 * Math.atan(1.06 * Math.max(tall, across / camera.aspect)) * 180 / Math.PI;
    camera.updateProjectionMatrix();
    if (!r) { canvas.width = w * ratio; canvas.height = h * ratio; paint2d(canvas, group, camera, position, color, triangles, lines, ratio); return; }
    r.setPixelRatio(ratio);
    r.setSize(w, h, false);
    r.render(scene, camera);
    canvas.width = r.domElement.width; canvas.height = r.domElement.height;
    canvas.getContext("2d").drawImage(r.domElement, 0, 0);
  }
  const ask = () => { waiting ||= requestAnimationFrame(draw); };
  orbit.addEventListener("change", ask);
  if (edit) {
    let down = null;
    canvas.addEventListener("pointerdown", (e) => { down = [e.clientX, e.clientY]; });
    canvas.addEventListener("click", (e) => {
      if (!down || Math.hypot(e.clientX - down[0], e.clientY - down[1]) > 5 || edit.locked()) return;
      const r = canvas.getBoundingClientRect(), hit = under((e.clientX - r.left) / r.width * 2 - 1, 1 - (e.clientY - r.top) / r.height * 2);
      if (!hit) return;
      const at = [0, 1, 2].map((k) => (nodes[3 * hit[0] + k] + nodes[3 * hit[1] + k] + nodes[3 * (hit[2] ?? hit[1]) + k]) / 3), value = values ? hit.reduce((sum, n) => sum + values[n], 0) / hit.length : null;
      const place = ["x", "y", "z"].map((axis, k) => `${axis} = ${show(Math.round(at[k] * 1e5) / 1e2)} mm`).join(", "), here = value === null ? "" : `${show(Number(value.toPrecision(3)))} ${unit ?? ""}`.trim();
      edit.pick({ item: {}, x: e.clientX, y: e.clientY, name: here ? `${here} here` : "This place", where: `3D model "${title}"; at (${place}) on the real object${here ? `; the value shown there is ${here}` : ""}` });
    });
  }
  /** The triangle or bar nearest to the viewer at a point of the picture. */
  function under(px, py) {
    group.updateMatrixWorld(true); camera.updateMatrixWorld(true);
    const p = new Float32Array(count * 3), v = new T.Vector3();
    for (let i = 0; i < count; i++) { v.fromBufferAttribute(position, i).applyMatrix4(group.matrixWorld).project(camera); p.set([v.x, v.y, v.z], 3 * i); }
    let best = null, near = Infinity;
    for (let i = 0; i < triangles.length; i += 3) {
      const [a, b, c] = [triangles[i], triangles[i + 1], triangles[i + 2]], side = (m, n) => (p[3 * n] - p[3 * m]) * (py - p[3 * m + 1]) - (p[3 * n + 1] - p[3 * m + 1]) * (px - p[3 * m]), s = [side(a, b), side(b, c), side(c, a)], depth = (p[3 * a + 2] + p[3 * b + 2] + p[3 * c + 2]) / 3;
      if ((s.every((n) => n >= 0) || s.every((n) => n <= 0)) && depth < near) { near = depth; best = [a, b, c]; }
    }
    if (best) return best;
    near = 0.04;
    for (let i = 0; i < lines.length; i += 2) {
      const [a, b] = [lines[i], lines[i + 1]], dx = p[3 * b] - p[3 * a], dy = p[3 * b + 1] - p[3 * a + 1], t = Math.min(1, Math.max(0, ((px - p[3 * a]) * dx + (py - p[3 * a + 1]) * dy) / (dx * dx + dy * dy || 1))), away = Math.hypot(px - p[3 * a] - t * dx, py - p[3 * a + 1] - t * dy);
      if (away < near) { near = away; best = [a, b]; }
    }
    return best;
  }
  fit(canvas, ask);
  let control = null;
  if (most) {
    const range = el("input", { type: "range", min: 0, max: 3, step: 0.05, value: 1, ariaLabel: "How much to exaggerate the movement" }), note = el("output");
    const update = () => { const share = Number(range.value); range.style.setProperty("--at", `${share / 3 * 100}%`); note.textContent = share ? `Movement × ${show(natural * share)}` : "No movement"; bend(share); place(); ask(); };
    range.oninput = update;
    update();
    control = el("div", { className: "play" }, range, note);
  }
  return figure(title, canvas, s ? legend(s, unit) : null, control);
}

function sketch({ title, shapes }) {
  const box = el("div", { className: "chart sketch" }), xs = [], ys = [];
  for (const { type, at } of shapes) {
    if (type === "circle") { xs.push(at[0] - at[2], at[0] + at[2]); ys.push(at[1] - at[2], at[1] + at[2]); } else if (type === "rect") { xs.push(at[0], at[0] + at[2]); ys.push(at[1], at[1] + at[3]); }
    else { xs.push(at[0]); ys.push(at[1]); if (at.length > 2) { xs.push(at[2]); ys.push(at[3]); } }
  }
  const x0 = Math.min(...xs), x1 = Math.max(...xs), y0 = Math.min(...ys), y1 = Math.max(...ys);
  fit(box, (w) => {
    const wide = x1 - x0 || 1, tall = y1 - y0 || wide * 0.2, k = Math.min((w - 130) / wide, 360 / tall), h = tall * k + 80, ox = (w - wide * k) / 2, px = (x) => ox + (x - x0) * k, py = (y) => h - 40 - (y - y0) * k;
    const pic = svg("svg", { viewBox: `0 0 ${w} ${h}`, width: w, height: h, role: "img", "aria-label": title });
    for (const s of shapes) {
      const a = s.at, cls = `${s.tone || "plain"}${s.fill ? " full" : ""}`;
      if (s.type === "line" || s.type === "arrow") {
        const [p, q, r, t] = [px(a[0]), py(a[1]), px(a[2]), py(a[3])], angle = Math.atan2(t - q, r - p);
        pic.append(svg("line", { x1: p, y1: q, x2: r, y2: t, class: cls }));
        if (s.type === "arrow") pic.append(svg("path", { d: `M${r} ${t}L${r - 11 * Math.cos(angle - 0.42)} ${t - 11 * Math.sin(angle - 0.42)}L${r - 11 * Math.cos(angle + 0.42)} ${t - 11 * Math.sin(angle + 0.42)}Z`, class: `${cls} head` }));
        if (s.text) pic.append(svg("text", { x: (p + r) / 2, y: (q + t) / 2 - 8, "text-anchor": "middle" }, s.text));
      } else if (s.type === "rect") { pic.append(svg("rect", { x: px(a[0]), y: py(a[1] + a[3]), width: a[2] * k, height: Math.max(1, a[3] * k), rx: 3, class: cls })); if (s.text) pic.append(svg("text", { x: px(a[0] + a[2] / 2), y: py(a[1] + a[3] / 2) + 5, "text-anchor": "middle" }, s.text)); }
      else if (s.type === "circle") { pic.append(svg("circle", { cx: px(a[0]), cy: py(a[1]), r: Math.max(2, a[2] * k), class: cls })); if (s.text) pic.append(svg("text", { x: px(a[0]), y: py(a[1]) + 5, "text-anchor": "middle" }, s.text)); }
      else pic.append(svg("text", { x: px(a[0]), y: py(a[1]) + 5, "text-anchor": px(a[0]) < w * 0.12 ? "start" : px(a[0]) > w * 0.88 ? "end" : "middle" }, s.text));
    }
    box.replaceChildren(pic);
  });
  return figure(title, box);
}

const LAYERS = { steel: ["#10291d", 0.45], outline: ["#10291d", 0.45], thin: ["#54705f", 0.18], hidden: ["#54705f", 0.22], center: ["#d1604a", 0.16], dim: ["#2b5fae", 0.16], hot: ["#d3452f", 0.3], cold: ["#2563c9", 0.3], pipe: ["#10291d", 0.4], signal: ["#7a4fc4", 0.2], text: ["#10291d", 0.2] };
const FILLS = { mint: "#c4f2d1", sky: "#cfe5ff", butter: "#fff0b3", peach: "#ffdcc7", lilac: "#e6dcff", rose: "#ffd6dc", paper: "#ffffff" };
/** The colour, line width and fill of one drawing item, shared by the screen and the PDF. */
export function look(item) { const [color, width] = LAYERS[item.l] ?? LAYERS.outline; return { color, width, fill: item.f === "ink" ? color : FILLS[item.f] ?? null }; }

/** Round a dragged value to a step a person would choose, and keep it within its limits. */
export function snap(value, input, start) {
  if (input?.choices) { const numbers = input.choices.filter((c) => typeof c === "number"); if (numbers.length) return numbers.reduce((a, b) => (Math.abs(b - value) < Math.abs(a - value) ? b : a)); }
  const size = Math.abs(start) || 1, ten = 10 ** Math.floor(Math.log10(size)), step = size / ten >= 5 ? ten / 10 : size / ten >= 2 ? ten / 20 : ten / 50, round = Number((Math.round(value / step) * step).toPrecision(6));
  return Math.min(input?.high ?? Infinity, Math.max(input?.low ?? 0, round));
}

const places = new Map(); // Where each drawing was left, so an update does not move it.
/** A drawing sheet that can be moved and zoomed. With `edit`, everything on it can be changed:
 *  edit.input(key) gives the value behind a size, edit.pick(what) is called for a click and edit.drag(what, value) after a size was dragged. */
export function sheet({ title, items, views = [] }, edit) {
  const pic = svg("svg", { class: "sheet", role: "img", "aria-label": title }), W = 420, H = 297, parts = [];
  let box = places.get(title) ?? { x: 0, y: 0, w: W };
  const apply = () => { box.w = Math.min(W, Math.max(40, box.w)); const h = box.w * H / W; box.x = Math.min(W - box.w, Math.max(0, box.x)); box.y = Math.min(H - h, Math.max(0, box.y)); pic.setAttribute("viewBox", `${box.x} ${box.y} ${box.w} ${h}`); pic.classList.toggle("near", box.w < W - 1); places.set(title, box); };
  const sizes = [], isSize = (i) => i.t === "text" && (i.i || i.n !== undefined);
  items.forEach((i, index) => {
    const { color, width, fill } = look(i), mine = [];
    let node;
    if (i.t === "poly") {
      const d = `${i.p.map(([x, y], k) => `${k ? "L" : "M"}${x} ${(H - y).toFixed(2)}`).join("")}${i.c ? "Z" : ""}`;
      node = svg("path", { d, stroke: color, "stroke-width": width, fill: i.c && fill ? fill : "none", ...(i.d ? { "stroke-dasharray": i.l === "center" ? "5 1.2 1.2 1.2" : "2 1.2" } : {}) });
      if (edit && !i.x0 && i.l !== "dim") mine.push(node, svg("path", { d, class: "hit", fill: i.c && fill ? "#fff0" : "none" }));
    } else if (i.t === "circle") {
      node = svg("circle", { cx: i.x, cy: H - i.y, r: i.r, stroke: color, "stroke-width": width, fill: fill ?? "none" });
      if (edit && !i.x0) mine.push(node, svg("circle", { cx: i.x, cy: H - i.y, r: i.r, class: "hit", fill: i.r < 12 ? "#fff0" : "none" }));
    } else {
      node = svg("text", { x: i.x, y: H - i.y, "font-size": i.z, "text-anchor": i.a, fill: color, ...(i.b ? { "font-weight": 700 } : {}), ...(i.r ? { transform: `rotate(${-i.r} ${i.x} ${H - i.y})` } : {}) }, i.s);
      if (edit && isSize(i)) {
        const spot = svg("g", { class: i.i ? "edit" : "edit loose", tabindex: 0, role: "button", "aria-label": `Change ${i.s}` }), wide = i.s.length * i.z * 0.56 + 3, left = i.a === "middle" ? i.x - wide / 2 : i.a === "end" ? i.x - wide + 1.5 : i.x - 1.5;
        spot.append(svg("rect", { x: left, y: H - i.y - i.z * 1.02, width: wide, height: i.z * 1.45, rx: 1.2, ...(i.r ? { transform: `rotate(${-i.r} ${i.x} ${H - i.y})` } : {}) }), node);
        spot.addEventListener("keydown", (event) => { if (event.key === "Enter" || event.key === " ") { event.preventDefault(); edit.pick(about(index, spot)); } });
        node = spot;
        mine.push(spot);
        if (i.u) sizes.push([i, index, spot]);
      } else if (edit && !i.x0) mine.push(node);
    }
    if (i.part) node.append(svg("title", {}, i.part));
    pic.append(...(mine.includes(node) ? mine : [node]));
    if (mine.length) { for (const m of mine) m.dataset.item = index; parts[index] = mine; }
  });

  /** What was clicked, in words that the AI can use: which view, what shape, and where on the real object. */
  function about(index, element, at) {
    const i = items[index], xs = i.t === "poly" ? i.p.map((p) => p[0]) : [i.x], ys = i.t === "poly" ? i.p.map((p) => p[1]) : [i.y], mid = [(Math.min(...xs) + Math.max(...xs)) / 2, (Math.min(...ys) + Math.max(...ys)) / 2], spot = i.u ? [(i.u[0] + i.v[0]) / 2, (i.u[1] + i.v[1]) / 2] : at ?? mid;
    const inside = ([x, y], b) => x >= b[0] && x <= b[2] && y >= b[1] && y <= b[3], v = views.filter((w) => inside(mid, w.box)).sort((p, q) => (p.box[2] - p.box[0]) * (p.box[3] - p.box[1]) - (q.box[2] - q.box[0]) * (q.box[3] - q.box[1]))[0];
    const real = v && ((p) => v.axes.map((axis, k) => `${axis} = ${show(Math.round(((p[k] - (k ? v.y : v.x)) / v.k) * 1e5) / 1e2)} mm`).join(", ")), wide = (n) => `${show(Math.round(n / v.k * 1e5) / 1e2)} mm`;
    const kind = i.t === "circle" ? `a circle${v ? ` ${wide(2 * i.r)} across` : ""}` : i.t === "text" ? (isSize(i) ? `the size "${i.s}"` : `the text "${i.s}"`) : i.c ? "a closed shape" : i.p.length === 2 ? `a line${v ? ` ${wide(Math.hypot(xs[1] - xs[0], ys[1] - ys[0]))} long` : ""}` : "a curve or outline";
    const near = items.filter((o) => o.t === "text" && o !== i && !o.x0).map((o) => [Math.hypot(o.x - spot[0], o.y - spot[1]), o.s]).sort((p, q) => p[0] - q[0]).slice(0, 4).map((o) => `"${o[1]}"`);
    const where = [`drawing "${title}"`, v?.title && `view "${v.title}"`, kind, i.part && `part of "${i.part}"`, i.u && v ? `measured from (${real(i.u)}) to (${real(i.v)}) along its dimension line` : v && (i.t === "poly" && i.p.length === 2 ? `from (${real(i.p[0])}) to (${real(i.p[1])})` : `centre at (${real(mid)}) on the real object`), near.length && `labels close by: ${near.join(", ")}`].filter(Boolean).join("; ");
    const links = i.part ? [...new Set(items.filter((o) => o.i && o.part === i.part).map((o) => o.i))] : [];
    return { item: i, links, element, where, name: i.part ? i.part[0].toUpperCase() + i.part.slice(1) : i.t === "circle" ? "This circle" : i.t === "text" ? i.s : "This line" };
  }

  // Sizes can be dragged by their ends.
  const grips = [];
  let drag = null;
  for (const [i, index, spot] of edit ? sizes : []) {
    const long = Math.hypot(i.v[0] - i.u[0], i.v[1] - i.u[1]), input = i.i ? edit.input(i.i) : null;
    if (long < 0.5) continue;
    for (const end of long > 9 ? ["u", "v"] : ["v"]) {
      const grip = svg("g", { class: `grip${i.i ? "" : " loose"}` });
      grip.append(svg("circle", { cx: i[end][0], cy: H - i[end][1], r: 4.2, class: "reach" }), svg("circle", { cx: i[end][0], cy: H - i[end][1], r: 1.5 }), svg("title", {}, "Drag to change this size"));
      grip.addEventListener("pointerdown", (e) => {
        if (edit.locked() || (e.button ?? 0) !== 0) return;
        e.preventDefault(); e.stopPropagation();
        grip.setPointerCapture(e.pointerId);
        const start = typeof input?.value === "number" ? input.value : i.n, sign = end === "v" ? 1 : -1, way = [(i.v[0] - i.u[0]) / long * sign, (i.v[1] - i.u[1]) / long * sign];
        const ghost = svg("g", { class: "ghost" });
        ghost.append(svg("line"), svg("rect", { rx: 1.6, height: 8 }), svg("text", { "font-size": 5, "text-anchor": "middle" }, ""));
        pic.append(ghost);
        pic.classList.add("dragging");
        drag = { grip, ghost, from: [e.clientX, e.clientY], start, way, end, i, index, spot, input, value: start, long };
      });
      grip.addEventListener("pointermove", (e) => {
        if (drag?.grip !== grip) return;
        const mm = box.w / pic.getBoundingClientRect().width, moved = (e.clientX - drag.from[0]) * mm * drag.way[0] - (e.clientY - drag.from[1]) * mm * drag.way[1], raw = drag.start * Math.max(0.02, (drag.long + moved) / drag.long);
        drag.value = snap(raw, drag.input, drag.start);
        const reach = drag.long * (drag.value / drag.start - 1), other = drag.end === "v" ? i.u : i.v, tip = [i[drag.end][0] + drag.way[0] * reach, i[drag.end][1] + drag.way[1] * reach], words = `${show(drag.value)} ${drag.input?.unit ?? i.un ?? ""}`.trim(), mid = [(tip[0] + other[0]) / 2, H - (tip[1] + other[1]) / 2];
        const [line, back, text] = drag.ghost.children;
        for (const [k, n] of Object.entries({ x1: other[0], y1: H - other[1], x2: tip[0], y2: H - tip[1] })) line.setAttribute(k, n);
        text.textContent = words;
        text.setAttribute("x", mid[0]); text.setAttribute("y", mid[1] - 4.4);
        back.setAttribute("x", mid[0] - words.length * 1.55 - 2); back.setAttribute("y", mid[1] - 10); back.setAttribute("width", words.length * 3.1 + 4);
        grip.setAttribute("transform", `translate(${tip[0] - i[drag.end][0]} ${i[drag.end][1] - tip[1]})`);
      });
      const end_ = (keep) => () => {
        if (drag?.grip !== grip) return;
        const d = drag;
        drag = null;
        d.ghost.remove();
        pic.classList.remove("dragging");
        grip.removeAttribute("transform");
        if (keep && d.value !== d.start) edit.drag(about(index, spot), d.value); else if (keep) edit.pick(about(index, spot));
      };
      grip.addEventListener("pointerup", end_(true));
      grip.addEventListener("pointercancel", end_(false));
      grips.push(grip);
    }
  }
  pic.append(...grips);

  if (edit) {
    // Light up the whole part under the pointer.
    let lit = [];
    /** What the pointer means where things overlap: a size first, then a named part, then whatever is on top. */
    const best = (e) => { const all = document.elementsFromPoint(e.clientX, e.clientY).map((n) => n.closest?.("[data-item]")).filter((n) => n && pic.contains(n)); return all.find((n) => n.matches(".edit")) ?? all.find((n) => items[n.dataset.item].part) ?? all[0]; };
    const light = (index) => { for (const n of lit) n.classList.remove("lit"); lit = []; if (index === undefined || edit.locked()) return; const part = items[index].part; items.forEach((o, k) => { if (parts[k] && (k === index || (part && o.part === part))) lit.push(...parts[k]); }); for (const n of lit) n.classList.add("lit"); };
    pic.addEventListener("pointerover", (e) => { if (e.pointerType === "mouse" && !drag) light(best(e)?.dataset.item); });
    pic.addEventListener("pointerleave", () => light());
    let down = null;
    pic.addEventListener("pointerdown", (e) => { down = { x: e.clientX, y: e.clientY, item: best(e) }; }, true);
    pic.addEventListener("click", (e) => {
      const d = down;
      down = null;
      if (!d?.item || drag || Math.hypot(e.clientX - d.x, e.clientY - d.y) > 5 || edit.locked()) return;
      const r = pic.getBoundingClientRect(), mm = box.w / r.width;
      light(d.item.dataset.item);
      edit.pick(about(Number(d.item.dataset.item), d.item, [box.x + (e.clientX - r.left) * mm, H - box.y - (e.clientY - r.top) * mm]));
    });
  }
  const zoom = (factor, x = 0.5, y = 0.5) => { const w = Math.min(W, Math.max(40, box.w * factor)); box = { x: box.x + (box.w - w) * x, y: box.y + (box.w - w) * H / W * y, w }; apply(); };
  const fingers = new Map();
  pic.addEventListener("pointerdown", (e) => { if (!e.target.closest(".edit") && (e.pointerType === "mouse" || box.w < W - 1 || fingers.size)) { if (e.pointerType !== "touch" || box.w < W - 1) pic.setPointerCapture(e.pointerId); } fingers.set(e.pointerId, [e.clientX, e.clientY]); });
  pic.addEventListener("pointermove", (e) => {
    const from = fingers.get(e.pointerId), size = pic.getBoundingClientRect();
    if (!from) return;
    const spread = () => { const [a, b] = [...fingers.values()]; return Math.hypot(a[0] - b[0], a[1] - b[1]); };
    if (fingers.size === 2) { const before = spread(); fingers.set(e.pointerId, [e.clientX, e.clientY]); const [a, b] = [...fingers.values()]; zoom(before / (spread() || 1), ((a[0] + b[0]) / 2 - size.left) / size.width, ((a[1] + b[1]) / 2 - size.top) / size.height); return; }
    if (box.w < W - 1) { box = { ...box, x: box.x - (e.clientX - from[0]) * box.w / size.width, y: box.y - (e.clientY - from[1]) * box.w / size.width }; apply(); }
    fingers.set(e.pointerId, [e.clientX, e.clientY]);
  });
  for (const name of ["pointerup", "pointercancel", "pointerleave"]) pic.addEventListener(name, (e) => fingers.delete(e.pointerId));
  pic.addEventListener("wheel", (e) => { if (!e.ctrlKey && !e.metaKey) return; e.preventDefault(); const r = pic.getBoundingClientRect(); zoom(e.deltaY > 0 ? 1.12 : 0.89, (e.clientX - r.left) / r.width, (e.clientY - r.top) / r.height); }, { passive: false });
  apply();
  const button = (text, label, act) => el("button", { type: "button", className: "round", textContent: text, ariaLabel: label, onclick: act });
  return el("figure", { className: "drawing" }, pic, edit ? el("figcaption", { className: "hint", textContent: "Click or tap anything on the drawing to change it, or drag the round ends of a size." }) : null, el("div", { className: "zoom" }, button("+", "Zoom in", () => zoom(0.7)), button("−", "Zoom out", () => zoom(1.43)), button("Fit", "Show the whole drawing", () => { box = { x: 0, y: 0, w: W }; apply(); })));
}

export function table({ title, columns, rows }) {
  const numeric = columns.map((_, i) => rows.every((r) => typeof r[i] === "number" || r[i] === ""));
  return figure(title, el("div", { className: "scroll" }, el("table", {}, el("thead", {}, el("tr", {}, ...columns.map((c, i) => el("th", { textContent: c, className: numeric[i] ? "number" : "" })))), el("tbody", {}, ...rows.map((r) => el("tr", {}, ...r.map((v, i) => el("td", { textContent: show(v), className: numeric[i] ? "number" : /^\S{1,24}$/.test(v) ? "whole" : "" }))))))));
}
export function steps(items) {
  return figure("Main steps", el("div", { className: "scroll" }, el("table", { className: "steps-table" }, el("tbody", {}, ...items.map((s) => el("tr", {}, el("td", {}, el("b", { textContent: s.name }), el("span", { textContent: s.formula })), el("td", { className: typeof s.value === "number" ? "number" : "", textContent: `${show(s.value)} ${s.unit}`.trim() })))))));
}
export function tiles(results, before = {}) {
  return el("div", { className: "tiles" }, ...results.map((r) => { const old = before[r.name]; return el("div", {}, el("span", { textContent: r.name }), el("b", {}, show(r.value), el("small", { textContent: r.unit ? ` ${r.unit}` : "" })), old !== undefined && show(old) !== show(r.value) ? el("em", { textContent: `was ${show(old)}` }) : null); }));
}
export function checks(list) {
  return el("ul", { className: "checks" }, ...list.map((c) => el("li", { className: c.passed ? "" : "bad" }, el("i", { textContent: c.passed ? "✓" : "✕", ariaLabel: c.passed ? "Passed" : "Failed" }), el("div", {}, el("b", { textContent: c.name }), c.detail ? el("span", { textContent: c.detail }) : null))));
}
export function assumptions(list) {
  return el("div", { className: "assumed" }, el("b", { textContent: "Assumed" }), el("ul", {}, ...list.map((a) => el("li", { textContent: a.text }))));
}

/** Everything one run showed, as a page element. */
export function output(items) {
  const of = (kind) => items.filter((i) => i.kind === kind), pictures = { plot, heatmap, mesh, sketch, sheet, table };
  return el("div", { className: "output" },
    of("result").length ? tiles(of("result")) : null,
    ...items.filter((i) => pictures[i.kind]).map((i) => draw(i)),
    of("step").length ? steps(of("step")) : null,
    of("check").length ? checks(of("check")) : null,
    of("assume").length ? assumptions(of("assume")) : null);
}

/** Draw one picture. A problem with one never hides the others. */
export function draw(item, edit) {
  try { return { plot, heatmap, mesh, sketch, sheet, table }[item.kind](item, edit); } catch (error) { console.error(error); return el("p", { className: "bad", textContent: `"${item.title}" could not be drawn in this browser.` }); }
}
