"use strict";
const $ = s => document.querySelector(s), NS = "http://www.w3.org/2000/svg";
const S = { view: "market", key: null, over: null, metric: "revenue", polling: false };
// All text goes in through textContent, so nothing from the internet can run here.
function el(tag, attrs = {}, ...kids) {
  const e = document.createElement(tag);
  for (const [k, v] of Object.entries(attrs)) { if (v == null || v === false) continue; k.startsWith("on") ? e.addEventListener(k.slice(2), v) : k === "class" ? e.className = v : e.setAttribute(k, v === true ? "" : v); }
  for (const c of kids.flat()) if (c != null && c !== false) e.append(c);
  return e;
}
function sv(tag, attrs = {}, text) { const e = document.createElementNS(NS, tag); for (const [k, v] of Object.entries(attrs)) e.setAttribute(k, v); if (text != null) e.textContent = text; return e; }
async function api(path, body) {
  const r = await fetch(path, body ? { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body) } : {});
  const j = await r.json().catch(() => ({ error: "No answer from the app." }));
  if (!r.ok) throw new Error(j.error || "Something went wrong.");
  return j;
}
const money = (v, c = "$") => { if (v == null) return "–"; const a = Math.abs(v), s = v < 0 ? "−" : ""; for (const [d, u] of [[1e12, "T"], [1e9, "B"], [1e6, "M"], [1e3, "K"]]) if (a >= d) return s + c + (a / d).toFixed(a / d >= 100 ? 0 : 1) + u; return s + c + a.toFixed(0); };
const pct = (n, o) => !o || o < 0 || n == null ? null : 100 * (n / o - 1);
const pctText = p => p == null ? "–" : Math.abs(p) > 999 ? (p > 0 ? "over +999%" : "–") : (p > 0 ? "+" : p < 0 ? "−" : "") + Math.abs(p).toFixed(0) + "%";
const change = (n, o) => { const p = pct(n, o); return el("span", { class: p > .5 ? "up" : p < -.5 ? "down" : "" }, (p > .5 ? "▲ " : p < -.5 ? "▼ " : "") + pctText(p)); };
const readingChange = r => { if (r.unit !== "%" || r.prev == null) return change(r.value, r.prev); const d = r.value - r.prev; return el("span", {}, (d > .05 ? "▲ +" : d < -.05 ? "▼ −" : "") + Math.abs(d).toFixed(1) + " points"); };
const val = r => r.unit === "USD" ? money(r.value) : r.unit === "EUR" ? money(r.value, "€") : r.unit === "%" ? r.value.toFixed(1) + "%" : Math.round(r.value).toLocaleString() + " " + (Math.round(r.value) === 1 ? r.unit.replace(/s$/, "") : r.unit);
const day = s => new Date(s).toLocaleDateString(undefined, { year: "numeric", month: "short", day: "numeric" });
const link = (url, text) => !/^https?:\/\//.test(url || "") ? text : el("a", { href: url, target: "_blank", rel: "noreferrer noopener"}, text);
// What each panel shows and how to read it, behind the "How to read" button beside its title.
const GUIDE = {
  "The whole economy": "Listed companies are only part of the picture. Here every dollar one group borrows is a dollar another group lends. Bars to the right are money added, bars to the left are money taken out. The parts overlap: a household that buys a fund appears as a buyer, and so does the fund when it buys shares. So do not add the panels together.",
  "Every company on one map": "Each box is one company, grouped by sector. A bigger box means more dollars. The color shows the change on the year before: the stronger the color, the bigger the rise or fall. Use the buttons to size the boxes by investment, sales or cash paid to shareholders. Click a company to see its figures, or a sector's name to see only that sector. This is money companies spent or earned, not their share prices.",
  "Where companies' cash goes": "Each band runs from a sector on the left to what its companies spent money on, on the right. A band twice as thick is twice as many dollars. It shows spending only, so nothing here says where the money came from.",
  "Sectors gaining and losing ground": "Add up everything companies invested, then ask what part each sector made up. +5 points means a sector went from, say, 20% to 25% of the total. A sector can lose ground while spending more, if the others grew faster.",
  "By type of money": "Totals across every company counted here. Investment is money spent to grow: equipment, research and acquisitions. Buybacks and dividends go to shareholders. Borrowing is money coming in, and repayments are money going out.",
  "The mood on the economy": "The news index scores the wording of economic articles in US newspapers: above 0 is more positive than usual, below 0 more negative. The household index comes from a monthly survey about personal finances and business conditions. They often disagree, because people's own costs and jobs can feel different from the headlines.",
  "What people are posting": "A small sample of public posts, each judged favorable or unfavorable by the built-in AI. This is the least reliable part of the app: treat it as color, not evidence.",
  "Fund managers buying and selling": "Large US fund managers report their holdings every quarter, up to 45 days late. Net buying is the shares they added minus the shares they sold, at the latest price. It shows what they did last quarter, not what they are doing now.",
  "Company insiders buying and selling": "Directors and officers must report their trades. Selling is common because many are paid in shares. Buying with their own money is rarer, so it is usually the more telling side.",
  "Biggest changes by company": "The largest moves in dollars, so big companies lead the list. Check the percentage to see whether a move is large for that company.",
  "Sector amounts": "Investment here means equipment, research and acquisitions added together. Share is that sector's part of the total.",
  "The wider economy": "Government, banking, trade and futures figures from official sources. Each measures something different, so they cannot be added together.",
  "Estimates": "The solid line is what the company filed. The dashed line is this app's middle estimate, and the shaded area is the range it expects. Real results should land inside the range about 8 times in 10.",
  "Chances for the next four quarters": "85% means that in past tests, things given about that chance happened roughly 85 times in 100. Compare it with the usual rate: a chance close to the usual rate says little about this company.",
  "Valuation": "How the share price compares with what the company earns. A higher multiple means buyers pay more for each dollar, often because they expect growth. The sector's middle value gives you something to compare with.",
  "Money in and out": "Twelve months of filed results against the twelve before. Operating income is what is left of sales after running costs. Operating cash flow is the cash that actually came in from the business.",
  "Early signals": "Hiring, research, contracts and similar activity that can come before spending shows up in results. They are hints, not dollar flows.",
  "Other money flows": "Money measured by other sources, such as government contracts. Each stands alone.",
  "How well it does": "Better than the usual rate by 0% would mean the predictions add nothing. Years it was better shows whether that held up each year or came from one lucky one.",
};
const TERMS = {
  "Equipment and buildings": "Money spent on things that last, such as factories, data centers and machines. Also called capital expenditure.", "Research and development": "Spending on new products and technology.", "Acquisitions and strategic stakes": "Money spent buying other companies or large stakes in them.", "Acquisitions": "Money spent buying other companies.",
  "Share buybacks": "A company buying its own shares, which hands cash to shareholders.", "Dividends": "Cash paid to shareholders.", "New long-term borrowing": "Money raised through loans and bonds that run for more than a year.", "Long-term debt repaid": "Money used to pay back loans and bonds.",
  "Revenue": "Everything customers paid, before any costs. Also called sales.", "Sales": "Everything customers paid, before any costs. Also called revenue.", "Operating income": "What is left of sales after the costs of running the business, before interest and tax.", "Operating margin": "Operating income as a share of sales.", "Net income": "Profit after all costs, interest and tax.", "Net margin": "Net income as a share of sales.",
  "Operating cash flow": "Cash that came in from the business itself.", "Free cash flow": "Operating cash flow minus spending on equipment and buildings.", "Price to profit, last 12 months": "Market value divided by net income. 20× means buyers pay $20 for each $1 of yearly profit.", "Company value to sales": "Market value plus debt, minus cash, divided by sales.",
  "Company value to operating income": "Market value plus debt, minus cash, divided by operating income.", "Free cash flow as a share of market value": "What the business generates in cash each year for every $100 of market value.", "Low": "Results should come in above this about 9 times in 10.", "High": "Results should come in below this about 9 times in 10.", "Base": "This app's middle estimate.",
};
const term = c => { if (typeof c !== "string" || !TERMS[c]) return c; const t = el("span", { class: "term", tabindex: 0 }, c); tip(t, TERMS[c]); return t; };
const HALF = new Set(["Sectors gaining and losing ground", "By type of money", "Sector amounts", "Fund managers buying and selling", "Company insiders buying and selling", "Latest filings", "Money in and out", "Valuation", "Average chance by sector", "Notifications", "Follow a company", "What each kind of file does", "Who is buying", "Where the money goes"]);
function card(title, sub, ...kids) {
  const g = GUIDE[title] && el("p", { class: "guide", hidden: true }, GUIDE[title]);
  const b = g && el("button", { type: "button", class: "how noprint", "aria-expanded": "false", onclick: () => { g.hidden = !g.hidden; b.setAttribute("aria-expanded", String(!g.hidden)); } }, "How to read");
  return el("section", { class: "card" + (HALF.has(title) ? " half" : "") }, title && el("div", { class: "top" }, el("h2", {}, title), b), g, sub && el("p", { class: "sub" }, sub), ...kids);
}
const kpis = list => el("div", { class: "kpis" }, list.filter(Boolean).map(([label, value, chg, note]) => el("div", { class: "kpi" }, el("span", {}, term(label)), el("b", { class: /^[A-Z][a-z]/.test(value) ? "word" : null }, value), chg ? el("div", {}, chg) : null, note && el("span", {}, note))));
function table(cols, rows) { return el("div", { class: "scroll" }, el("table", {}, el("thead", {}, el("tr", {}, cols.map(c => el("th", { class: c[1] ? "n" : null, scope: "col" }, term(c[0]))))), el("tbody", {}, rows.map(r => el("tr", {}, r.map((c, i) => el("td", { class: cols[i][1] ? "n" : null }, i ? c : term(c)))))))); }
function tip(node, text) {
  const show = e => { const t = $("#tip"); t.textContent = typeof text === "function" ? text(e) : text; t.hidden = false; const b = node.getBoundingClientRect(), x = e.clientX || b.left + b.width / 2, y = e.clientY || b.top; t.style.left = Math.max(8, Math.min(x + 14, innerWidth - t.offsetWidth - 8)) + "px"; t.style.top = (y + 18 + t.offsetHeight > innerHeight ? y - t.offsetHeight - 12 : y + 18) + "px"; };
  node.addEventListener("pointermove", show); node.addEventListener("focus", show);
  for (const n of ["pointerleave", "blur"]) node.addEventListener(n, () => { $("#tip").hidden = true; });
}

/* ---------- charts ---------- */
function shareBars(sectors) {      // diverging: which sectors gained or lost share of all investment
  const W = 540, rh = 26, L = 178, H = sectors.length * rh + 8, m = Math.max(1, ...sectors.map(s => Math.abs(s.share_change))), mid = L + (W - L) / 2, k = ((W - L) / 2 - 44) / m;
  const g = sv("svg", { viewBox: `0 0 ${W} ${H}`, role: "img", "aria-label": "Change in each sector's share of company investment" });
  g.append(sv("line", { x1: mid, x2: mid, y1: 0, y2: H, stroke: "var(--axis)" }));
  sectors.forEach((s, i) => {
    const y = i * rh + 4, w = Math.max(1, Math.abs(s.share_change) * k), pos = s.share_change >= 0, r = Math.min(4, w), h = 16;
    const row = sv("g", { tabindex: 0 });
    row.append(sv("rect", { x: 0, y: y - 4, width: W, height: rh, fill: "transparent" }), sv("text", { x: L - 10, y: y + 12, "text-anchor": "end", class: "v" }, s.sector));
    row.append(sv("path", { d: pos ? `M${mid},${y}h${w - r}a${r},${r} 0 0 1 ${r},${r}v${h - 2 * r}a${r},${r} 0 0 1 ${-r},${r}h${-(w - r)}z` : `M${mid},${y}h${-(w - r)}a${r},${r} 0 0 0 ${-r},${r}v${h - 2 * r}a${r},${r} 0 0 0 ${r},${r}h${w - r}z`, fill: pos ? "var(--rise)" : "var(--neg)" }));
    row.append(sv("text", { x: pos ? mid + w + 6 : mid - w - 6, y: y + 12, "text-anchor": pos ? "start" : "end" }, (Math.abs(s.share_change) < .05 ? "" : pos ? "+" : "−") + Math.abs(s.share_change).toFixed(1)));
    tip(row, `${s.sector}\nInvested ${money(s.invest)}, ${pctText(pct(s.invest, s.invest_before))} on the year before\nShare ${s.share.toFixed(1)}%, ${s.companies} companies`);
    g.append(row);
  });
  return g;
}
const USES = [["capex", "Equipment, buildings"], ["rnd", "Research"], ["acquisitions", "Acquisitions"], ["buybacks", "Share buybacks"], ["dividends", "Dividends"]];
function flowMap(sectors) {        // sector -> what its companies spent cash on
  const total = s => USES.reduce((a, [m]) => a + Math.max(0, s.flows[m]?.[0] || 0), 0);
  let list = [...sectors].map(s => ({ name: s.sector, f: USES.map(([m]) => Math.max(0, s.flows[m]?.[0] || 0)), t: total(s) })).filter(s => s.t > 0).sort((a, b) => b.t - a.t);
  const rest = list.slice(9); list = list.slice(0, 9);
  if (rest.length) list.push({ name: `Other (${rest.length} sectors)`, f: USES.map((_, i) => rest.reduce((a, r) => a + r.f[i], 0)), t: rest.reduce((a, r) => a + r.t, 0) });
  const W = 1100, H = 460, gap = 12, sum = list.reduce((a, s) => a + s.t, 0), k = (H - gap * (list.length - 1)) / sum, x0 = 190, x1 = W - 230, nw = 10;
  const g = sv("svg", { viewBox: `0 0 ${W} ${H}`, role: "img", "aria-label": "What each sector's companies spent cash on" }), links = sv("g"), nodes = sv("g");
  const uses = USES.map(([, n], i) => ({ n, t: list.reduce((a, s) => a + s.f[i], 0) })), ug = (H - sum * k) / Math.max(1, uses.length - 1); let y = 0;
  uses.forEach(u => { u.y = y; u.c = y; y += u.t * k + ug; }); y = 0;
  const hot = f => links.childNodes.forEach(p => { const on = !f || f(p); p.style.fill = f && on ? "var(--linkhot)" : "var(--link)"; p.style.opacity = on ? 1 : .35; });
  list.forEach((s, si) => {
    let c = y;
    s.f.forEach((v, i) => {
      if (v <= 0) return; const h = v * k, u = uses[i], a = x0 + nw, b = x1, m = (a + b) / 2;
      const p = sv("path", { d: `M${a},${c}C${m},${c} ${m},${u.c} ${b},${u.c}v${h}C${m},${u.c + h} ${m},${c + h} ${a},${c + h}z`, fill: "var(--link)", "data-s": si, "data-u": i });
      tip(p, `${s.name} → ${u.n}\n${money(v)} in the last 12 months`); p.addEventListener("pointerenter", () => hot(q => q === p)); p.addEventListener("pointerleave", () => hot());
      links.append(p); c += h; u.c += h;
    });
    const n = sv("g", { tabindex: 0 }), h = s.t * k, my = y + h / 2;
    n.append(sv("rect", { x: x0, y, width: nw, height: Math.max(1, h), fill: "var(--s1)", rx: 2 }), sv("text", { x: x0 - 8, y: my + 4, "text-anchor": "end", class: "v" }, s.name));
    tip(n, `${s.name}\n${money(s.t)} spent across these uses`); n.addEventListener("pointerenter", () => hot(q => +q.dataset.s === si)); n.addEventListener("pointerleave", () => hot()); nodes.append(n); y += h + gap;
  });
  uses.forEach((u, i) => { const n = sv("g", { tabindex: 0 }), h = u.t * k; n.append(sv("rect", { x: x1, y: u.y, width: nw, height: Math.max(1, h), fill: "var(--s1)", rx: 2 }), sv("text", { x: x1 + nw + 8, y: u.y + h / 2 - 2, class: "v" }, u.n), sv("text", { x: x1 + nw + 8, y: u.y + h / 2 + 14 }, money(u.t))); n.addEventListener("pointerenter", () => hot(q => +q.dataset.u === i)); n.addEventListener("pointerleave", () => hot()); tip(n, `${u.n}\n${money(u.t)} in the last 12 months`); nodes.append(n); });
  g.append(links, nodes); return g;
}
function estimateChart(f) {
  const h = f.history.slice(-12), q = f.quarters, W = 1100, H = 320, L = 62, R = 70, T = 14, B = 30, all = [...h.map(p => p.val), ...q.flatMap(p => [p.low, p.high]), 0];
  const raw = (Math.max(...all) - Math.min(...all)) / 4 || 1, mag = 10 ** Math.floor(Math.log10(raw)), step = [1, 2, 2.5, 5, 10].map(x => x * mag).find(x => x >= raw), lo = Math.floor(Math.min(...all) / step) * step, hi = Math.ceil(Math.max(...all) / step) * step;
  const n = h.length + q.length, x = i => L + i * (W - L - R) / (n - 1), y = v => T + (hi - v) / (hi - lo) * (H - T - B), g = sv("svg", { viewBox: `0 0 ${W} ${H}`, role: "img", "aria-label": "Filed results and estimates" });
  for (let v = lo; v <= hi + step / 2; v += step) g.append(sv("line", { x1: L, x2: W - R, y1: y(v), y2: y(v), stroke: Math.abs(v) < step / 1e6 ? "var(--axis)" : "var(--grid)" }), sv("text", { x: L - 8, y: y(v) + 4, "text-anchor": "end" }, money(Math.abs(v) < step / 1e6 ? 0 : v)));
  const j = h.length - 1, last = h[j], band = [[x(j), last.val, last.val], ...q.map((p, i) => [x(j + 1 + i), p.low, p.high])];
  g.append(sv("path", { d: "M" + band.map(b => `${b[0]},${y(b[2])}`).join("L") + "L" + [...band].reverse().map(b => `${b[0]},${y(b[1])}`).join("L") + "Z", fill: "var(--s1)", opacity: .14 }));
  const line = (pts, dash) => sv("path", { d: "M" + pts.join("L"), fill: "none", stroke: "var(--s1)", "stroke-width": 2, "stroke-linejoin": "round", "stroke-linecap": "round", ...(dash ? { "stroke-dasharray": "2 5" } : {}) });
  g.append(line(h.map((p, i) => `${x(i)},${y(p.val)}`)), line([`${x(j)},${y(last.val)}`, ...q.map((p, i) => `${x(j + 1 + i)},${y(p.base)}`)], true));
  g.append(sv("line", { x1: x(j), x2: x(j), y1: T, y2: H - B, stroke: "var(--axis)" }), sv("circle", { cx: x(j), cy: y(last.val), r: 4.5, fill: "var(--s1)", stroke: "var(--surface)", "stroke-width": 2 }), sv("text", { x: x(j) - 8, y: T + 8, "text-anchor": "end" }, "Filed"), sv("text", { x: x(j) + 8, y: T + 8 }, "Estimated"));
  const e = q[q.length - 1]; g.append(sv("text", { x: x(n - 1) + 8, y: y(e.base) + 4, class: "v" }, money(e.base)));
  const pts = [...h.map(p => ({ d: p.end, t: `Filed: ${money(p.val)}` })), ...q.map(p => ({ d: p.end, t: `Estimate: ${money(p.base)}\nRange: ${money(p.low)} to ${money(p.high)}` }))];
  const lab = d => new Date(d + "T12:00").toLocaleDateString(undefined, { month: "short", year: "2-digit" });
  pts.forEach((p, i) => { if (f.yearly || (n - 1 - i) % 3 === 0) g.append(sv("text", { x: x(i), y: H - 8, "text-anchor": "middle" }, lab(p.d))); });
  const cross = sv("line", { y1: T, y2: H - B, stroke: "var(--ink2)", visibility: "hidden" }), hit = sv("rect", { x: L, y: T, width: W - L - R, height: H - T - B, fill: "transparent" });
  tip(hit, ev => { const b = g.getBoundingClientRect(), i = Math.max(0, Math.min(n - 1, Math.round(((ev.clientX - b.left) / b.width * W - L) / (W - L - R) * (n - 1)))); cross.setAttribute("x1", x(i)); cross.setAttribute("x2", x(i)); cross.setAttribute("visibility", "visible"); return `${f.yearly ? "Year" : "Quarter"} to ${day(pts[i].d + "T12:00")}\n${pts[i].t}`; });
  hit.addEventListener("pointerleave", () => cross.setAttribute("visibility", "hidden")); g.append(cross, hit); return g;
}

