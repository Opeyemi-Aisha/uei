// Shows the AI's Markdown as page elements. Text is never treated as HTML.
const el = (tag, ...children) => { const node = document.createElement(tag); node.append(...children); return node; };

function inline(text) {
  const parts = [];
  let last = 0;
  for (const m of text.matchAll(/\*\*(.+?)\*\*|`([^`]+)`|(?<![\w*])\*([^*\s][^*]*?)\*(?![\w*])/g)) {
    parts.push(text.slice(last, m.index), el(m[1] ? "strong" : m[2] ? "code" : "em", m[1] ?? m[2] ?? m[3]));
    last = m.index + m[0].length;
  }
  return [...parts, text.slice(last)];
}

// Some models write H$_2$ or $CO_2$ whatever they are told.
const DOWN = "₀₁₂₃₄₅₆₇₈₉", UP = "⁰¹²³⁴⁵⁶⁷⁸⁹", small = (set) => (_, a, b) => (a ?? b).replace(/\d/g, (d) => set[d]);
const plain = (text) => text.replace(/\$([^$\n]{1,60})\$/g, (all, m) => (/[_^\\]/.test(m) ? m.replace(/\\(?:text|mathrm|mathbf)\{([^}]*)\}/g, "$1").replace(/_(?:\{(\d+)\}|(\d))/g, small(DOWN)).replace(/\^(?:\{(\d+)\}|(\d))/g, small(UP)).replace(/\\circ/g, "°").replace(/\^°/g, "°").replace(/\\times/g, "×").replace(/\\(?:approx|sim)/g, "≈").replace(/\\geq?/g, "≥").replace(/\\leq?/g, "≤").replace(/\\%/g, "%").replace(/\\[,; ]/g, " ") : all));

export function words(text) {
  text = plain(text);
  const out = document.createDocumentFragment(), lines = text.replace(/\r/g, "").split("\n");
  const cells = (line) => line.trim().replace(/^\||\|$/g, "").split("|").map((c) => c.trim());
  for (let i = 0; i < lines.length;) {
    const line = lines[i];
    if (!line.trim()) { i++; continue; }
    if (/^```/.test(line)) {
      const start = ++i;
      while (i < lines.length && !/^```/.test(lines[i])) i++;
      out.append(el("pre", lines.slice(start, i++).join("\n")));
    } else if (/^#{1,6}\s/.test(line)) { out.append(el("h3", ...inline(line.replace(/^#+\s+/, "")))); i++; }
    else if (/^\s*([-*•]|\d+[.)])\s/.test(line)) {
      const list = el(/^\s*\d/.test(line) ? "ol" : "ul");
      while (i < lines.length && /^\s*([-*•]|\d+[.)])\s/.test(lines[i])) list.append(el("li", ...inline(lines[i++].replace(/^\s*([-*•]|\d+[.)])\s+/, ""))));
      out.append(list);
    } else if (line.includes("|") && /^[\s|:-]+$/.test(lines[i + 1] ?? "") && lines[i + 1].includes("-")) {
      const table = el("table", el("thead", el("tr", ...cells(line).map((c) => el("th", ...inline(c)))))), body = el("tbody");
      for (i += 2; i < lines.length && lines[i].includes("|"); i++) body.append(el("tr", ...cells(lines[i]).map((c) => el("td", ...inline(c)))));
      table.append(body);
      const scroll = el("div", table);
      scroll.className = "scroll";
      out.append(scroll);
    } else {
      const start = i;
      while (i < lines.length && lines[i].trim() && !/^(#{1,6}\s|```|\s*([-*•]|\d+[.)])\s)/.test(lines[i])) i++;
      if (i === start) i++;
      out.append(el("p", ...inline(lines.slice(start, i).join(" "))));
    }
  }
  return out;
}
