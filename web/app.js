"use strict";

const byId = id => document.getElementById(id);
const dataset = JSON.parse(byId("data").textContent);
const phase = {
  overview: ["Liquidity drought", "Synthetic replay", "BTC / USDT · Hourly · Jan 1–15, 2025 UTC"],
  execution: ["Execution audit", "Paper ledger", "BTC / USDT · Synthetic replay"],
  research: ["Research evidence", "Historical holdout", "Binance Vision · BTC, ETH, SOL and XRP / USDT"]
};
const colors = {strategy: "#c4fa84", matched: "#9ab7cd", stress: "#e9ac77"};
const dateLabel = new Intl.DateTimeFormat("en-US", {timeZone: "UTC", month: "short", day: "numeric"});
const clockLabel = new Intl.DateTimeFormat("en-GB", {timeZone:"UTC", day:"numeric", month:"short", hour:"2-digit", minute:"2-digit"});
const money = new Intl.NumberFormat("en-US", {style:"currency", currency:"USD", minimumFractionDigits:2, maximumFractionDigits:2});
const number = (n, d = 0) => new Intl.NumberFormat("en-US", {maximumFractionDigits:d}).format(n);
const percentage = (n,d = 2) => new Intl.NumberFormat("en-US",{style:"percent", minimumFractionDigits:d, maximumFractionDigits:d}).format(n);
const sign = (n, d = 2) => n.toFixed(d);
const clock = seconds => clockLabel.format(seconds * 1000).replace(",", "");
const position = seconds => dateLabel.format(seconds * 1000);
const moneyUnits = n => money.format(n / 1e6);
const keyFor = (method, profile = byId("profile").value) => [byId("mode").value, profile, method].join("-");
const run = (method, profile) => dataset.runs[keyFor(method, profile)];
const strategy = () => run("strategy");
const slider = byId("timeline");
let replay = null;
let auditPage = 0;
let report = null;

function el(tag,text,cls) {
  const node = document.createElement(tag);
  if (text !== undefined) node.textContent = text;
  if (cls) node.className = cls;
  return node;
}

function metrics(id, rows) {
  byId(id).replaceChildren(...rows.map(([title,value,foot,cls]) => {
    const card = el("div",undefined,"metric");
    card.append(el("div",title,"label"),el("strong",value,cls),el("small",foot));
    return card;
  }));
}

function termList(id, rows) {
  byId(id).replaceChildren(...rows.flatMap(([term,value]) => [el("dt",term),el("dd",value)]));
}

function table(id, rows, empty) {
  const tbody = byId(id).tBodies[0];
  if (!rows.length) {
    const row = el("tr");
    const cell = el("td",empty);
    cell.colSpan = byId(id).tHead.rows[0].cells.length;
    row.append(cell);
    tbody.replaceChildren(row);
    return;
  }
  tbody.replaceChildren(...rows.map(values => {
    const row = el("tr");
    for (const value of values) row.append(el("td",value));
    return row;
  }));
}

function series() {
  const active = byId("profile").value;
  const alternate = active === "normal" ? "fees" : "normal";
  const namedProfiles = {normal:"normal fees",fees:"stressed fees"};
  return [
    ["Strategy", colors.strategy, strategy().result.hourly, []],
    ["Matched passive", colors.matched, run("matched").result.hourly, []],
    ["Strategy · " + namedProfiles[alternate], colors.stress, run("strategy",alternate).result.hourly, [4,4]]
  ];
}

function renderLegend() {
  byId("legend").replaceChildren(...series().map(([name,color]) => {
    const label = el("span");
    const symbol = el("i",undefined,"key");
    symbol.style.background = color;
    label.append(symbol,name);
    return label;
  }));
}