// Squarified treemap: boxes in proportion to their value, kept as close to square as possible.
function tiles(items, x, y, w, h, val) {
  const out = [], list = items.filter(i => val(i) > 0).sort((a, b) => val(b) - val(a)); let left = list.reduce((a, i) => a + val(i), 0), k = left ? w * h / left : 0, i = 0;
  while (i < list.length && w > .1 && h > .1) {
    const side = Math.min(w, h); let row = [], sum = 0, worst = Infinity;
    while (i < list.length) {
      const a = val(list[i]) * k, s = sum + a, hi = Math.max(a, ...row.map(r => r.a)), lo = Math.min(a, ...row.map(r => r.a)), q = Math.max(side * side * hi / (s * s), s * s / (side * side * lo));
      if (q > worst) break; row.push({ item: list[i++], a }); sum = s; worst = q;
    }
    const t = sum / side; let p = 0;
    for (const r of row) { const l = r.a / t; out.push(w >= h ? { item: r.item, x, y: y + p, w: t, h: l } : { item: r.item, x: x + p, y, w: l, h: t }); p += l; }
    if (w >= h) { x += t; w -= t; } else { y += t; h -= t; }
  }
  return out;
}
const SIZES = { invest: ["Investment", "invested in equipment, research and acquisitions"], sales: ["Sales", "sold"], paid: ["Paid to shareholders", "paid out in buybacks and dividends"] };
function shade(p) {      // grey when unchanged, full strength at 50% or more
  if (p == null) return ["var(--flat)", false]; const s = Math.min(1, Math.abs(p) / 50);
  return [`color-mix(in oklab, var(${p < 0 ? "--mapneg" : "--maprise"}) ${Math.round(12 + 88 * s)}%, var(--flat))`, s > .45];
}
function atlas(r) {
  const box = el("div"), side = el("div", { class: "side", role: "status" }), bar = el("div", { class: "row", style: "justify-content:space-between" }), M = r.map, dark = document.documentElement.dataset.theme === "dark";
  const find = el("input", { type: "text", placeholder: "Find on the map", "aria-label": "Find a company on the map", style: "width:150px" });
  let by = S.mapBy || "invest", only = S.mapSec || "", picked = null;
  const tot = () => M.filter(c => !only || c.s === only).reduce((a, c) => a + c[by][0], 0);
  const speak = c => {
    picked = c; box.querySelectorAll("rect.on").forEach(n => n.classList.remove("on")); box.querySelector(`rect[data-t="${CSS.escape(c.t)}"]`)?.classList.add("on");
    const [now, old] = c[by], p = pct(now, old), ps = pct(c.sales[0], c.sales[1]), all = tot();
    const says = `${c.n} ${SIZES[by][1].startsWith("sold") ? "sold " + money(now) + " of goods and services" : SIZES[by][1].replace(/^(\w+)/, "$1 " + money(now))} in the 12 months to ${day2(c.e)}` + (p == null ? "." : `, ${p >= 0 ? "up" : "down"} ${Math.abs(p) > 999 ? "more than tenfold" : Math.abs(p).toFixed(0) + "%"} on the year before.`) + (all ? ` That is ${(100 * now / all) < .1 ? "less than 0.1" : (100 * now / all).toFixed(1)}% of ${only ? "its sector" : "everything on the map"}.` : "") + (by === "invest" && p != null && ps != null ? ` Its sales ${ps >= 0 ? "rose" : "fell"} ${Math.abs(ps).toFixed(0)}%, so investment ${p > ps ? "grew faster than" : "did not keep up with"} sales.` : "");
    side.replaceChildren(el("div", {}, el("h3", {}, `${c.n} (${c.t})`), el("p", { class: "sub" }, c.s)), el("p", {}, says),
      table([["Item"], ["12 months", 1], ["Change", 1]], [["Investment", c.invest], ["Sales", c.sales], ["Operating income", c.profit], ["Paid to shareholders", c.paid]].filter(([, v]) => v[0] || v[1]).map(([l, v]) => [l, money(v[0]), change(v[0], v[1])])),
      el("div", { class: "row" }, el("button", { class: "main", onclick: () => go("target", c.t, "company") }, "Full report"), el("button", { onclick: async e => { try { await api("/api/watch", { text: c.t }); e.target.textContent = "Following"; } catch (x) { e.target.textContent = "Already followed"; } e.target.disabled = true; } }, "Follow"), el("button", { onclick: () => { const n = (S.cmp || []).filter(Boolean).filter(x => x !== c.t).slice(0, 3); S.cmp = [...n, c.t, "", "", "", ""].slice(0, 4); S.cmpResult = null; S.view = "compare"; draw(); } }, "Compare")));
  };
  const intro = () => {
    const l = M.filter(c => !only || c.s === only), up = l.filter(c => c[by][1] > 0 && c[by][0] > c[by][1]).length, down = l.filter(c => c[by][1] > 0 && c[by][0] < c[by][1]).length, top = [...l].sort((a, b) => b[by][0] - a[by][0]), t = tot();
    side.replaceChildren(el("h3", {}, only || "The whole market"), el("p", {}, `${l.length} companies ${SIZES[by][1].startsWith("sold") ? `sold ${money(t)} of goods and services` : SIZES[by][1].replace(/^(\w+)/, "$1 " + money(t))}. ${up} raised the amount and ${down} cut it.`),
      el("p", {}, t && top.length > 10 ? `The ten largest made ${(100 * top.slice(0, 10).reduce((a, c) => a + Math.max(0, c[by][0]), 0) / t).toFixed(0)}% of it, so the total depends heavily on a few names.` : ""),
      table([["Largest"], ["12 months", 1], ["Change", 1]], top.slice(0, 8).map(c => [el("button", { class: "link", onclick: () => speak(c) }, c.t), money(c[by][0]), change(c[by][0], c[by][1])])), only ? el("div", { class: "row" }, el("button", { class: "main", onclick: () => go("target", only, "sector") }, "Sector report"), el("button", { onclick: () => { only = S.mapSec = ""; paint(); } }, "Show all sectors")) : el("p", { class: "sub" }, "Click a company or a sector's name for more."));
  };
  function paint() {
    const W = Math.max(320, box.clientWidth || 900), H = Math.round(Math.max(380, Math.min(680, W * .58))), g = sv("svg", { viewBox: `0 0 ${W} ${H}`, role: "img", "aria-label": "Map of every company, sized by dollars and colored by change. The same figures are in the table below." }), val = c => Math.max(0, c[by][0]);
    const sect = {}; M.filter(c => !only || c.s === only).forEach(c => (sect[c.s] ||= { s: c.s, list: [] }).list.push(c)); const S2 = Object.values(sect).map(x => ({ ...x, v: x.list.reduce((a, c) => a + val(c), 0) }));
    for (const b of tiles(S2, 0, 0, W, H, x => x.v)) {
      const head = b.h > 34 && b.w > 54 ? 17 : 0, gx = sv("g", { class: "sect" }), n = b.item.s, fit = Math.floor((b.w - 8) / 6.4);
      if (head) { const t = sv("text", { x: b.x + 4, y: b.y + 12.5, class: "sec" }, n.length > fit ? n.slice(0, Math.max(1, fit - 1)) + "…" : n), hit = sv("rect", { x: b.x, y: b.y, width: b.w, height: head, fill: "transparent" }); gx.append(hit, t); tip(hit, `${n}\n${money(b.item.v)}, ${b.item.list.length} companies`); gx.addEventListener("click", () => { only = S.mapSec = only ? "" : n; paint(); }); }
      g.append(gx);
      for (const c of tiles(b.item.list, b.x + 1, b.y + head, b.w - 2, b.h - head - 2, val)) {
        const p = pct(c.item[by][0], c.item[by][1]), [f, strong] = shade(p), q = sv("rect", { x: c.x, y: c.y, width: Math.max(.5, c.w), height: Math.max(.5, c.h), class: "co", "data-t": c.item.t }); q.style.fill = f;
        tip(q, `${c.item.n} (${c.item.t})\n${money(c.item[by][0])}, ${p == null ? "no comparison" : pctText(p) + " on the year before"}`); q.addEventListener("click", () => speak(c.item)); g.append(q);
        const fs = Math.min(22, c.w / (c.item.t.length * .68), c.h * .42); if (fs >= 8.5) {
          const ink = strong || dark ? "#fff" : "var(--ink)", two = c.h > fs * 2.5 && c.w > 44 && p != null, put = (t, y, z, w) => { const e = sv("text", { x: c.x + c.w / 2, y, "text-anchor": "middle" }, t); e.style.cssText = `fill:${ink};font-size:${z}px;font-weight:${w}`; g.append(e); };
          put(c.item.t, c.y + c.h / 2 + (two ? -1 : fs * .35), fs, 700); if (two) put(pctText(p), c.y + c.h / 2 + Math.max(11, fs * .8), Math.max(9.5, fs * .62), 400);
        }
      }
    }
    bar.replaceChildren(el("div", { class: "pills" }, Object.entries(SIZES).map(([k, [n]]) => el("button", { "aria-pressed": String(k === by), onclick: () => { by = S.mapBy = k; paint(); } }, n))), el("span", { class: "ramp" }, "Fell 50%", el("i"), "Rose 50%"), find);
    box.replaceChildren(g); picked && (!only || picked.s === only) ? speak(picked) : intro();
  }
  find.addEventListener("input", () => { const q = find.value.trim().toLowerCase(); if (q.length < 2) return; const c = M.find(c => c.t.toLowerCase() === q) || M.find(c => c.n.toLowerCase().startsWith(q)) || q.length > 2 && M.find(c => c.n.toLowerCase().includes(q)); if (c) { if (only && c.s !== only) { only = S.mapSec = ""; picked = c; paint(); } else speak(c); } });
  let wide = 0; new ResizeObserver(() => { const w = box.clientWidth; if (w && Math.abs(w - wide) > 8) { wide = w; paint(); } }).observe(box);
  const all = el("details", {}, el("summary", {}, "The same figures as a table")); all.addEventListener("toggle", () => { if (all.open && all.childNodes.length < 2) all.append(table([["Company"], ["Sector"], ["Investment", 1], ["Change", 1], ["Sales", 1], ["Change", 1], ["Paid to shareholders", 1]], [...M].sort((a, b) => b.invest[0] - a.invest[0]).map(c => [el("button", { class: "link", onclick: () => go("target", c.t, "company") }, c.n), c.s, money(c.invest[0]), change(...c.invest), money(c.sales[0]), change(...c.sales), money(c.paid[0])]))); });
  return card("Every company on one map", `${M.length} companies, 12 months ending around ${day2(r.quarter)}. Box size is dollars, color is the change on the year before.`, bar, el("div", { class: "atlas" }, box, side), all);
}
function marketKpis(r) {
  const c = Object.fromEntries(r.channels.map(x => [x.metric, x])), add = (k, ...m) => m.reduce((a, x) => a + (c[x]?.[k] || 0), 0), inv = ["capex", "rnd", "acquisitions"], pay = ["buybacks", "dividends"], ups = r.sectors[0], low = r.sectors[r.sectors.length - 1], f = r.funds?.sectors?.length && [...r.funds.sectors].sort((a, b) => b.net - a.net)[0], pts = v => (v > 0 ? "+" : "−") + Math.abs(v).toFixed(1) + " points";
  return kpis([["Invested to grow", money(add("now", ...inv)), change(add("now", ...inv), add("before", ...inv)), "Equipment, research and acquisitions"], ["Paid to shareholders", money(add("now", ...pay)), change(add("now", ...pay), add("before", ...pay)), "Buybacks and dividends"],
    c.debt_issued && c.debt_repaid && ["Borrowed, after repayments", money(c.debt_issued.now - c.debt_repaid.now), null, `Year before: ${money(c.debt_issued.before - c.debt_repaid.before)}`],
    ["Gaining most ground", ups.sector, el("span", { class: "up" }, "▲ " + pts(ups.share_change)), "Share of all investment"], ["Losing most ground", low.sector, el("span", { class: "down" }, "▼ " + pts(low.share_change)), "Share of all investment"], f && ["Funds bought most", f.sector, el("span", { class: "up" }, "▲ " + money(f.net)), `Net, quarter to ${day2(r.funds.period)}`]]);
}
function targetKpis(r) {
  const f = Object.fromEntries((r.flows || []).map(x => [x.metric, x])), sum = (k, ...m) => m.some(x => f[x]) ? m.reduce((a, x) => a + (f[x]?.[k] || 0), 0) : null, one = (l, note, ...m) => { const n = sum("now", ...m); return n == null ? null : [l, money(n), change(n, sum("before", ...m)), note]; }, ch = (r.chances || []).find(c => c.key === "revenue_up" && c.good), e = (r.forecasts?.revenue || r.estimates?.revenue)?.years?.[0];
  const l = [one("Sales", null, "revenue"), one("Operating income", null, "operating_income"), one("Invested to grow", "Equipment, research, acquisitions", "capex", "rnd", "acquisitions"), one("Paid to shareholders", "Buybacks and dividends", "buybacks", "dividends"), e && ["Sales, next 12 months", money(e.base), null, `Estimate. Range ${money(e.low)} to ${money(e.high)}`], ch && ["Chance that sales rise", P(ch.chance), null, `Usual for all companies: ${P(ch.usual)}`]].filter(Boolean);
  return l.length ? kpis(l) : null;
}