function chart() {
  if (byId("overview").hidden) return;
  const canvas = byId("equity");
  const size = canvas.getBoundingClientRect();
  if (size.width < 40 || size.height < 40) return;
  const device = window.devicePixelRatio || 1;
  canvas.width = Math.round(size.width * device);
  canvas.height = Math.round(size.height * device);
  const ctx = canvas.getContext("2d");
  ctx.scale(device,device);
  const left = 58, top = 12, right = size.width - 13, bottom = size.height - 26;
  const current = Number(slider.value);
  const groups = series();
  const points = groups[0][2];
  const from = points[0][0], to = points.at(-1)[0];
  const values = groups.flatMap(item => item[2].map(row => row[1] / 1e6));
  const min = Math.min(...values), max = Math.max(...values);
  const step = Math.max(10, Math.ceil((max - min) / 50) * 10);
  const base = Math.floor(min / step) * step;
  const ceiling = Math.max(base + step * 3, Math.ceil(max / step) * step);
  const x = value => left + (value - from) * (right-left) / (to-from);
  const y = value => bottom - (value / 1e6 - base) * (bottom-top) / (ceiling-base);
  ctx.font = "10px monospace";
  ctx.textBaseline = "middle";
  for (const item of dataset.schedule) {
    ctx.fillStyle = item.title === "Liquidity drought" ? "#e9ac7713" : "#91a4bb0a";
    const start = Math.max(left,x(item.start));
    ctx.fillRect(start,top,Math.max(0,x(item.end) - start),bottom-top);
  }
  for (let value = base; value <= ceiling; value += step) {
    ctx.fillStyle = "#859388";
    ctx.textAlign = "right";
    ctx.fillText("$" + number(value),left-8,y(value*1e6));
    ctx.strokeStyle = "#2e362f";
    ctx.beginPath();
    ctx.moveTo(left,y(value*1e6));
    ctx.lineTo(right,y(value*1e6));
    ctx.stroke();
  }
  const intervals = right-left > 600 ? 7 : 4;
  for (let i = 0; i <= intervals; i++) {
    const stamp = from + (to-from)*i/intervals;
    ctx.textAlign = i === 0 ? "left" : i === intervals ? "right" : "center";
    ctx.fillStyle = "#859388";
    ctx.fillText(position(stamp),x(stamp),bottom+14);
  }
  const gradient = ctx.createLinearGradient(0,top,0,bottom);
  gradient.addColorStop(0,"#c4fa8429");
  gradient.addColorStop(1,"#c4fa8403");
  ctx.beginPath();
  ctx.moveTo(x(from),bottom);
  points.forEach(([timestamp,value]) => ctx.lineTo(x(timestamp),y(value)));
  ctx.lineTo(x(to),bottom);
  ctx.fillStyle = gradient;
  ctx.fill();
  for (const [,color,curve,dashes] of groups.slice().reverse()) {
    ctx.strokeStyle = color;
    ctx.setLineDash(dashes);
    ctx.lineWidth = color === colors.strategy ? 2 : 1.3;
    ctx.beginPath();
    curve.forEach(([timestamp,value],i) => i ? ctx.lineTo(x(timestamp),y(value)) : ctx.moveTo(x(timestamp),y(value)));
    ctx.stroke();
  }
  const [timestamp,value] = points[current];
  ctx.setLineDash([3,4]);
  ctx.lineWidth = 1;
  ctx.strokeStyle = "#9bad9b";
  ctx.beginPath();ctx.moveTo(x(timestamp),top);ctx.lineTo(x(timestamp),bottom);ctx.stroke();
  ctx.setLineDash([]);
  ctx.beginPath();
  ctx.fillStyle = colors.strategy;
  ctx.arc(x(timestamp),y(value),4,0,Math.PI*2);ctx.fill();
}

function renderReplay() {
  const here = Number(slider.value);
  const current = strategy();
  const initial = current.rules.initial;
  const [timestamp,value,drawdown,expo] = current.result.hourly[here];
  const passive = run("matched").result.hourly[here][1];
  const recent = current.ledger.filter(row => row[0] <= timestamp && row[1] === "fill");
  const fees = recent.reduce((total,row) => total + row[6],0);
  const ret = value / initial - 1;
  byId("clock").textContent = clock(timestamp) + " UTC";
  slider.setAttribute("aria-valuetext",clock(timestamp));
  metrics("metrics",[
    ["Strategy return", percentage(ret), moneyUnits(value) + " equity", ret >= 0 ? "positive" : "negative"],
    ["Matched passive", percentage(passive / initial - 1), moneyUnits(passive) + " equity"],
    ["Drawdown", percentage(drawdown / 1e4), percentage(expo / 1e4) + " current exposure"],
    ["Fees paid", moneyUnits(fees), number(recent.length) + " fills to this point"]
  ]);
  for (const [i,item] of Array.from(byId("zones").children).entries()) {
    const zone = dataset.schedule[i];
    item.setAttribute("aria-pressed", String(zone.start < timestamp && timestamp <= zone.end));
  }
  table("recent",recent.slice(-5).reverse().map(row => [
    clock(row[0]), "#" + row[2], row[3], number(row[4] / 1e8,8), number(row[5] / 1e6,2),
    number(row[6] / 1e6,6), row[11]
  ]),"No fills at this point in the replay.");
  chart();
}

function playbackStop() {
  window.clearInterval(replay);
  replay = null;
  byId("play").setAttribute("aria-label","Play replay");
  byId("play").innerHTML = "▶ <span>Play</span>";
}

function move(index) {
  slider.value = Math.min(Number(slider.max),Math.max(0,index));
  renderReplay();
}

function playbackStart() {
  byId("play").setAttribute("aria-label","Pause replay");
  byId("play").innerHTML = "Ⅱ <span>Pause</span>";
  if (slider.value === slider.max) move(0);
  replay = window.setInterval(() => {
    move(Number(slider.value) + (Number(byId("speed").value) === 30 ? 3 : 1));
    if (slider.value === slider.max) playbackStop();
  },Number(byId("speed").value));
}

function renderZones() {
  byId("zones").replaceChildren(...dataset.schedule.map(item => {
    const button = el("button",undefined,"zone");
    const copy = el("span");
    copy.append(el("strong",item.title),el("small",position(item.start) + " – " + position(item.end)));
    button.append(el("i",undefined,"zone-bullet"),copy,el("span","↗","arrow"));
    button.addEventListener("click",() => {
      playbackStop();
      move(strategy().result.hourly.findIndex(row => row[0] > item.start));
    });
    return button;
  }));
}

function renderAudit() {
  const audit = run(byId("audit-run").value);
  const filter = byId("audit-filter").value;
  const records = audit.ledger.filter(row => filter === "all" || row[1] === filter).reverse();
  const perPage = 20;
  const pages = Math.max(1, Math.ceil(records.length / perPage));
  auditPage = Math.max(0,Math.min(auditPage,pages-1));
  byId("previous").disabled = auditPage === 0;
  byId("next").disabled = auditPage + 1 >= pages;
  byId("page-status").textContent = `${auditPage+1} / ${pages} · ${number(records.length)} events`;
  table("audit",records.slice(auditPage * perPage,(auditPage+1)*perPage).map(row => [
    clock(row[0]),row[1],row[2] ? "#" + row[2] : "·", row[3] || "·",
    number(row[4] / 1e8,8),number(row[5] / 1e6,2),number(row[6] / 1e6,6),
    number(row[7] / 1e6,2),number(row[8] / 1e6,2),number(row[9] / 1e8,8),
    number(row[10] / 1e8,8),row[11].replaceAll("_"," ")
  ]),"No events match this filter.");
  termList("hashes",[["Input",audit.input_sha256],["Trace",audit.trace_sha256]]);
}

function historyValid(value) {
  const fields = ["net","net_lower","excess_sharpe","excess_lower","days"];
  const rowFields = ["net","excess_sharpe","excess_lower","orders","unfilled_orders","no_trade_fraction","worst_asset_drawdown_bps"];
  return value && value.schema === 1 && ["positive","failed"].includes(value.decision)
    && value.primary && fields.every(name => Number.isFinite(value.primary[name]))
    && Array.isArray(value.comparisons) && value.comparisons.length <= 160
    && value.comparisons.length > 0 && value.completed === value.comparisons.length
    && value.comparisons.every(row => row && typeof row.name === "string" && row.name.length < 80
      && ["normal","fees","wide","thin","outage"].includes(row.profile)
      && rowFields.every(name => Number.isFinite(row[name])));
}