/* ---------- shared parts ---------- */
const NAMES = { revenue: "Revenue", operating_income: "Operating income", operating_cash: "Operating cash flow", capex: "Equipment and buildings", free_cash_flow: "Free cash flow" };
const oldTag = d => el("span", { class: "tag old" }, `⚠ Older data${d ? `: to ${day2(d)}` : ""}`);
// Says which period the figures share, and names what was left out for being older.
function periodNote(r) {
  if (!r.quarter || r.kind === "technology" && !r.companies?.some(c => c.old)) return null;
  if (r.kind === "technology") return el("p", { class: "note" }, "⚠ Companies tagged “Older data” have not filed for the same quarter as the others, so do not compare them directly.");
  if (r.kind === "company") return r.older?.length ? el("p", { class: "note", role: "note" }, `⚠ Older data: the newest figures on file end on ${day2(r.older[0].end)}, ${r.older[0].quarters} quarter${r.older[0].quarters > 1 ? "s" : ""} before most companies' (around ${day2(r.quarter)}). Newer results may exist that are not in this report.`) : el("p", { class: "sub" }, `Up to date with most companies: figures end on ${day2(r.end)}.`, r.documents ? [" This company files full figures with the SEC once a year, so the newest part comes from its own results documents (", r.documents.urls.map((u, i) => [i ? ", " : "", el("a", { href: u, target: "_blank", rel: "noopener" }, r.documents.urls.length > 1 ? `document ${i + 1}` : "read it")]), "). Each figure was checked against the filed year.", r.documents.missing.length ? ` Not found or not checked there: ${r.documents.missing.join(", ").toLowerCase()}.` : ""] : null);
  return el("div", { class: "note" }, `Like with like: every total and comparison uses 12 months ending around ${day2(r.quarter)}, against the 12 months before.`, r.from_documents ? ` ${r.from_documents} foreign companies' newest figures were read from their results documents and checked against their filed year.` : "", r.inside?.length ? el("details", {}, el("summary", {}, `${r.inside.length} listed ${r.inside.length > 1 ? "subsidiaries are" : "subsidiary is"} left out so no dollar is counted twice`), el("p", { class: "sub" }, "A listed parent already includes their figures: " + r.inside.map(x => `${x.name} (in ${x.parent})`).join(", ") + ".")) : null, r.older?.length ? el("details", {}, el("summary", {}, `⚠ ${r.older.length} companies have older figures and are left out`), table([["Company"], ["Newest figures end"], ["Quarters behind", 1]], r.older.map(x => [x.ticker ? el("button", { class: "link", onclick: () => go("target", x.ticker, "company") }, x.name) : x.name, day2(x.end), String(x.quarters)]))) : null);
}
const P = v => v == null ? "–" : Math.round(v * 100) + "%";
const meter = v => el("div", { class: "meter" }, el("div", { class: "track" }, el("i", { style: `width:${v * 100}%` })), el("b", {}, P(v)));
const trackText = c => c.track ? `Chances of ${P(c.track.from)} to ${P(c.track.to)} came true ${P(c.track.happened)} of the time in ${c.track.n.toLocaleString()} tests.` : "";
function chanceCard(r) {
  if (!r.chances?.length) return null;
  const good = r.chances.filter(c => c.good), bad = r.chances.filter(c => !c.good);
  return card("Chances for the next four quarters", `Counted from the newest filing (${day2(r.chances[0].end)}). These are this app's own estimates, not investment advice.`,
    good.length ? table([["Question"], ["Chance"], ["Usual for all companies", 1], ["This company's past", 1], ["How often chances like this came true"]], good.map(c => [c.label, meter(c.chance), P(c.usual), c.own ? `${c.own.times} of ${c.own.of}` : "–", trackText(c)])) : null,
    bad.length ? el("p", { class: "sub", style: "margin-top:10px" }, `No chance is given for: ${bad.map(c => c.label.toLowerCase()).join("; ")}. In tests the app did no better on these than quoting how often they usually happen (${bad.map(c => P(c.usual)).join(" and ")}).`) : null,
    whatIf(r));
}
function whatIf(r) {
  const f = r.forecasts?.revenue; if (!f) return null;
  const h = f.history.slice(f.yearly ? -1 : -4).reduce((a, x) => a + x.val, 0), g = el("input", { type: "number", step: "any", value: h > 0 ? (100 * (f.years[0].base / h - 1)).toFixed(0) : 0, style: "width:90px" }), m = el("input", { type: "number", step: "any", style: "width:90px" }), out = el("div", { role: "status" });
  const o = r.forecasts.operating_income; if (o && f.years[0].base > 0) m.value = (100 * o.years[0].base / f.years[0].base).toFixed(0);
  const run = async () => { try { const w = await api("/api/whatif", { key: S.key, growth: +g.value, margin: +m.value }); out.replaceChildren(table([["Next 12 months"], ["Your case", 1], ["This app's estimate", 1], ["Last 12 months", 1]], [["Sales", money(w.sales), `${money(w.estimate.base)} (${money(w.estimate.low)} to ${money(w.estimate.high)})`, money(w.last_sales)], ["Operating income", money(w.profit), w.profit_estimate ? `${money(w.profit_estimate.base)} (${money(w.profit_estimate.low)} to ${money(w.profit_estimate.high)})` : "–", money(w.last_profit)]]),
    el("p", { class: "sub" }, (w.past_growth ? `On the figures on file, this company's yearly sales change has ranged from ${w.past_growth[0].toFixed(0)}% to ${w.past_growth[1].toFixed(0)}%` : "") + (w.past_margin ? `, and its margin from ${w.past_margin[0].toFixed(0)}% to ${w.past_margin[1].toFixed(0)}%.` : w.past_growth ? "." : ""))); } catch (e) { out.replaceChildren(el("p", { class: "err" }, e.message)); } };
  return el("div", { style: "margin-top:18px" }, el("h3", {}, "What if?"), el("div", { class: "row", style: "margin:8px 0" }, el("label", { class: "row" }, "Sales change %", g), el("label", { class: "row" }, "Operating margin %", m), el("button", { onclick: run }, "Work it out")), out);
}
async function predictPage() {
  const p = await api("/api/predict"), out = [el("h1", {}, "Predict")];
  const who = el("input", { type: "text", placeholder: "Company or ticker" }), what = el("select", {}, Object.entries({ revenue: "Sales", capex: "Spending on equipment", operating_income: "Operating income", operating_cash: "Cash from operations" }).map(([k, n]) => el("option", { value: k }, n))), by = el("input", { type: "number", value: 5, step: "any", style: "width:80px" }), ans = el("div", { role: "status" });
  const ask = async e => { e.preventDefault(); ans.replaceChildren(el("p", { class: "sub" }, "Testing this question on past results…")); try {
    const a = await api("/api/predict", { text: who.value, metric: what.value, percent: +by.value }), q = `${a.name}: ${a.noun} change by more than ${by.value > 0 ? "+" : ""}${by.value}% over the four quarters after ${day2(a.end)}`;
    ans.replaceChildren(...[el("p", { style: "margin-top:12px" }, q), a.good ? meter(a.chance) : el("p", {}, `No chance is given. In tests the app did no better on this question than quoting how often it usually happens, which is ${P(a.usual)}.`), el("p", { class: "sub" }, [a.good ? `Usual for all companies: ${P(a.usual)}.` : "", a.own ? `This company has done it in ${a.own.times} of ${a.own.of} past 12-month periods (these overlap).` : "", trackText(a)].filter(Boolean).join(" "))].filter(Boolean)); } catch (x) { ans.replaceChildren(el("p", { class: "err" }, x.message)); } };
  if (!p.at) return [...out, card(null, null, el("p", {}, "Run the market analysis first. The app needs past results from many companies to learn from and to test itself on."), el("button", { class: "main", style: "margin-top:12px", onclick: () => { S.view = "market"; draw(); } }, "Go to Market"))];
  const Q = p.questions, k = Q.includes(S.q) ? S.q : [...Q].sort((a, b) => p.tests[b].gain - p.tests[a].gain)[0], sec = S.psec || "", T = p.tests;
  out.push(el("p", { class: "sub" }, `Chances that something happens over the next four quarters, learned from what followed similar results at other companies. Updated ${day(p.at)}. Information only, not investment advice.`),
    card("Ask about one company", null, el("form", { onsubmit: ask }, el("div", { class: "row", style: "margin-top:10px" }, who, what, el("span", {}, "changes by more than"), by, el("span", {}, "%"), el("button", { class: "main" }, "Predict"))), ans));
  if (k) {
    const all = p.companies.filter(c => c[k] != null && (!sec || c.sector === sec)).sort((a, b) => b["_" + k] - a["_" + k]);
    const list = rows => table([["Company"], ["Sector"], ["Figures end"], ["Chance"]], rows.map(c => [el("button", { class: "link", onclick: () => go("target", c.ticker, "company") }, c.name), c.sector, day2(c.end), meter(c[k])]));
    out.push(card("Compare companies", `${all.length} companies whose newest figures all end around ${day2(p.quarter)}. ${p.left_out} others are left out because they report on a different quarter, are behind, or report yearly.`,
      el("div", { class: "pills" }, Q.map(q => el("button", { "aria-pressed": String(q === k), onclick: () => { S.q = q; draw(true); } }, T[q].label))), el("label", { class: "row" }, "Sector", el("select", { onchange: e => { S.psec = e.target.value; draw(true); } }, el("option", { value: "" }, "All"), p.sectors.map(s => el("option", { value: s.sector, selected: s.sector === sec }, s.sector)))),
      el("div", { class: "two" }, el("div", {}, el("h3", {}, "Most likely"), list(all.slice(0, 12))), el("div", {}, el("h3", {}, "Least likely"), list(all.slice(-12).reverse())))),
      card("Average chance by sector", `${T[k].label}. The usual rate for all companies is ${P(T[k].usual)}.`, table([["Sector"], ["Companies", 1], ["Average chance"]], p.sectors.filter(s => s[k] != null).sort((a, b) => b[k] - a[k]).map(s => [s.sector, String(s.companies), meter(s[k])]))));
  }
  const L = p.live;
  out.push(card("How well it does", "Each past year was predicted by a version that had only seen results filed before that year.", table([["Question"], ["Better than the usual rate by", 1], ["Years it was better", 1], ["Tests", 1], ["Used?"]], Object.values(T).map(t => [t.label, (100 * t.gain).toFixed(0) + "%", `${t.years_better} of ${t.years_tested}`, t.tests.toLocaleString(), t.good ? "Yes" : "No, not reliable enough"])),
    k ? el("details", {}, el("summary", {}, `What it said against what happened: ${T[k].label.toLowerCase()}`), table([["Chance it gave"], ["Average it said", 1], ["Really happened", 1], ["Tests", 1]], T[k].bins.map(b => [`${P(b.from)} to ${P(b.from + .2)}`, P(b.said), P(b.happened), b.n.toLocaleString()]))) : null,
    el("p", { class: "sub", style: "margin-top:10px" }, `“Better” compares squared errors, where 0% means no better than quoting how often it usually happens. The tests include companies that later shrank, were bought or failed. It cannot foresee shocks, and it does not predict share prices. ${L.made.toLocaleString()} chances saved for later checking; ${L.graded ? `${L.graded.toLocaleString()} graded so far.` : "none can be graded until four more quarters are filed."}`)));
  return out;
}
function readings(list) {
  return table([["Measure"], ["Amount", 1], ["Change", 1], ["Period"], ["Source"]], list.map(r => [el("div", {}, r.label, r.note && el("div", { class: "sub" }, r.note), r.items.length ? el("details", {}, el("summary", {}, "Details"), el("ul", { class: "items" }, r.items.map(i => el("li", {}, i.tag && i.tag !== "none" ? el("span", { class: "tag" }, i.tag) : null, i.tag && i.tag !== "none" ? " " : null, link(i.url, i.name), i.amount != null ? ` · ${!i.unit || i.unit === "USD" ? money(i.amount) : /^[A-Z]{3}$/.test(i.unit) ? money(i.amount, i.unit + " ") : (+i.amount.toFixed(1)).toLocaleString() + " " + i.unit}` : "", i.date ? ` · ${i.date}` : "")))) : null), val(r), readingChange(r), r.old ? el("div", {}, r.period, " ", oldTag()) : r.period, link(r.url, r.url ? "Open" : "–")]));
}
function flowTable(flows, note) { return table([["Item"], ["Last 12 months", 1], ["Year before", 1], ["Change", 1]].concat(note ? [["Companies", 1]] : []), flows.map(f => [f.label, money(f.now), money(f.before), change(f.now, f.before)].concat(note ? [String(f.companies)] : []))); }
const day2 = d => /^\d{4}-/.test(d) ? day(d + "T12:00") : d;
const MEASURES = [["price_earnings", "Price to profit, last 12 months", "×"], ["value_sales", "Company value to sales", "×"], ["value_profit", "Company value to operating income", "×"], ["value_sales_next", "Company value to estimated sales", "×"], ["value_profit_next", "Company value to estimated operating income", "×"], ["cash_yield", "Free cash flow as a share of market value", "%"]];
const mult = (v, u) => v == null ? "–" : v.toFixed(1).replace("-", "−") + u;
function valueCard(r) {
  const box = el("div"), note = el("p", { class: "sub", role: "status" }), i = el("input", { type: "number", step: "any", min: "0", style: "width:130px", "aria-label": "Your share price" });
  const show = v => {
    if (!v) return box.replaceChildren(el("p", { class: "sub" }, "Add a contact email in Settings to load the SEC's share price files, or type a share price."));
    if (v.problem) return box.replaceChildren(el("p", {}, v.problem));
    const own = v.price_date === "your price";
    box.replaceChildren(el("p", { style: "margin-top:8px" }, `At $${v.price.toLocaleString(undefined, { maximumFractionDigits: 2 })} a share (${own ? "your price" : ({ "your file": "your file, ", "insider report": "from an insider's trade report, " }[v.price_source] || "SEC price file, ") + day2(v.price_date)}), the company is worth ${money(v.market_cap)}` + (v.net_debt == null ? "." : `, plus ${money(Math.abs(v.net_debt))} of net ${v.net_debt >= 0 ? "debt" : "cash to subtract"}.`) + (v.ratio !== 1 ? ` Each US-traded receipt covers ${v.ratio} shares.` : "")),
      table([["Measure"], [r.ticker, 1], [`${r.sector} middle value`, 1]], MEASURES.filter(m => v.measures[m[0]] != null).map(([k, n, u]) => [n, mult(v.measures[k], u), mult(v.peers?.[k], u)])),
      v.implied != null && el("p", { style: "margin-top:10px" }, `What the price assumes: free cash flow growing about ${v.implied.toFixed(0)}% a year for ten years` + (v.past_growth != null ? `. Revenue grew ${v.past_growth.toFixed(0)}% in the last year.` : ".")),
      el("p", { class: "sub" }, `Middle values come from ${v.peer_count} other companies in the sector. ` + (v.implied != null ? "The growth figure assumes a 9% yearly return and 3% growth after ten years. " : "") + "This is arithmetic, not a view on whether to buy or sell."));
  };
  show(r.valuation);
  return card("Valuation", "Prices come from SEC files, which run two to six weeks behind, or from a newer trade that a company insider reported. Type a current price, or add a price history under Your files.", box, el("form", { class: "row noprint", style: "margin-top:12px", onsubmit: async e => { e.preventDefault(); try { show(await api("/api/value", { key: S.key, price: +i.value })); note.textContent = ""; } catch (x) { note.textContent = x.message; } } }, el("span", {}, "Share price $"), i, el("button", {}, "Update")), note);
}
const signed = v => (v > 0 ? "+" : "") + money(v);
function fundCard(r) {
  const f = r.funds, sub = `Changes between ${day2(f.before)} and ${day2(f.period)}, from fund managers' 13F reports, valued at the latest SEC price. Some holdings are reported by more than one manager, banks include shares held for clients and trading, and short positions are left out.`;
  if (f.detail) {
    const mv = n => money(n * f.price);
    return card("Fund managers buying and selling", sub, el("p", { style: "margin-top:8px" }, `${f.managers.toLocaleString()} managers held ${money(f.held)} of shares. Their net ${f.net >= 0 ? "buying" : "selling"} was ${money(Math.abs(f.net))}.`),
      el("div", { class: "two" }, table([["Bought most"], ["Amount", 1]], f.detail.bought.map(([n, v]) => [n, mv(v)])), table([["Sold most"], ["Amount", 1]], f.detail.sold.map(([n, v]) => [n, mv(-v)]))),
      el("details", {}, el("summary", {}, "Largest holders"), table([["Manager"], ["Held", 1], ["Change", 1]], f.detail.top.map(([n, v, c]) => [n, mv(v), c == null ? "–" : signed(c * f.price)]))));
  }
  const co = l => l.map(x => [el("button", { class: "link", onclick: () => go("target", x.ticker, "company") }, x.name), signed(x.net)]);
  return card("Fund managers buying and selling", sub, f.sectors.length > 1 && table([["Sector"], ["Net buying", 1], ["Held", 1], ["Change", 1]], f.sectors.map(x => [x.sector, signed(x.net), money(x.held), (x.net / x.held * 100).toFixed(1).replace("-", "−") + "%"])),
    el("div", { class: "two" }, table([["Most bought"], ["Net", 1]], co(f.bought)), table([["Most sold"], ["Net", 1]], co(f.sold))));
}
function askCard(key) {
  if (!S.over.ai) return null;
  const src = el("div"), out = el("p", { role: "status" }), i = el("input", { type: "text", maxlength: 400, style: "flex:1;min-width:220px", placeholder: "Ask about this report", "aria-label": "Your question" }), b = el("button", { type: "submit" }, "Ask");
  return card("Ask", key.startsWith("company:") ? "Answers come from this report and the company's latest annual and quarterly filings, using the AI inside the app. The first question takes longer while it reads them." : "Answers come from this report and any files you added, using the AI inside the app.", el("form", { class: "row", style: "margin:12px 0", onsubmit: async e => { e.preventDefault(); b.disabled = true; out.className = ""; out.textContent = "Thinking…"; src.replaceChildren(); try { const r = await api("/api/ask", { key, question: i.value }); out.textContent = r.answer + (r.dropped ? ` (${r.dropped} sentence${r.dropped > 1 ? "s" : ""} removed because the data did not support ${r.dropped > 1 ? "them" : "it"}.)` : ""); if (r.used?.length) src.replaceChildren(el("details", {}, el("summary", {}, "Passages used"), el("ul", { class: "items" }, r.used.map(u => el("li", {}, `[${u.n}] `, link(u.url, `${u.form} filed ${u.date}`), `: ${u.body}…`))))); } catch (x) { out.className = "err"; out.textContent = x.message; } b.disabled = false; } }, i, b), out, src);
}
function saveButtons(key) { const m = el("span", { class: "sub", role: "status" }); return el("div", { class: "row noprint" }, ["pdf", "csv"].map(k => el("button", { onclick: async () => { try { m.textContent = "Saved to " + (await api("/api/save", { key, kind: k })).saved; } catch (e) { m.textContent = e.message; } } }, "Save " + k.toUpperCase())), m); }
const late = r => r.late?.length && r.kind !== "market" ? el("p", { class: "sub" }, r.kind === "market" ? `⚠ ${r.late.length} companies are shown with older figures because the SEC's data feed is behind for them: ${r.late.join(", ")}.` : "⚠ The SEC's data feed is behind for this company, so newer results may already be filed.") : null;
const summary = r => card("What the data shows", null, el("div", { class: r.summary ? "story" : null }, r.summary && el("p", { style: "margin-top:8px" }, r.summary, " ", el("span", { class: "tag" }, "Chosen by the built-in AI, written by the app from the figures")), el("ul", { class: "find" }, r.findings.filter(f => !r.summary?.includes(f)).map(f => el("li", {}, f)))), late(r));
function insiderCard(r) {
  const i = r.insiders; if (!i || !(i.bought || i.sold || i.bought_before || i.sold_before)) return null;
  const sub = `Shares that directors and officers bought and sold on the market in ${i.period}, from SEC Form 4 reports. Shares received as pay, gifts and option exercises are left out. Insiders are often paid in shares, so selling is normal and buying is rarer.`;
  const tot = table([[""], [i.period, 1], [i.before || "", 1]], [["Bought", money(i.bought), money(i.bought_before)], ["Sold", money(i.sold), money(i.sold_before)], ["Of which planned in advance", money(i.planned), ""]]);
  if (i.detail) { const who = l => l.map(([n, t, v]) => [el("div", {}, n, el("div", { class: "sub" }, t)), money(v)]); return card("Company insiders buying and selling", sub, tot, (i.detail.buyers.length || i.detail.sellers.length) ? el("div", { class: "two" }, i.detail.buyers.length ? table([["Bought most"], ["Amount", 1]], who(i.detail.buyers)) : el("p", { class: "sub", style: "margin-top:12px" }, "No director or officer bought."), i.detail.sellers.length ? table([["Sold most"], ["Amount", 1]], who(i.detail.sellers)) : null) : null); }
  return card("Company insiders buying and selling", sub, tot, i.top.length ? table([["Most bought by insiders"], ["Sector"], ["Bought", 1], ["Buyers", 1], ["Sold", 1]], i.top.map(x => [el("button", { class: "link", onclick: () => go("target", x.ticker, "company") }, x.name), x.sector, money(x.bought), String(x.buyers), money(x.sold)])) : null);
}
const SHARES = [["favorable", "positive", "var(--rise)"], ["no clear opinion", "neutral", "var(--axis)"], ["unfavorable", "negative", "var(--neg)"]];
function toneBar(m) {
  const parts = SHARES.filter(([, k]) => m[k]);
  return el("div", {}, el("div", { class: "tone", role: "img", "aria-label": parts.map(([n, k]) => `${m[k]} ${n}`).join(", ") }, parts.map(([n, k, c]) => { const i = el("i", { style: `flex:${m[k]} 0 0;background:${c}`, tabindex: 0 }); tip(i, `${m[k]} of ${m.about} posts: ${n}`); return i; })),
    el("div", {}, SHARES.map(([n, k, c]) => el("span", { class: "key" }, el("i", { style: `background:${c}` }), `${m[k]} ${n}`))));
}
function indexChart(P, zero, label) {      // one measured index over time
  const W = 340, H = 130, L = 38, R = 8, T = 8, B = 20, V = P.map(p => p[1]).concat(zero == null ? [] : [zero]), lo = Math.min(...V), hi = Math.max(...V), pad = (hi - lo) * .08 || 1;
  const x = i => L + i * (W - L - R) / (P.length - 1), y = v => T + (hi + pad - v) / (hi - lo + 2 * pad) * (H - T - B), f = v => Math.abs(hi) < 5 ? v.toFixed(1) : v.toFixed(0);
  const g = sv("svg", { viewBox: `0 0 ${W} ${H}`, role: "img", "aria-label": `${label}, ${day2(P[0][0])} to ${day2(P[P.length - 1][0])}` });
  for (const v of [lo, hi]) g.append(sv("line", { x1: L, x2: W - R, y1: y(v), y2: y(v), stroke: "var(--grid)" }), sv("text", { x: L - 6, y: y(v) + 4, "text-anchor": "end" }, f(v)));
  if (zero != null && zero > lo && zero < hi) { g.append(sv("line", { x1: L, x2: W - R, y1: y(zero), y2: y(zero), stroke: "var(--axis)" })); if (Math.min(y(zero) - y(hi), y(lo) - y(zero)) > 13) g.append(sv("text", { x: L - 6, y: y(zero) + 4, "text-anchor": "end" }, f(zero))); }
  const mon = d => new Date(d + "T12:00").toLocaleDateString("en-US", { month: "short", year: "numeric" });
  g.append(sv("text", { x: L, y: H - 5 }, mon(P[0][0])), sv("text", { x: W - R, y: H - 5, "text-anchor": "end" }, mon(P[P.length - 1][0])));
  g.append(sv("path", { d: "M" + P.map((p, i) => `${x(i).toFixed(1)},${y(p[1]).toFixed(1)}`).join("L"), fill: "none", stroke: "var(--s1)", "stroke-width": 2, "stroke-linejoin": "round" }));
  const dot = sv("circle", { r: 4, fill: "var(--s1)", stroke: "var(--surface)", "stroke-width": 2, cx: x(P.length - 1), cy: y(P[P.length - 1][1]) }), hit = sv("rect", { x: L, y: 0, width: W - L - R, height: H, fill: "transparent" });
  const to = i => { dot.setAttribute("cx", x(i)); dot.setAttribute("cy", y(P[i][1])); };
  tip(hit, e => { const b = g.getBoundingClientRect(), i = Math.max(0, Math.min(P.length - 1, Math.round(((e.clientX - b.left) / b.width * W - L) / (W - L - R) * (P.length - 1)))); to(i); return `${P.length < 40 ? mon(P[i][0]) : day2(P[i][0])}\n${P[i][1]}`; });
  hit.addEventListener("pointerleave", () => to(P.length - 1)); g.append(dot, hit); return g;
}
function toneCard(r) {
  const n = r.sentiment?.news, c = r.sentiment?.consumers; if (!n && !c) return null;
  const box = (t, big, line, chart, src) => el("div", { style: "max-width:520px" }, el("h3", {}, t), el("div", { class: "row", style: "align-items:baseline" }, el("b", { style: "font-size:24px" }, big), el("span", { class: "sub" }, line)), chart, el("p", { class: "sub" }, src));
  return card("The mood on the economy", "Two measured indexes. Neither predicts share prices.", el("div", { style: "margin-top:12px;display:grid;gap:24px;grid-template-columns:repeat(auto-fit,minmax(280px,1fr))" },
    n && box("In the news", (n.now > 0 ? "+" : "") + n.now.toFixed(2), `more positive than ${n.above.toFixed(0)}% of days since ${n.since}`, indexChart(n.points, 0, "Tone of economic news"), [`Newspaper coverage to ${day2(n.date)}. A month before: ${n.month.toFixed(2)}. A year before: ${n.year.toFixed(2)}. `, link(n.url, "San Francisco Fed")]),
    c && box("Among households", c.now.toFixed(1), `${new Date(c.date + "T12:00").toLocaleDateString("en-US", { month: "long", year: "numeric" })}, on a scale where 1966 is 100`, indexChart(c.points, null, "Consumer sentiment"), [`A month before: ${c.month.toFixed(1)}. ` + (c.year ? `A year before: ${c.year.toFixed(1)}. ` : ""), link(c.url, "University of Michigan")])));
}
function moodCard(r) {
  const m = r.mood; if (!m && r.kind !== "company") return null; if (!m) return S.over.ai ? null : card("What people are posting", null, el("p", { class: "sub" }, "Turn on the built-in AI in Settings to read the tone of public posts."));
  const n = m.positive + m.negative, eg = (t, l) => el("div", {}, el("h3", { style: "margin-top:12px" }, t), l.length ? el("ul", { class: "items" }, l.map(p => el("li", {}, `“${p.text}${p.text.length >= 220 ? "…" : ""}” `, p.url ? link(p.url, p.source) : p.source, ` · ${day2(p.date)}`))) : el("p", { class: "sub" }, "None found."));
  if (m.share == null) return card("What people are posting", null, el("p", { style: "margin-top:8px" }, `Not enough clear opinions to show. The app read ${m.read} public posts and found only ${n} that clearly gave a view of ${r.kind === "market" ? "the US economy or stock market" : r.name}. It shows a tone only from ${m.need || 20} up, because fewer would mislead.`), el("p", { class: "sub", style: "margin-top:8px" }, "To add posts from LinkedIn, X or elsewhere, save them and add the file under Your files."));
  const head = m.share == null ? `Only ${n} of the ${m.read} posts checked gave an opinion. That is too few to say what people think.` : `${m.positive} favorable and ${m.negative} unfavorable. In tests, about 6 in 10 of the AI's favorable calls and 9 in 10 of its unfavorable calls were right. It caught about two thirds of the complaints but only about a third of the praise, so people are probably somewhat happier than these counts suggest. Read the examples to see what people raise.`;
  return card("What people are posting", `${m.read} public posts checked. This is the least reliable part of the app: the sample is small and the AI misjudges some posts. ${n} of them held a clear opinion of ${r.kind === "market" ? "the economy or the stock market" : r.name}${m.from ? `. They date from ${day2(m.from)} to ${day2(m.to)}` : ""}.` + (r.kind === "market" ? " In a test on posts about the economy, about 1 in 3 of the opinions it counted was wrong." : ""), el("p", { style: "margin-top:8px" }, head),
   
    m.about ? el("div", { style: "margin-top:12px" }, toneBar(m)) : null, el("div", { class: "two" }, eg("Favorable", m.examples.positive), eg("Unfavorable", m.examples.negative)),
    el("details", {}, el("summary", {}, "By site"), table([["Site"], ["Favorable", 1], ["No clear opinion", 1], ["Unfavorable", 1]], m.sources.map(s => [s.source, String(s.positive), String(s.neutral), String(s.negative)]))),
    m.failed.length ? el("p", { class: "sub" }, `Did not answer this time: ${m.failed.map(f => f.replaceAll("_", " ")).join(", ")}.`) : null,
    el("p", { class: "sub", style: "margin-top:10px" }, "The built-in AI judges each post and gets some wrong, especially sarcasm and praise for something merely sold or shown there. Posts on these sites lean negative about most subjects, so compare subjects rather than reading one figure alone. People who post are not typical of the public or of investors, and tone does not predict prices. To include LinkedIn or X, add posts under Your files. X can also be read automatically with your own paid key, in Settings."));
}

async function send(kind, file, about = "", major = "", posts = false) {      // the file goes only to this app's own server on this computer
  const r = await fetch(`/api/upload?kind=${kind}&posts=${posts ? 1 : 0}&major=${encodeURIComponent(major)}`, { method: "POST", headers: { "X-File-Name": encodeURIComponent(file.name), "X-About": encodeURIComponent(about) }, body: file });
  const j = await r.json().catch(() => ({ error: "The file could not be read." })); if (!r.ok || j.error) throw new Error(j.error || "The file could not be read."); return j;
}
function dropBox(label, accept, many, onfiles) {
  const i = el("input", { type: "file", accept, multiple: many, class: "hide", onchange: () => { if (i.files.length) onfiles([...i.files]); i.value = ""; } });
  const b = el("div", { class: "drop" }, el("span", {}, label), el("button", { type: "button", onclick: () => i.click() }, many ? "Choose files" : "Choose file"), i);
  b.addEventListener("dragover", e => { e.preventDefault(); b.classList.add("over"); }); b.addEventListener("dragleave", () => b.classList.remove("over"));
  b.addEventListener("drop", e => { e.preventDefault(); b.classList.remove("over"); if (e.dataTransfer.files.length) onfiles([...e.dataTransfer.files].slice(0, many ? 50 : 1)); });
  return b;
}
const usd = v => v ? "$" + Math.round(v).toLocaleString() : "–";
const trend = v => v == null ? el("span", { class: "sub" }, "–") : change(100 + v, 100);
function trendChart(t, lo, hi) {      // one sector per small chart, all on the same scale; 100 is February 2020
  const W = 340, H = 130, L = 34, R = 8, T = 8, B = 20, P = t.points, x = i => L + i * (W - L - R) / (P.length - 1), y = v => T + (hi - v) / (hi - lo) * (H - T - B);
  const g = sv("svg", { viewBox: `0 0 ${W} ${H}`, role: "img", "aria-label": `Job ads in ${t.sector} since February 2020` });
  for (const v of [...new Set([lo, 100, hi])]) g.append(sv("line", { x1: L, x2: W - R, y1: y(v), y2: y(v), stroke: v === 100 ? "var(--axis)" : "var(--grid)" }), sv("text", { x: L - 6, y: y(v) + 4, "text-anchor": "end" }, String(v)));
  let last = ""; P.forEach(([d], i) => { const yr = d.slice(0, 4); if (yr !== last && i > 5 && i < P.length - 12 && +yr % 2 === 0) g.append(sv("text", { x: x(i), y: H - 5, "text-anchor": "middle" }, yr)); last = yr; });
  g.append(sv("path", { d: "M" + P.map((p, i) => `${x(i).toFixed(1)},${y(p[1]).toFixed(1)}`).join("L"), fill: "none", stroke: "var(--s1)", "stroke-width": 2, "stroke-linejoin": "round" }), sv("circle", { cx: x(P.length - 1), cy: y(P[P.length - 1][1]), r: 4, fill: "var(--s1)", stroke: "var(--surface)", "stroke-width": 2 }));
  const dot = sv("circle", { r: 4, fill: "var(--s1)", visibility: "hidden" }), hit = sv("rect", { x: L, y: 0, width: W - L - R, height: H, fill: "transparent" });
  tip(hit, e => { const b = g.getBoundingClientRect(), i = Math.max(0, Math.min(P.length - 1, Math.round(((e.clientX - b.left) / b.width * W - L) / (W - L - R) * (P.length - 1)))); dot.setAttribute("cx", x(i)); dot.setAttribute("cy", y(P[i][1])); dot.setAttribute("visibility", "visible"); return `${day2(P[i][0])}\n${P[i][1].toFixed(0)} (February 2020 = 100)`; });
  hit.addEventListener("pointerleave", () => dot.setAttribute("visibility", "hidden")); g.append(dot, hit); return g;
}