function renderHistory() {
  if (!report) return;
  const selected = byId("historical-profile").value;
  const primary = report.primary;
  metrics("history-metrics",[
    ["Primary decision", report.decision === "positive" ? "Positive" : "Failed", "Frozen continuation ensemble", report.decision === "positive" ? "positive" : "negative"],
    ["Net return", percentage(primary.net), "Lower bound " + percentage(primary.net_lower)],
    ["Excess Sharpe", sign(primary.excess_sharpe), "Lower bound " + sign(primary.excess_lower)],
    ["Comparisons", number(report.completed), number(primary.days) + " paired UTC days"]
  ]);
  table("history",report.comparisons.filter(row => selected === "All profiles" || row.profile === selected).map(row => [
    row.name,row.profile,percentage(row.net),sign(row.excess_sharpe),sign(row.excess_lower),
    number(row.orders),number(row.unfilled_orders),percentage(row.no_trade_fraction,1),percentage(row.worst_asset_drawdown_bps / 1e4)
  ]),"No matching comparisons.");
}

function route() {
  const routeId = location.hash.slice(1);
  const id = Object.hasOwn(phase,routeId) ? routeId : "overview";
  for (const panel of document.querySelectorAll("[data-view]")) panel.hidden = panel.id !== id;
  for (const link of document.querySelectorAll("[data-tab]")) {
    if (link.dataset.tab === id) link.setAttribute("aria-current","page");
    else link.removeAttribute("aria-current");
  }
  const [title,crumb,context] = phase[id];
  byId("page-title").textContent = title;
  byId("crumb").textContent = crumb;
  byId("context").textContent = context;
  byId("settings").hidden = id === "research";
  if (id !== "overview") playbackStop();
  if (id === "overview") renderReplay();
  if (id === "execution") renderAudit();
}

byId("seed").textContent = dataset.seed;
slider.max = strategy().result.hourly.length - 1;
slider.value = slider.max;
renderLegend();
renderZones();
termList("schedule",[
  ["Development","2022–2024 · four expanding folds, at least 72 hours of separation"],
  ["Frozen holdout","2025 · three seeds across continuation, reversal and placebo"],
  ["Inference","Paired UTC days, 14-day circular blocks, 2,000 resamples"],
  ["Execution","Five cost profiles · directional slippage, latency and participation cap"]
]);
for (const id of ["mode","profile"]) byId(id).addEventListener("change",() => {
  playbackStop();
  renderLegend();
  renderReplay();
  auditPage = 0;
  renderAudit();
});
for (const id of ["audit-run","audit-filter"]) byId(id).addEventListener("change",() => {
  auditPage = 0;
  renderAudit();
});
byId("previous").addEventListener("click",() => { auditPage--;renderAudit(); });
byId("next").addEventListener("click",() => { auditPage++;renderAudit(); });
byId("play").addEventListener("click",() => replay === null ? playbackStart() : playbackStop());
byId("speed").addEventListener("change",() => {
  if (replay !== null) { playbackStop();playbackStart(); }
});
slider.addEventListener("input",() => { playbackStop();renderReplay(); });
document.addEventListener("keydown",event => {
  if (event.key === "Escape" && replay !== null) playbackStop();
});
byId("import-report").addEventListener("change",async event => {
  const file = event.target.files[0];
  if (!file) return;
  try {
    if (file.size > 2_000_000) throw new Error("Report is too large.");
    const value = JSON.parse(await file.text());
    if (!historyValid(value)) throw new Error("Report does not match the holdout schema.");
    report = value;
    byId("historical-profile").replaceChildren(...["All profiles",...new Set(report.comparisons.map(row => row.profile))]
      .map(profile => el("option",profile)));
    byId("import-state").textContent = `Loaded ${file.name} · ${report.completed} comparisons`;
    byId("historical-result").hidden = false;
    renderHistory();
  } catch(error) {
    byId("import-state").textContent = error instanceof SyntaxError ? "Report contains invalid JSON." : error.message;
  } finally {
    event.target.value = "";
  }
});
byId("historical-profile").addEventListener("change",renderHistory);
window.addEventListener("hashchange",route);
new ResizeObserver(chart).observe(byId("equity"));
route();