/* ---------- views ---------- */
async function career() {
  const [r, all] = await Promise.all([api("/api/career"), S.majors || api("/api/majors")]); S.majors = all.majors.some(m => m.per_hire) ? all : null;
  const msg = el("p", { class: "sub", role: "status" }), pick = el("select", { "aria-label": "Major" }, el("option", { value: "" }, "Read it from my resume"), [...all.majors].sort((a, b) => a.name.localeCompare(b.name)).map(m => el("option", { value: m.code }, m.name)));
  const words = el("textarea", { rows: 6, "aria-label": "Resume text", placeholder: "Paste your resume here" });
  const run = async f => { msg.className = "sub"; msg.textContent = "Reading, then comparing with 848 occupations…"; try { await f(); draw(); } catch (e) { msg.className = "err"; msg.textContent = e.message; } };
  const start = card(r.kind ? "Try another resume or major" : null, "Your resume stays on this computer. It is read once and not saved, and nothing in it is sent anywhere.",
    dropBox("Drop your resume here (PDF, Word or text)", ".pdf,.docx,.txt,.md,.html", false, ([f]) => run(() => send("resume", f, "", pick.value))),
    el("details", {}, el("summary", {}, "Paste text instead"), words),
    el("div", { class: "row", style: "margin-top:12px" }, el("label", { class: "row" }, "Major", pick), el("button", { class: "main", onclick: () => run(() => api("/api/career", { text: words.value, major: pick.value })) }, "Get insights")), msg);
  const out = [el("div", { class: "head" }, el("div", {}, el("h1", {}, "Career insights"), el("p", { class: "sub" }, "Where your background fits, how hiring is moving there, and what it pays.")), r.kind && el("div", { class: "row" }, saveButtons("career"), el("button", { class: "noprint", onclick: async () => { await api("/api/forget", {}); draw(); } }, "Clear")))];
  if (!r.kind) return [...out, start, majorsCard(all, run)];
  out.push(card("What the data shows", null, el("ul", { class: "find" }, r.findings.map(f => el("li", {}, f))), el("p", { class: "sub", style: "margin-top:10px" }, (r.confidence === "low" ? "There was little to go on, so treat the order as a starting point. " : "") + "Guidance from public data, not a prediction that you will be hired.")));
  if (r.read) out.push(card("What was read from your resume", "If something is wrong, results will be too. Fix the wording or pick your major below.", table([["Item"], ["Found"]], [["Education", (r.read.level || "Not found") + (r.read.student ? ", still studying" : "")], ["Major", r.read.majors.join("; ") || "Not found"], ["Experience", r.read.years ? `About ${r.read.years} years` : "No dated jobs found"], ["Jobs", r.read.jobs.join("; ") || "None recognised"], ["Tools", r.read.software.map(s => s.replace(/ software$/, "")).join(", ") || "None recognised"]])));
  out.push(card("Best bets", "Score combines fit with your background, hiring now and pay. 100 would be a perfect fit in the strongest market.", table([["Job"], ["Score", 1], ["Typical pay", 1], ["Most earn", 1], ["Job ads, past year", 1], ["Why"]], r.bets.slice(0, 10).map(b => [el("div", {}, b.name, el("details", { style: "margin-top:2px" }, el("summary", {}, "What they do"), el("p", { class: "sub" }, b.about))), String(b.score), usd(b.pay), b.low && b.high ? `${usd(b.low)} to ${usd(b.high)}` : "–", trend(b.openings_year), b.why.length ? b.why.join("; ") : "Partial match"])),
    el("p", { class: "sub", style: "margin-top:8px" }, (r.pay_note === "limit" ? "Some pay figures are missing because the free daily allowance from the Bureau of Labor Statistics is used up. Try again tomorrow, or add a free key in Settings. " : r.pay_note ? "Some pay figures could not be loaded. " : "") + "Pay is for all experience levels, so starting pay is usually lower.")));
  if (r.trends.length) { const v = r.trends.flatMap(t => t.points.map(p => p[1])), lo = Math.floor(Math.min(...v, 100) / 50) * 50, hi = Math.ceil(Math.max(...v, 100) / 50) * 50;
    out.push(card("How hiring is moving", `US job ads on Indeed to ${day2(r.trend_date)}, where 100 is the level in February 2020.`, el("div", { class: "small" }, r.trends.map(t => el("div", {}, el("h3", {}, t.sector), el("p", { class: "sub" }, `Now ${t.now.toFixed(0)}, `, trend(t.year), " in a year"), trendChart(t, lo, hi)))))); }
  if (r.majors.length) out.push(employersCard(r.majors[0]));
  for (const m of r.majors.slice(0, 2)) if (m.per_hire) out.push(hireCard(m));
  const jobs = el("div", {}, el("p", { class: "sub" }, "Looking through company job boards…"));
  api("/api/openings", r.look_for).then(o => jobs.replaceChildren(o.openings.length ? table([["Opening"], ["Company"], ["Place"], ["Posted"], ["Similar to"]], o.openings.map(x => [link(x.url, x.title), x.company, x.place || "–", x.date, x.job])) : el("p", {}, "No matching openings on these boards right now."), el("p", { class: "sub", style: "margin-top:8px" }, `${o.total.toLocaleString()} matches on ${o.boards} company job boards. This is a small part of the market and leans towards technology and startups.`))).catch(e => jobs.replaceChildren(el("p", { class: "err" }, e.message)));
  out.push(card("Open jobs that match", "Newest first within each level of match. Whole job boards are read, so companies never see your details.", jobs));
  if (r.gaps.length || r.review.length) out.push(el("div", { class: "two" }, r.gaps.length ? card("Skills worth adding", "Tools often asked for in your top matches that your resume does not mention. Add one only if you can use it.", el("div", { class: "pills" }, r.gaps.map(g => el("span", { class: "tag" }, g)))) : null, r.review.length ? card("Your resume itself", null, el("ul", { class: "find" }, r.review.map(x => el("li", {}, x)))) : null));
  if (r.study.length) out.push(card("With more study", "Good matches that usually need another degree or licence.", table([["Job"], ["Typical pay", 1], ["Job ads, past year", 1]], r.study.map(b => [b.name, usd(b.pay), trend(b.openings_year)]))));
  return [...out, start, majorsCard(all, run, r.majors.map(m => m.code))];
}
function employersCard(m) {
  const box = el("div", {}, el("p", { class: "sub" }, "Working out the likely employers…"));
  api("/api/employers", { major: m.code }).then(({ result: r }) => {
    if (!r) return box.replaceChildren(el("p", {}, "Run the market analysis once first. This list needs company figures."));
    const round = v => { const p = 10 ** Math.max(0, Math.floor(Math.log10(Math.max(v, 1))) - 1); return Math.round(v / p) * p; }, about = v => v < 1 ? "under 1" : round(v).toLocaleString();
    const sort = el("select", { "aria-label": "Sort companies" }, [["n", "Most graduates"], ["fit", "Strongest match"], ["market", "Biggest market share"], ["grow", "Fastest sales growth"]].map(([v, t]) => el("option", { value: v }, t)));
    const sec = el("select", { "aria-label": "Sector" }, el("option", { value: "" }, "All sectors"), [...new Set(r.rows.map(x => x.sector))].sort().map(s => el("option", {}, s))), list = el("div", { style: "margin-top:10px" });
    let n = 25;
    const show = () => {
      const l = r.rows.filter(x => !sec.value || x.sector === sec.value); if (sort.value !== "n") l.sort((a, b) => (b[sort.value] ?? -1e9) - (a[sort.value] ?? -1e9));
      list.replaceChildren(table([["Company"], ["Likely graduates", 1], ["Range", 1], ["Match", 1], ["US staff", 1], ["Market share", 1], ["Sales", 1]], l.slice(0, n).map(x => [el("div", {}, el("strong", {}, x.name), el("p", { class: "sub" }, `${x.ticker} · ${x.sector}`)),
        about(x.n), `${about(x.low)}–${about(x.high)}`, x.fit.toFixed(1) + "×", (x.us_known ? "" : "~") + round(x.us).toLocaleString() + (x.how === "sales" ? " *" : ""), x.market == null ? "–" : x.market < .1 ? "under 0.1%" : el("span", { title: `Of followed companies in ${x.market_of}` }, x.market.toFixed(1) + "%"), x.grow == null ? "–" : trend(x.grow)])),
        l.length > n ? el("button", { style: "margin-top:12px", onclick: () => { n = 1e9; show(); } }, `Show all ${l.length}`) : "");
    };
    sort.onchange = sec.onchange = show; show();
    const t = r.sales, w = r.where;
    box.replaceChildren(el("p", { style: "margin-top:10px" }, el("strong", { class: "big" }, String(r.rows.length)), " listed companies likely to employ these graduates. ", t ? `Weighted by how many they likely employ, their sales changed ${t.now >= 0 ? "+" : ""}${t.now.toFixed(1)}% in a year (range ${t.range[0].toFixed(1)}% to ${t.range[1].toFixed(1)}%).` : ""),
      el("p", { class: "sub" }, `The ten largest hold ${r.top10.toFixed(0)}% of the likely graduates on this list. Main sectors: ${r.sectors.slice(0, 4).map(s => `${s.name} ${s.share.toFixed(0)}%`).join(", ")}.`),
      w.company < 65 ? el("p", { class: "sub" }, `⚠ Only ${w.company.toFixed(0)}% of these graduates in degree-level jobs work for private companies. Another ${w.government.toFixed(0)}% work in government, including public schools and colleges, ${w.nonprofit.toFixed(0)}% at nonprofits and ${w.self.toFixed(0)}% for themselves. Those employers are not on this list.`) : "",
      r.asked < 400 ? el("p", { class: "sub" }, `⚠ Only ${r.asked} people with this degree were in the survey, so treat the order as rough.`) : "",
      el("div", { class: "row", style: "margin-top:12px" }, sort, sec), list,
      el("details", { style: "margin-top:10px" }, el("summary", {}, "How to read this"), el("p", { class: "sub" }, `An estimate of people already working there with a degree in ${r.fields.join(" or ").toLowerCase()}, of any age, in jobs that usually need a degree. It is not a count of hires or openings. It multiplies each company's US staff by the share of its industry's workers who hold that degree (${r.of}, US Census Bureau). Companies in the same industry therefore differ by size, not by who they really hire.`),
        el("p", { class: "sub" }, "Sales is the change over the past year. Match is how much more common these graduates are in that industry than across all private companies. Market share is the company's sales as a part of all followed companies in the same industry, so private and most foreign rivals are not in it. Where fewer than five are followed, the wider sector is used. Point at a figure to see which. The ranges come from redrawing the survey answers and companies 400 times, and hold in 8 of 10 draws. They do not cover how unusual one company may be."),
        el("p", { class: "sub" }, "~ means the report gives only worldwide staff, so the US part is estimated from similar companies. * means it gives no clear headcount, so staff is estimated from sales.")));
  }).catch(e => box.replaceChildren(el("p", { class: "err" }, e.message)));
  return card(`Companies for ${m.name}`, "Listed US companies ranked by size, market share and how often their industry employs this degree.", box);
}
function hireCard(m) {
  const h = m.per_hire, d = (h.ratio / h.before - 1) * 100;
  return card(`Openings for each hire: ${m.name}`, `An estimate for the industries that graduates in “${h.field}” work in. Every major in that field gets the same figure, because the Census only publishes broad fields. It is not a count of ${m.name} graduates hired, which nobody publishes.`,
    el("p", { style: "margin-top:10px" }, el("strong", { class: "big" }, h.ratio.toFixed(1)), ` open jobs for each person hired in a month, against ${h.all.toFixed(1)} across all US employers and `, `${h.before.toFixed(1)} a year earlier.`),
    h.stale && el("p", { class: "sub", style: "margin-top:6px" }, `⚠ These figures are for ${day2(h.month + "-01").replace(/ \d+,/, "")}, the latest copy the app could reach. It will switch to current figures when the Bureau of Labor Statistics answers.`),
    table([["Industry"], ["Share of graduates", 1], ["Openings per hire", 1]], h.industries.map(i => [i.name, i.share.toFixed(0) + "%", i.ratio.toFixed(1)])),
    el("p", { class: "sub", style: "margin-top:8px" }, `A higher number means employers have more unfilled jobs for each person they take on. That can mean strong demand, or jobs that are hard to fill, so it is not your odds of being hired. Three-month average to ${h.month}. Industry shares are for the first year after graduating, from ${h.graduates.toLocaleString()} graduates of colleges that share data with the Census Bureau.`));
}
function majorsCard(all, run, mine = []) {
  const q = el("input", { type: "search", placeholder: "Find a major", "aria-label": "Find a major" }), sort = el("select", { "aria-label": "Sort majors" }, [["grads", "Most graduates"], ["pay4", "Highest pay"], ["trend", "Hiring growing fastest"], ["hire", "Most openings per hire"], ["unemployed", "Lowest unemployment"], ["name", "Name"]].map(([v, n]) => el("option", { value: v }, n))), box = el("div"); let n = 25;
  const show = () => {
    for (const m of all.majors) m.hire = m.per_hire?.ratio; const k = sort.value, w = q.value.trim().toLowerCase(), l = all.majors.filter(m => !w || m.name.toLowerCase().includes(w) || (m.group || "").toLowerCase().includes(w));
    l.sort((a, b) => k === "name" ? a.name.localeCompare(b.name) : a[k] == null ? 1 : b[k] == null ? -1 : k === "unemployed" ? a[k] - b[k] : b[k] - a[k]); l.sort((a, b) => mine.includes(b.code) - mine.includes(a.code));
    box.replaceChildren(table([["Major"], ["Graduates", 1], ["Pay, year 1", 1], ["Pay, year 4", 1], ["Unemployed", 1], ["Openings per hire", 1], ["Job ads", 1]], l.slice(0, n).map(m => [el("div", { style: "min-width:150px" }, el("button", { class: "link", onclick: () => run(() => api("/api/career", { text: "", major: m.code })) }, m.name), mine.includes(m.code) ? el("span", { class: "tag", style: "margin-left:6px" }, "Yours") : null), m.grads.toLocaleString(), usd(m.pay1), usd(m.pay4), m.unemployed == null ? "–" : m.unemployed.toFixed(1) + "%", m.per_hire ? m.per_hire.ratio.toFixed(1) : "–", trend(m.trend)])),
      l.length > n ? el("button", { style: "margin-top:12px", onclick: () => { n += 100; show(); } }, `Show more (${l.length - n} left)`) : l.length ? "" : el("p", { class: "sub" }, "No major matches that."));
  };
  q.addEventListener("input", () => { n = 25; show(); }); sort.addEventListener("change", show); show();
  const mo = all.majors.find(m => m.per_hire)?.per_hire.month;
  return card(`All ${all.majors.length} majors`, "Pick one for its best bets. Pay is the middle for US bachelor's graduates with federal aid. Unemployment is for recent graduates in the broader field. Openings per hire is an estimate from the industries graduates go into, and related majors share one figure" + (mo ? ` (three months to ${day2(mo + "-01").replace(/ \d+,/, "")})` : "") + ". Job ads show the change over the past year, averaged over the sectors each major leads to. The two pay columns follow different graduating years.", el("div", { class: "row", style: "margin-top:12px" }, q, sort), box,
    el("p", { class: "sub", style: "margin-top:10px" }, "Sources: O*NET 31.1 by the US Department of Labor (CC BY 4.0, modified), Indeed Hiring Lab (CC BY 4.0), Bureau of Labor Statistics, Census Bureau, Federal Reserve Bank of New York, College Scorecard and NCES. None of them endorses this app."));
}
async function files() {
  const r = await api("/api/documents"), about = el("input", { type: "text", maxlength: 80, placeholder: "For example AAPL or solar power", "aria-label": "What the files are about" }), log = el("div", { role: "status" }), words = el("textarea", { rows: 6, "aria-label": "Posts", placeholder: "Paste posts here, with a blank line between them" }), whom = el("input", { type: "text", maxlength: 80, placeholder: "For example TSLA", "aria-label": "What the posts are about" }), plog = el("div", { role: "status" });
  const addPosts = async fs => { for (const f of fs) { const p = el("p", { style: "margin-top:8px" }, "Reading posts…"); plog.append(p); try { p.textContent = "✓ " + (await send("doc", f, whom.value.trim(), "", true)).note; words.value = ""; } catch (e) { p.className = "err"; p.textContent = e.message; } } list.replaceChildren(...rows((await api("/api/documents")).documents)); };
  const add = async fs => { about.disabled = true; for (const f of fs) { const p = el("p", {}, `Reading ${f.name}…`); log.append(p); try { const d = await send("doc", f, about.value.trim()); p.textContent = `✓ ${f.name}: ${d.note}`; } catch (e) { p.className = "err"; p.textContent = `${f.name}: ${e.message}`; } } about.disabled = false; list.replaceChildren(...rows((await api("/api/documents")).documents)); };
  const rows = l => l.length ? [table([["File"], ["About"], ["What was read"], ["Added"], [""]], l.map(d => [d.name, d.label, d.note || "", day2(d.added.slice(0, 10)), el("button", { onclick: async e => { e.target.disabled = true; await api("/api/remove", { id: d.id }); e.target.closest("tr").remove(); } }, "Remove")]))] : [el("p", { class: "sub" }, "No files yet.")], list = el("div", {}, rows(r.documents));
  return [el("h1", {}, "Your files"), card("Add downloaded files", "For reports and data from sites that do not allow automated tools. Files stay on this computer.",
    el("label", { class: "f", style: "margin-top:12px" }, "What are they about? (optional)", about, el("span", { class: "sub" }, "A company, ticker, sector or technology. Leave blank to use them with every report.")),
    dropBox("Drop files here (PDF, Word, Excel, CSV, web page or text, up to 60 MB each)", ".pdf,.docx,.xlsx,.csv,.tsv,.txt,.md,.html,.htm", true, add), log),
    card("Add posts from LinkedIn or X", "LinkedIn does not allow automated reading, and X only allows it for a fee. Paste posts you have read, or add a spreadsheet of them, and the app includes them in “What people are posting”. They stay on this computer.",
      el("label", { class: "f", style: "margin-top:12px" }, "Who or what are they about?", whom, el("span", { class: "sub" }, "Leave blank for the whole market.")), words,
      el("div", { class: "row", style: "margin-top:8px" }, el("button", { class: "main", onclick: () => { if (words.value.trim()) addPosts([new File([words.value], `Pasted posts ${new Date().toLocaleString().replace(/[/:]/g, "-")}.txt`)]); } }, "Add posts")), dropBox("Or drop a file of posts (CSV, Excel or text)", ".csv,.tsv,.xlsx,.txt,.docx,.pdf,.html,.htm", true, addPosts), plog),
    card("What each kind of file does", null, el("ul", { class: "find" }, el("li", {}, "Reports and articles: used to answer questions under Ask, with the page shown."), el("li", {}, "Share price history (such as Yahoo Finance or Nasdaq CSV): updates that company's valuation. Prices are checked against the SEC's first."), el("li", {}, "BLS pay tables (oesm national file) and job outlook tables: fill in pay and ten-year growth in Career insights."))),
    card("Added files", null, list)];
}
function olderCard(r) {
  const g = r.older_groups; if (!g?.length) return null; const n = g.reduce((a, x) => a + x.companies, 0);
  return card("Companies with older figures", `⚠ Not in the totals above. ${n} companies, mostly foreign, have not filed figures the app can confirm for the latest quarter. Each row compares only companies whose figures end in the same quarter.`,
    table([["Figures end around"], ["Companies", 1], ["Sales", 1], ["Change", 1], ["Invested", 1], ["Change", 1], ["Biggest investors"]], g.map(x => [day2(x.end), String(x.companies), money(x.sales[0]), change(...x.sales), money(x.invest[0]), change(...x.invest), el("span", {}, ...x.top.flatMap((t, i) => [i ? ", " : "", el("button", { class: "link", onclick: () => go("target", t.ticker, "company") }, t.name)]))])));
}
function smallerCard(r) {
  const g = r.smaller; if (!g) return null; const p = g.parts, row = (n, v) => [n, money(v[0]), money(v[1]), change(...v)];
  return card("Smaller companies", `⚠ Not in the totals above. ${g.companies.toLocaleString()} listed companies are too small to follow one by one, so they are added up here for calendar year ${g.year}, the last year nearly all of them have filed. Only companies with figures for both years count.`,
    table([["What"], [String(g.year), 1], [String(g.year - 1), 1], ["Change", 1]], [row("Sales", g.sales), row("Invested", g.invest), row("· equipment and buildings", p.capex), row("· research", p.rnd), row("· acquisitions", p.acquisitions), row("Share buybacks", g.buybacks)]),
    el("p", { class: "sub", style: "margin-top:10px" }, "These come straight from the SEC's market-wide feed and are not checked company by company. To see one of them, type its name in the box at the top."));
}
function flowBars(rows, label) {      // net dollars: right of the line is buying or borrowing, left is selling or repaying
  const m = Math.max(1, ...rows.map(r => Math.abs(r.now))), neg = Math.max(0, ...rows.map(r => -r.now)) / m, z = 100 * neg / (1 + neg), k = 100 / (1 + neg);
  return el("div", { class: "fb", role: "list", "aria-label": label }, rows.map(r => {
    const w = Math.abs(r.now) / m * k, row = el("div", { role: "listitem", tabindex: 0 }, el("span", {}, r.name), el("span", { class: "fbt" }, neg ? el("i", { class: "fb0", style: `left:${z}%` }) : null, el("i", { class: r.now < 0 ? "n" : "", style: `left:${r.now < 0 ? z - w : z}%;width:${w}%` })), el("b", {}, money(r.now)));
    tip(row, `${r.name}\nLast 12 months: ${money(r.now)}\nYear before: ${money(r.before)}`); return row;
  }));
}
function economyCard(r) {
  const x = r.economy; if (!x) return null;
  const h = x.households, g = x.government, b = x.business, box = (t, s, ...k) => el("div", {}, el("h3", {}, t), el("p", { class: "sub" }, s), ...k), up = v => `${money(v.now)} (${pctText(pct(v.now, v.before))})`;
  return card("The whole economy", `Everyone in the US, not only listed companies. 12 months to ${day2(x.end)}, change on the year before in brackets.` + (r.quarter && x.end < r.quarter ? " These figures are a quarter or more older than the company figures above." : ""),
    el("div", { class: "eco" },
      box("Who borrowed", "New borrowing minus repayments", flowBars(x.borrowers, "Net borrowing by group")),
      box("Where households put new savings", `Income ${up(h.income)}, spending ${up(h.spending)}`, flowBars(h.put, "Net household savings by type")),
      x.markets.map(m => box(`Who bought: ${m.name}`, `Buying minus selling. Net new supply: ${up(m)}`, flowBars(m.buyers, `Net buyers of ${m.name}`))),
      box("What foreign investors bought", "Buying minus selling", flowBars(x.foreign, "Foreign net buying"))),
    el("p", { class: "sub", style: "margin-top:14px" }, `The US government took in ${up(g.in)} and paid out ${up(g.out)}, of which ${up(g.interest)} was interest. All US businesses outside finance invested ${up(b.corporations)} as corporations and ${up(b.small)} as unincorporated businesses, counting buildings, equipment, software and research. Net new private credit loans came to ${up(x.private_credit)}. Government borrowing is debt sold to investors, not what it owes its own staff's pension funds. Households also include nonprofits, and anything the Federal Reserve cannot trace to another group. `, link(x.url, "Federal Reserve")));
}
async function market() {
  if (!S.over.has_market) {
    const run = S.over.status.running, mail = el("input", { type: "email", placeholder: "you@example.com" });
    return [el("div", { class: "hero" }, el("h1", {}, "See where money is moving"), el("p", { class: "sub" }, "The analyzer reads company filings, government spending, hiring, research and more. The first run takes a few minutes."),
      el("button", { class: "main start", disabled: run, onclick: async () => { try { if (mail.value.trim()) await api("/api/settings", { contact_email: mail.value.trim() }); await go("market"); } catch (e) { alert(e.message); } } }, run ? "Running" : "Start"),
      el("label", { class: "f", style: "text-align:left;margin-top:20px" }, "Contact email (recommended)", mail, el("span", { class: "sub" }, "The SEC refuses share prices, fund holdings and some filings to tools that do not give one. It is stored on this computer and sent only to the SEC.")))];
  }
  const r = await api("/api/report?key=market");
  return [el("div", { class: "head" }, el("div", {}, el("h1", {}, "Where money is moving"), el("p", { class: "sub" }, `${r.companies} of the biggest US-listed spenders are compared here. Updated ${day(r.at)}.` + (r.covered ? ` The app read ${(r.companies + (r.older?.length || 0)).toLocaleString()} companies, and the US ones made about ${r.covered.share.toFixed(0)}% of all the investment and buybacks that ${r.covered.of.toLocaleString()} companies reported to the SEC for ${r.covered.year}.` : "") + (r.yearly ? ` ${r.yearly} foreign companies report yearly, so their figures are for their last financial year.` : ""))), el("div", { class: "row" }, el("button", { disabled: S.over.status.running, onclick: () => go("market") }, "Run again"), saveButtons("market"))),
    marketKpis(r), r.map ? atlas(r) : el("p", { class: "note" }, "Run the market again to see every company on one map."), periodNote(r), summary(r),
    card("Where companies' cash goes", (r.quarter ? `12 months ending around ${day2(r.quarter)}, by sector` : "Last 12 months, by sector") + ". Thicker bands mean more money. Hover for amounts.", el("div", { class: "scroll" }, el("div", { style: "min-width:760px" }, flowMap(r.sectors)))),
    card("Sectors gaining and losing ground", "Change in share of all investment (equipment, research, acquisitions), in percentage points over a year.", el("div", { style: "margin-top:12px" }, shareBars(r.sectors))),
    card("By type of money", r.quarter ? `${r.companies.toLocaleString()} companies, 12 months ending around ${day2(r.quarter)}.` : "All companies in the run, last 12 months.", flowTable(r.channels)),
    r.funds && fundCard(r),
    insiderCard(r),
    card("Biggest changes by company", "Largest rises and falls in dollars against the year before.", table([["Company"], ["Sector"], ["Money used for"], ["Last 12 months", 1], ["Change", 1], ["Change %", 1]], r.movers.slice(0, 20).map(m => [el("button", { class: "link", onclick: () => go("target", m.ticker, "company") }, m.name), m.sector, m.label, money(m.now), (m.change > 0 ? "+" : "") + money(m.change), change(m.now, m.before)]))),
    card("Sector amounts", null, table([["Sector"], ["Companies", 1], ["Invested", 1], ["Year before", 1], ["Change", 1], ["Share", 1]], r.sectors.map(s => [el("button", { class: "link", onclick: () => go("target", s.sector, "sector") }, s.sector), String(s.companies), money(s.invest), money(s.invest_before), change(s.invest, s.invest_before), s.share.toFixed(1) + "%"]))),
    olderCard(r),
    smallerCard(r),
    economyCard(r),
    card("The wider economy", "Government, banks, borders, crypto and futures. These are separate measures and should not be added together.", readings(r.macro)),
    toneCard(r),
    moodCard(r),
    askCard("market")];
}
async function target() {
  if (!S.key) {
    return [el("h1", {}, "Target reports"), S.over.recent.length ? card(null, null, table([["Report"], ["Type"], ["Made"]], S.over.recent.map(x => [el("button", { class: "link", onclick: () => { S.key = x.key; draw(); } }, x.name), x.kind, day(x.at)]))) : el("p", { class: "sub" }, "Type a company, sector or technology in the box above to make your first report."),
      card("Sectors", null, el("div", { class: "pills" }, S.over.sectors.map(s => el("button", { onclick: () => go("target", s, "sector") }, s))))];
  }
  const r = await api("/api/report?key=" + encodeURIComponent(S.key)), out = [];
  const other = ["company", "technology"].filter(k => k !== r.kind);
  out.push(el("div", { class: "head" }, el("div", {}, el("button", { class: "link", onclick: () => { S.key = null; draw(); } }, "All reports"), el("h1", {}, r.name + (r.ticker ? ` (${r.ticker})` : "")), el("p", { class: "sub" }, `Read as a ${r.kind}. ${r.industry ? r.industry + ". " : ""}Updated ${day(r.at)}. `, r.kind !== "sector" && S.asked ? other.map(k => el("button", { class: "link", onclick: () => go("target", S.asked, k) }, `Search “${S.asked}” as a ${k} instead`)) : null)), saveButtons(S.key)), targetKpis(r), periodNote(r), summary(r));
  if (r.forecasts && Object.keys(r.forecasts).length) {
    const m = r.forecasts[S.metric] ? S.metric : Object.keys(r.forecasts)[0], f = r.forecasts[m], t = el("p", { class: "sub" });
    t.textContent = m === "free_cash_flow" ? "Operating cash flow minus spending on equipment and buildings." : f.error == null ? "Not enough history to test this estimate, so " + (f.yearly ? "it averages several simple methods and the range is a wide guess." : "it repeats last year.") : `Tested on ${f.tests} past forecasts: ` + (f.year_error != null ? `typical error for a full year ${(100 * f.year_error).toFixed(0)}%, against ${(100 * f.plain_year_error).toFixed(0)}% for repeating last year. ` : "") + (f.yearly ? "" : `For a single quarter it is ${(100 * f.error).toFixed(0)}%, against ${(100 * f.plain_error).toFixed(0)}%. `) + ` ${(100 * f.coverage).toFixed(0)}% of ${f.yearly ? "results" : "quarterly results"} fell inside the range, which aims for 80%.` + (f.widened > 1.05 ? ` That is too few, so the quarterly ranges shown here are ${f.widened.toFixed(1)} times as wide as the ones tested.` : "") + (f.use === "blend" ? "" : " The simple method did better, so it is used here.") + (f.reshaped && Math.abs(f.reshaped - 1) > .02 ? " The company has been reshaped by a sale, spin-off or merger, so older quarters were scaled to its present size." : "");
    out.push(card("Estimates", "Made by this app from filed results. These are not analyst consensus.", el("div", { class: "pills" }, Object.keys(r.forecasts).map(k => el("button", { "aria-pressed": String(k === m), onclick: () => { S.metric = k; draw(true); } }, NAMES[k]))), el("div", { class: "scroll" }, el("div", { style: "min-width:680px" }, estimateChart(f))), t,
      table([["Period"], ["Low", 1], ["Base", 1], ["High", 1]], f.years.map((y, i) => [f.yearly ? `Year to ${y.end}` : `12 months to about ${y.end}`, money(y.low), money(y.base), money(y.high)])), !f.yearly && el("details", {}, el("summary", {}, "Quarterly figures"), table([["Quarter to"], ["Low", 1], ["Base", 1], ["High", 1]], f.quarters.map(q => [q.end, money(q.low), money(q.base), money(q.high)])))));
  }
  if (r.estimates && Object.keys(r.estimates).length) out.push(card("Sector estimates", "The sum of this app's estimates for each company. These are not analyst consensus.", table([["Item"], ["Last 12 months", 1], ["Low", 1], ["Next 12 months", 1], ["High", 1], ["Year after", 1], ["Companies", 1]], Object.entries(r.estimates).map(([k, e]) => [NAMES[k], money(e.last), money(e.years[0].low), money(e.years[0].base), money(e.years[0].high), money(e.years[1].base), String(e.companies)]))));
  if (r.flows?.length) out.push(card("Money in and out", r.kind === "company" ? `12 months to ${r.end}.` + (r.currency && r.currency !== "USD" ? ` Reported in ${r.currency} and converted at $${r.rate.toPrecision(3)} each, the US Treasury's rate for ${r.rate_date}. One rate is used for every year.` : "") : r.coverage, flowTable(r.flows, r.kind === "sector")));
  if (r.companies?.length) out.push(card(r.kind === "technology" ? "Companies most exposed" : "Companies", r.coverage, table([["Company"], ["Revenue", 1], ["Change", 1], ["Estimated next 12 months", 1], [r.kind === "technology" ? "R&D" : "Invested", 1]].concat(r.kind === "technology" ? [["Evidence"], [""]] : [["Market value", 1], ["Price to profit", 1]]), r.companies.map(c => { const x = r.kind === "technology" ? c.rnd : c.invest; const odd = c.revenue?.before > 0 && c.revenue.now / c.revenue.before > 10; return [el("div", {}, c.ticker ? el("button", { class: "link", onclick: () => go("target", c.ticker, "company") }, c.name) : c.name, c.old ? el("div", {}, oldTag(c.end)) : null, odd && el("div", { class: "sub" }, "⚠ Revenue jumped more than tenfold, which can mean a merger. Check the filing.")), money(c.revenue?.now), change(c.revenue?.now, c.revenue?.before), money(c.next_revenue?.base), money(x?.now)].concat(r.kind === "technology" ? [link(c.url, "Filing"), el("button", { onclick: async e => { await api("/api/correct", { topic: r.name, subject: c.cik, name: c.name }); e.target.closest("tr").remove(); } }, "Not related")] : [money(c.value?.market_cap), mult(c.value?.measures?.price_earnings, "×")]); }))));
  if (r.kind === "company") out.splice(out.length - (r.flows?.length ? 1 : 0), 0, valueCard(r));
  out.push(chanceCard(r));
  if (r.set_aside?.length) out.push(card("Figures left out", "These looked like filing mistakes, so they were not used. The rest of the filing was.", table([["Item"], ["Period to"], ["As filed", 1], ["Why"]], r.set_aside.map(x => [x.label, x.end, money(x.val), x.why]))));
  if (r.funds) out.push(fundCard(r));
  out.push(insiderCard(r), moodCard(r));
  const d = r.readings.filter(x => x.kind === "dollars"), s = r.readings.filter(x => x.kind !== "dollars");
  if (r.filings?.length) out.push(card("Latest filings", null, table([["Form"], ["Filed"], ["Link"]], r.filings.map(f => [f.form, f.date, link(f.url, "Open")]))));
  if (d.length) out.push(card("Other money flows", "Separate measures. Do not add them together.", readings(d)));
  if (s.length) out.push(card("Early signals", "Activity that can come before money moves. These are not dollar flows.", readings(s)));
  if (r.failed?.length) out.push(card("Not available this time", null, el("ul", { class: "items" }, r.failed.map(f => el("li", {}, `${f.source.replaceAll("_", " ")}: ${f.why}`)))));
  out.push(askCard(S.key)); return out;
}
async function improve() {
  const r = await api("/api/improvement"), l = r.ledger;
  return [el("h1", {}, "How it improves"), card("Forecast record", null, el("p", { style: "margin-top:8px" }, `${l.made.toLocaleString()} forecasts saved. ` + (l.scored ? `${l.scored.toLocaleString()} checked against real results: average error ${(100 * l.err).toFixed(0)}%, with ${(100 * l.cover).toFixed(0)}% inside the range.` : "None can be checked yet. Scoring starts when companies file their next results."))),
    card("Improvement log", "Every change the app made to itself, with its evidence.", r.log.length ? table([["Date"], ["Change"], ["Status"], [""]], r.log.map(c => [day(c.at), el("div", {}, c.summary, el("details", {}, el("summary", {}, "Evidence"), el("pre", { style: "white-space:pre-wrap;overflow-wrap:anywhere;margin:4px 0" }, JSON.stringify(c.evidence, null, 1)))), c.status, c.can_undo ? el("button", { onclick: async () => { await api("/api/undo", { id: c.id }); draw(true); } }, "Undo") : ""])) : el("p", { class: "sub" }, "No changes yet."))];
}
async function srcs() {
  const r = await api("/api/health"), now = Date.now() / 1000;
  return [el("h1", {}, "Sources"), card(null, "A source that keeps failing is paused and tried again later. The rest keep working.", r.sources.length ? table([["Source"], ["Status"], ["Last worked"], ["Last problem"]], r.sources.map(s => [s.source, s.paused_until > now ? "⏸ Paused" : s.streak ? "⚠ Having trouble" : "✓ Working", s.last_ok ? new Date(s.last_ok * 1000).toLocaleString() : "Never", s.last_error || ""])) : el("p", {}, "Nothing collected yet.")),
    r.found.length ? card("Sources it found by itself", "Job boards, company news feeds and official statistics. Each stays on trial until it has worked three times, and is dropped if it keeps failing.", table([["Name"], ["Type"], ["Status"]], r.found.map(f => [f.name, f.kind === "series" ? "Official statistics" : f.kind === "feed" ? link(f.token, "News feed") : `Job board (${f.kind})`, f.status]))) : null];
}
async function settings() {
  const c = await api("/api/settings"), m = el("span", { role: "status", class: "sub" }), f = {};
  const num = (k, label, help) => el("label", { class: "f" }, label, f[k] = el("input", { type: "number", value: c[k] }), help && el("span", { class: "sub" }, help));
  return [el("h1", {}, "Settings"), card(null, null, el("form", { onsubmit: async e => { e.preventDefault(); try { await api("/api/settings", { contact_email: f.mail.value.trim(), use_ai: f.ai.checked, open_at_login: f.login.checked, universe_size: +f.universe_size.value, refresh_hours: +f.refresh_hours.value, economy_posts: f.eco.checked, bls_key: f.bls.value.trim(), x_key: f.x.value.trim(), x_posts: +f.x_posts.value, raw_cache_mb: +f.raw_cache_mb.value }); m.textContent = "Saved."; S.over = await api("/api/overview"); } catch (x) { m.textContent = x.message; } } },
    el("label", { class: "f" }, "Contact email for the SEC", f.mail = el("input", { type: "email", value: c.contact_email }), el("span", { class: "sub" }, "Stored on this computer and sent only to the SEC. It unlocks share prices, fund managers' holdings, private raises, late results and questions about filings.")), num("universe_size", "Companies in a whole-market run", "20 to 3,000, picked by what they spend. Half as many again are added by size. More takes longer the first time. Later runs read only what changed."), num("refresh_hours", "Hours between automatic updates", "Only while the app is open."), num("raw_cache_mb", "Space for downloaded data (MB)"),
    el("label", { class: "row", style: "margin-bottom:16px" }, f.ai = el("input", { type: "checkbox", checked: c.use_ai }), "Use the built-in AI for summaries and questions"),
    el("label", { class: "row", style: "margin-bottom:16px" }, f.login = el("input", { type: "checkbox", checked: c.open_at_login }), "Open MoneyFlow when I log in, so it keeps itself up to date"),
    el("label", { class: "row", style: "margin-bottom:16px" }, f.eco = el("input", { type: "checkbox", checked: c.economy_posts }), "Also read public posts about industries, technologies and the whole economy (adds 1 to 3 minutes a report, and often misjudged: in tests at least 1 in 3 opinions was wrong)"),
    el("label", { class: "f" }, "X API key (optional extra)", f.x = el("input", { type: "password", value: c.x_key, autocomplete: "off" }), el("span", { class: "sub" }, "The only paid option in this app, and nothing else depends on it. Leave it blank to keep everything free. With a bearer token from console.x.com, reports include posts from X, and X charges your account for each one, listed at $0.005 on 30 December 2026. The key is stored on this computer and sent only to X.")),
    num("x_posts", "Most X posts to read for each report", "Used only with an X key. 10 to 100. 50 posts cost about $0.25. The same search is not bought twice in a day, and automatic updates count too."),
    el("label", { class: "f" }, "Bureau of Labor Statistics key (optional)", f.bls = el("input", { type: "text", value: c.bls_key, autocomplete: "off" }), el("span", { class: "sub" }, "Not needed. The app collects pay figures a little each day and keeps them. A free key from data.bls.gov/registrationEngine only makes that quicker. It is stored on this computer and sent only to the BLS.")),
    el("div", { class: "row" }, el("button", { class: "main" }, "Save"), m))), el("p", { class: "sub" }, `Version ${S.over.version}. Information only, not investment advice.`)];
}
const co = c => c.ticker ? el("button", { class: "link", onclick: () => go("target", c.ticker, "company") }, c.name || c.ticker) : c.name;
async function busy(btn, note, f) { btn.disabled = true; note.className = "sub"; note.textContent = "Working…"; try { note.textContent = await f() || ""; } catch (e) { note.className = "err"; note.textContent = e.message; } btn.disabled = false; }
async function watching() {
  const w = await api("/api/watch"), note = el("span", { class: "sub", role: "status" }), n2 = el("span", { class: "sub", role: "status" }), n3 = el("span", { class: "sub", role: "status" });
  const i = el("input", { type: "text", placeholder: "Company or ticker", "aria-label": "Company to follow" }), add = el("button", { class: "main" }, "Follow"), chk = el("button", {}, "Check now"), tst = el("button", { type: "button" }, "Send a test notification");
  chk.addEventListener("click", () => busy(chk, note, async () => { const r = await api("/api/watch/check", {}); await draw(true); return r.new ? `${r.new} new alerts` : "Nothing new."; }));
  tst.addEventListener("click", () => busy(tst, n3, async () => (await api("/api/watch/test", {})).ok ? "Sent. If nothing appeared, allow notifications from Script Editor in System Settings." : "Notifications could not be sent on this computer. Alerts still appear here."));
  const on = el("input", { type: "checkbox", checked: w.notify }), big = el("input", { type: "number", min: 10000, step: 10000, value: w.watch_trade, style: "width:130px" });
  const saveSet = async () => { await api("/api/settings", { notify: on.checked, watch_trade: Math.round(+big.value) || 1000000 }); n3.textContent = "Saved."; }; on.addEventListener("change", saveSet); big.addEventListener("change", saveSet);
  return [el("h1", {}, "Watchlist"), el("p", { class: "sub" }, `Follow companies and be told about new filings, large trades by their insiders, and changes to this app's sales estimates. The app checks about every ${w.every} minutes while it is open.`),
    card("Follow a company", null, el("form", { class: "row", style: "margin-top:10px", onsubmit: e => { e.preventDefault(); if (i.value.trim()) busy(add, n2, async () => { const r = await api("/api/watch", { text: i.value.trim() }); await draw(true); return r.name; }); } }, i, add, n2),
      w.companies.length ? table([["Company"], ["Sector"], ["Figures end"], ["Sales, last 12 months", 1], ["Change", 1], [""]], w.companies.map(c => [co(c), c.sector, c.end ? el("span", {}, day2(c.end), " ", c.older ? oldTag() : null) : "–", money(c.revenue?.now), change(c.revenue?.now, c.revenue?.before), el("button", { "aria-label": `Stop following ${c.name}`, onclick: async () => { await api("/api/watch", { remove: c.cik }); draw(true); } }, "Remove")])) : el("p", { class: "sub", style: "margin-top:12px" }, "You are not following any companies yet.")),
    w.companies.length ? card("Alerts", null, el("div", { class: "row", style: "margin-top:8px" }, chk, el("span", { class: "sub" }, w.checked ? `Last checked ${new Date(w.checked.at).toLocaleString()}.${w.checked.failed ? ` ${w.checked.failed} could not be checked.` : ""}` : "Not checked yet."), note),
      w.alerts.length ? table([["Company"], ["What happened"], ["Found"]], w.alerts.map(a => [co(a), el("span", {}, a.seen ? null : el("span", { class: "tag" }, "New"), a.seen ? null : " ", link(a.url, a.title)), new Date(a.at).toLocaleString(undefined, { month: "short", day: "numeric", hour: "numeric", minute: "2-digit" })])) : el("p", { class: "sub", style: "margin-top:12px" }, "No alerts yet. Only things filed after you followed a company appear here."),
      w.email ? null : el("p", { class: "sub", style: "margin-top:10px" }, "Insider trades need a contact email in Settings, because the SEC refuses those files without one.")) : null,
    card("Notifications", null, el("label", { class: "row", style: "margin:10px 0" }, on, "Show system notifications"), el("label", { class: "row", style: "margin-bottom:10px" }, "Smallest insider trade to report, in dollars", big), el("div", { class: "row" }, tst, n3))];
}
async function holdingsPage() {
  const h = await api("/api/own"), log = el("div", { role: "status", style: "margin-top:8px" }), t = el("textarea", { rows: 5, "aria-label": "Your holdings", placeholder: "One on each line, for example:\nAAPL 10\nMSFT $4,000" });
  const done = async f => { log.replaceChildren(el("p", { class: "sub" }, "Reading, then looking up each company…")); try { const r = await f(); S.ownNote = `${r.saved} holdings read.` + (r.skipped.length ? ` Left out because they are not plain shares: ${r.skipped.join(", ")}.` : ""); await draw(true); } catch (e) { log.replaceChildren(el("p", { class: "err" }, e.message)); } };
  const n = el("span", { class: "sub", role: "status" }), all = el("button", {}, "Follow all of these"); all.addEventListener("click", () => busy(all, n, async () => { const r = await api("/api/watch", { holdings: true }); return "Added to your watchlist." + (r.failed.length ? ` Could not add ${r.failed.join(", ")}.` : ""); }));
  if (S.ownNote) log.append(el("p", {}, S.ownNote)); S.ownNote = null;
  const input = card(h.rows.length ? "Replace the list" : "Add your holdings", "Your list stays on this computer. To find each company the app looks up its ticker with the SEC, and never sends amounts.", dropBox("Drop your broker's export here (CSV or Excel)", ".csv,.tsv,.xlsx,.txt", false, fs => done(() => send("own", fs[0]))), t, el("div", { class: "row", style: "margin-top:8px" }, el("button", { class: "main", onclick: () => { if (t.value.trim()) done(() => api("/api/own", { text: t.value })); } }, "Use this list"), h.rows.length ? el("button", { onclick: async () => { await api("/api/own", { clear: true }); draw(); } }, "Delete my holdings") : null), log);
  const out = [el("h1", {}, "My holdings"), el("p", { class: "sub" }, "See which sectors you are in and which companies' figures are out of date. It does not say what to buy or sell.")];
  if (!h.rows.length) return [...out, input];
  return [...out,
    card("By sector", h.total ? `${money(h.total)} in total.${h.unpriced.length ? ` No price for ${h.unpriced.join(", ")}, so they are not in the shares below.` : ""}` : "No prices are on file, so only the number of holdings is shown.",
      table([["Sector"], ["Holdings", 1], ["Value", 1], ["Share of your list"]], h.sectors.map(s => [s.sector, String(s.holdings), s.value ? money(s.value) : "–", s.share == null ? "–" : el("div", { class: "meter" }, el("b", {}, s.share.toFixed(0) + "%"), el("div", { class: "track" }, el("i", { style: `width:${Math.min(100, s.share)}%` })))])),
      h.sectors.some(s => s.sector === "Funds and others") ? el("p", { class: "sub", style: "margin-top:10px" }, "Funds and others: tickers that are not companies reporting results to the SEC. A fund holds many companies, so you are probably more exposed to some sectors than this shows.") : null),
    card("Figures that are out of date", null, h.old.length ? el("ul", { class: "find" }, h.old.map(o => el("li", {}, oldTag(o.end), ` ${o.name}: ${o.quarters === 1 ? "one quarter" : `${o.quarters} quarters`} behind most companies.`))) : el("p", { style: "margin-top:8px" }, `Every company in your list has figures for the quarter ending around ${day2(h.quarter)}.`)),
    card("Each holding", null, table([["Holding"], ["Sector"], ["Value", 1], ["Share", 1], ["Figures end"], ["Sales change", 1]], h.rows.map(r => [r.name ? co(r) : r.ticker, r.sector, el("span", {}, money(r.value), r.basis ? el("div", { class: "sub" }, r.basis === "your list" ? "from your list" : `price of ${day2(r.basis)}`) : null), r.share == null ? "–" : r.share.toFixed(1) + "%", r.end ? el("span", {}, day2(r.end), " ", r.behind ? oldTag() : null) : "–", change(r.revenue?.now, r.revenue?.before)])), el("div", { class: "row", style: "margin-top:12px" }, all, n)),
    input];
}
async function comparePage() {
  const names = S.cmp || ["", "", "", ""], ins = names.map((v, k) => el("input", { type: "text", value: v, style: "width:170px", placeholder: k < 2 ? "Company or ticker" : "Optional", "aria-label": `Company ${k + 1}` })), btn = el("button", { class: "main" }, "Compare"), note = el("p", { class: "sub", role: "status", style: "margin-top:8px" }), box = el("div", { style: "display:grid;gap:20px" });
  const show = r => {
    const C = r.companies, row = (label, f) => [label, ...C.map(f)], P1 = v => v == null ? "–" : v.toFixed(1).replace("-", "−") + "%", have = f => C.some(c => f(c) != null);
    const tab = rows => el("div", { class: "even" }, table([[""], ...C.map(c => [c.ticker, 1])], rows.filter(Boolean))), fl = (k, l) => have(c => c.flows[k]) && row(l, c => c.flows[k] ? el("span", {}, money(c.flows[k].now), el("div", {}, change(c.flows[k].now, c.flows[k].before))) : "–");
    box.replaceChildren(...[
      card("Results", `12 months ending around ${day2(r.quarter)}, in US dollars, with the change on the year before.`, r.old ? el("p", { class: "note" }, oldTag(r.quarter), ` This is the newest quarter all of them have figures for. Most companies have reported to ${day2(r.newest)}.`) : null, r.days_apart > 20 ? el("p", { class: "sub", style: "margin-top:8px" }, `Their periods end up to ${r.days_apart} days apart.`) : null,
        tab([row("Company", c => co(c)), row("Sector", c => c.sector), row("Period ends", c => day2(c.end)), fl("revenue", "Sales"), fl("operating_income", "Operating income"), row("Operating margin", c => P1(c.margin)), fl("net_income", "Net income"), row("Net margin", c => P1(c.net_margin)), have(c => c.free_cash) && row("Free cash flow", c => money(c.free_cash))])),
      card("Where the money goes", null, tab([["capex", "Equipment and buildings"], ["rnd", "Research and development"], ["acquisitions", "Acquisitions"], ["buybacks", "Share buybacks"], ["dividends", "Dividends"]].map(([k, l]) => fl(k, l)))),
      have(c => c.estimate) || C.some(c => Object.keys(c.chances).length) ? card("What this app expects", "Its own estimates for the 12 months after the period above, not Wall Street's.", tab([row("Sales estimate", c => c.estimate ? el("span", {}, money(c.estimate.base), el("div", { class: "sub" }, `${money(c.estimate.low)} to ${money(c.estimate.high)}`)) : "–"), ...Object.entries(r.labels).map(([k, l]) => have(c => c.chances[k]) && row("Chance: " + l[0].toLowerCase() + l.slice(1), c => c.chances[k] == null ? "–" : P(c.chances[k])))])) : null,
      have(c => c.value?.measures) ? card("Valuation", "At the latest SEC share prices, two to six weeks old.", tab([row("Company value on the market", c => money(c.value?.market_cap)), ...MEASURES.map(([k, l, u]) => have(c => c.value?.measures?.[k]) && row(l, c => mult(c.value?.measures?.[k], u)))])) : null,
      have(c => c.funds) || have(c => c.insiders) ? card("Who is buying", "Fund managers over the last reported quarter, and directors and officers on the open market.", tab([row("Fund managers, net", c => c.funds == null ? "–" : signed(c.funds)), have(c => c.insiders) && row("Insiders bought", c => c.insiders ? money(c.insiders.bought) : "–"), have(c => c.insiders) && row("Insiders sold", c => c.insiders ? money(c.insiders.sold) : "–")])) : null,
      el("p", { class: "sub" }, "Information only, not investment advice.")].filter(Boolean));
  };
  if (S.cmpResult) show(S.cmpResult);
  return [el("h1", {}, "Compare"), card(null, null, el("p", {}, "Put two to four companies side by side. All of them are measured over 12 months that end around the same quarter."), el("form", { class: "row", style: "margin-top:12px", onsubmit: e => { e.preventDefault(); S.cmp = ins.map(x => x.value.trim()); box.replaceChildren(); S.cmpResult = null; busy(btn, note, async () => { show(S.cmpResult = await api("/api/compare", { names: S.cmp })); }); } }, ins, btn), note), box];
}
const VIEWS = { market: ["Market", market], target: ["Targets", target], compare: ["Compare", comparePage], predict: ["Predict", predictPage], watch: ["Watchlist", watching], own: ["My holdings", holdingsPage], career: ["Career", career], files: ["Your files", files], improve: ["Improvement", improve], sources: ["Sources", srcs], settings: ["Settings", settings] };
const THEMES = { auto: "Theme: auto", light: "Theme: light", dark: "Theme: dark" }, sys = matchMedia("(prefers-color-scheme:dark)");
function paintTheme(t) { S.theme = THEMES[t] ? t : "auto"; document.documentElement.dataset.theme = S.theme === "auto" ? (sys.matches ? "dark" : "light") : S.theme; $("#theme").textContent = THEMES[S.theme]; }
paintTheme("auto"); sys.addEventListener("change", () => { paintTheme(S.theme); draw(true); });
$("#theme").addEventListener("click", async () => { const k = Object.keys(THEMES); paintTheme(k[(k.indexOf(S.theme) + 1) % 3]); await api("/api/settings", { theme: S.theme }); draw(true); });
function tapeStrip() {      // company spending, not share prices
  const t = S.over?.tape, b = $("#tape"); b.hidden = !t?.items.length; if (b.hidden || b.dataset.at === t.at) return; b.dataset.at = t.at;
  const one = off => t.items.map(m => el("button", { tabindex: off ? -1 : null, "aria-hidden": off ? "true" : null, onclick: () => go("target", m.ticker, "company") }, el("b", {}, m.ticker), `${m.label.toLowerCase()} ${money(m.now)}`, change(m.now, m.before)));
  b.replaceChildren(el("span", { class: "when" }, `Biggest spending changes, year to ${day2(t.quarter)}`), el("div", { class: "run" }, el("div", {}, one(false), one(true))));
}
document.addEventListener("keydown", e => {
  if (e.metaKey || e.ctrlKey || e.altKey || /INPUT|TEXTAREA|SELECT/.test(document.activeElement?.tagName)) { if (e.key === "Escape") document.activeElement?.blur(); return; }
  if (e.key === "/") { e.preventDefault(); $("#q").focus(); $("#q").select(); } else if (/^[1-9]$/.test(e.key)) { const k = Object.keys(VIEWS)[e.key - 1]; if (k) { S.view = k; if (k === "target") S.key = null; draw(); } }
});
let drawing = 0;
// Neighboring half-width panels share two columns, so a short one leaves no hole beside a tall one.
function pack(kids) {
  const out = []; let run = [];
  const flush = () => { if (run.length > 1) out.push(el("div", { class: "cols" }, run)); else run.forEach(k => { k.classList.remove("half"); out.push(k); }); run = []; };
  for (const k of kids) if (k.classList?.contains("half")) run.push(k); else { flush(); out.push(k); }
  flush(); return out;
}
async function draw(keep) {
  const id = ++drawing, y = scrollY;
  $("#nav").replaceChildren(...Object.entries(VIEWS).map(([k, [n]], i) => el("button", { "aria-current": S.view === k ? "page" : null, onclick: () => { S.view = k; if (k === "target") S.key = null; draw(); } }, n, k === "watch" && S.over?.alerts ? el("span", { class: "tag", style: "margin-left:6px" }, String(S.over.alerts)) : null, i < 9 ? el("kbd", { "aria-hidden": "true" }, String(i + 1)) : null)));
  let kids; try { S.over = await api("/api/overview"); kids = await VIEWS[S.view][1](); } catch (e) { kids = [el("p", { class: "err" }, e.message)]; }
  if (id !== drawing) return;
  if (S.over && !S.themed) { S.themed = true; paintTheme(S.over.theme); if (S.view === "market") return draw(keep); }
  tapeStrip();
  $("#tip").hidden = true; $("#main").replaceChildren(...pack(kids.flat().filter(Boolean))); scrollTo(0, keep ? y : 0);
}
async function go(kind, text = "", how = "auto") {
  try { await api("/api/start", { kind, text, how }); S.asked = kind === "target" ? text : null; poll(); if (kind === "market") draw(true); } catch (e) { bar(el("span", { class: "err" }, e.message)); }
}
function bar(...k) { const p = $("#progress"); k = k.filter(Boolean); p.hidden = !k.length; p.replaceChildren(...k); }
async function poll() {
  if (S.polling) return; S.polling = true;
  try {
    for (;;) {
      const s = await api("/api/status");
      if (!s.running) {
        if (s.error) bar(el("span", { class: "err", style: "flex:1" }, s.error), el("button", { onclick: () => bar() }, "Close")); else bar();
        const seen = s.result && S.shown === s.result, here = S.view === (s.result === "market" ? "market" : "target") && (s.result === "market" || S.key === s.result); S.shown = null; S.polling = false;
        if (s.result && !seen) { S.view = s.result === "market" ? "market" : "target"; if (s.result !== "market") S.key = s.result; }
        if (!seen || here) draw(seen); return;
      }
      if (s.ready && s.ready !== S.shown && (s.job?.text || s.ready === "market")) { S.shown = s.ready; if (S.view === "market" || S.view === "target") { S.view = s.ready === "market" ? "market" : "target"; if (s.ready !== "market") S.key = s.ready; draw(); } }
      bar(el("span", {}, s.phase + (s.note ? `: ${s.note}` : "")), s.total ? el("div", { class: "track" }, el("i", { style: `width:${100 * s.done / s.total}%` })) : el("span", { style: "flex:1" }), s.total ? el("span", { class: "sub" }, `${s.done} of ${s.total}`) : null, el("button", { onclick: () => api("/api/stop", {}) }, "Stop"));
      await new Promise(r => setTimeout(r, 700));
    }
  } catch (e) { bar(el("span", { class: "err" }, "The app stopped answering. Close it and open it again.")); }
  S.polling = false;
}
$("#search").addEventListener("submit", e => { e.preventDefault(); const t = $("#q").value.trim(); if (t) go("target", t, $("#how").value); });
draw().then(() => { if (S.over?.status.running) poll(); });
