"use strict";
/* Сторінка «Підсумки місяця». */

const $ = (id) => document.getElementById(id);
const esc = (s) => String(s ?? "").replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
const charts = {};
const GENITIVE = ["січня", "лютого", "березня", "квітня", "травня", "червня", "липня", "серпня",
  "вересня", "жовтня", "листопада", "грудня"];
let data = null;

function num(v, digits = 0) {
  if (v === null || v === undefined || Number.isNaN(v)) return "—";
  return v.toLocaleString("uk-UA", { maximumFractionDigits: digits });
}
function compact(v) {
  if (v === null || v === undefined) return "—";
  if (Math.abs(v) >= 10000) return (v / 1000).toLocaleString("uk-UA", { maximumFractionDigits: 1 }) + " тис";
  return Math.round(v).toLocaleString("uk-UA");
}
function cssVar(n) { return getComputedStyle(document.documentElement).getPropertyValue(n).trim(); }
function delta(cur, prev, invert) {
  if (cur == null || prev == null || prev === 0) return '<span class="delta flat">немає даних за минулий місяць</span>';
  const ch = ((cur - prev) / Math.abs(prev)) * 100;
  const good = invert ? ch < 0 : ch > 0;
  const cls = Math.abs(ch) < 1 ? "flat" : good ? "up" : "down";
  return `<span class="delta ${cls}">${ch > 0 ? "+" : ""}${num(ch)}% до минулого місяця</span>`;
}

function monthParam() {
  return new URLSearchParams(location.search).get("month");
}

async function load(month) {
  const q = month ? "?month=" + month : "";
  const res = await fetch("/api/report" + q);
  data = await res.json();
  if (data.error) throw new Error(data.error);
  render();
}

function render() {
  const d = data, k = d.kpis, p = d.prev;
  const [y, m] = d.month.split("-").map(Number);
  document.title = `VISION · Підсумки ${GENITIVE[m - 1]} ${y}`;
  $("title").textContent = `Підсумки ${GENITIVE[m - 1]} ${y}`;
  $("subtitle").textContent = (d.account ? "@" + d.account.username + " · " : "") +
    (d.complete ? "місяць завершено" : `місяць ще триває — дані на ${new Date().toLocaleDateString("uk-UA")}`);

  $("month").innerHTML = d.months.map((x) => `<option value="${x.key}" ${x.key === d.month ? "selected" : ""}>${x.label}</option>`).join("");

  const banner = $("banner");
  const firstIdx = d.series.reach.findIndex((v) => v != null);
  let note = "";
  if (firstIdx === -1) note = "За цей місяць немає денної статистики: Instagram віддає її лише за останні 30 днів, а VISION тоді ще не був запущений. Публікації за місяць показані повністю.";
  else if (firstIdx > 0) note = `Охоплення, перегляди та підписки за цей місяць є лише з ${new Date(d.series.dates[firstIdx]).toLocaleDateString("uk-UA", { day: "numeric", month: "long" })}: раніше Instagram їх уже не віддає. Публікації пораховані за весь місяць.`;
  banner.hidden = !note;
  banner.innerHTML = note;

  const net = k.follows != null && k.unfollows != null ? k.follows - k.unfollows : null;
  const prevNet = p.follows != null && p.unfollows != null ? p.follows - p.unfollows : null;
  const cards = [
    ["Охоплення (сума по днях)", compact(k.reach), delta(k.reach, p.reach)],
    ["Перегляди", compact(k.views), delta(k.views, p.views)],
    ["Взаємодії", compact(k.interactions), delta(k.interactions, p.interactions)],
    ["Підписалися", num(k.follows), delta(k.follows, p.follows)],
    ["Відписалися", num(k.unfollows), delta(k.unfollows, p.unfollows, true)],
    ["Чистий приріст", net == null ? "—" : (net > 0 ? "+" : "") + num(net), delta(net, prevNet)],
    ["Публікацій / сторіс", `${num(k.posts)} / ${num(k.stories)}`, delta(k.posts, p.posts)],
    ["Середнє охоплення поста", compact(k.avg_reach), delta(k.avg_reach, p.avg_reach)],
    ["ER від охоплення", k.avg_er == null ? "—" : num(k.avg_er, 1) + "%", delta(k.avg_er, p.avg_er)],
  ];
  $("kpis").innerHTML = cards.map(([l, v, dl]) => `<div class="kpi"><div class="label">${l}</div><div class="value">${v}</div>${dl}</div>`).join("");

  $("tipsCard").hidden = !d.tips.length;
  $("tips").innerHTML = d.tips.map((t) => `<li>${esc(t)}</li>`).join("");

  renderStory(d, net, m, y);
  renderCharts(d);

  const top = d.posts.slice().sort((a, b) => b.reach - a.reach).slice(0, 5);
  $("top").innerHTML = "<tr><th style='text-align:left'>Публікація</th><th>Охоплення</th><th>Збер.</th><th>ER</th></tr>" +
    (top.length ? top.map((x) => `<tr><td class="caption"><a class="clamp" href="${esc(x.permalink)}" target="_blank" rel="noopener">${esc(x.caption) || "без підпису"}</a>
      <div class="muted small"><span class="chip">${esc(x.format)}</span> ${new Date(x.timestamp).toLocaleDateString("uk-UA", { day: "numeric", month: "short" })}</div></td>
      <td>${num(x.reach)}</td><td>${num(x.saved)}</td><td>${x.er == null ? "—" : num(x.er, 1) + "%"}</td></tr>`).join("")
      : '<tr><td class="muted">Немає публікацій</td></tr>');

  $("formats").innerHTML = "<tr><th>Формат</th><th>К-сть</th><th>Сер. охоплення</th><th>Сер. ER</th></tr>" +
    d.formats.map((f) => `<tr><td><span class="chip">${esc(f.format)}</span></td><td>${f.count}</td><td>${compact(f.avg_reach)}</td>
      <td>${f.avg_er == null ? "—" : num(f.avg_er, 1) + "%"}</td></tr>`).join("");

  const r = d.retention || {};
  $("retKpis").innerHTML = r.count ? [
    [num(r.avg_watch, 1) + " с", "в середньому дивляться"],
    [r.views_per_reach ? num(r.views_per_reach, 2) : "—", "переглядів на глядача"],
    [r.total_watch_hours ? num(r.total_watch_hours) + " год" : "—", "загальний час перегляду"],
  ].map(([v, l]) => `<div><div class="v">${v}</div><div class="l">${l}</div></div>`).join("") : '<span class="muted small">Немає Reels з даними за місяць</span>';

  $("footer").textContent = `Сформовано VISION ${new Date().toLocaleString("uk-UA")}.`;
}

function renderStory(d, net, m, y) {
  const k = d.kpis;
  const top = d.posts.slice().sort((a, b) => b.reach - a.reach)[0];
  const best = d.formats.filter((f) => f.format !== "Сторіс" && f.count >= 2).sort((a, b) => (b.avg_reach || 0) - (a.avg_reach || 0))[0];
  const cell = (v, l, acc) => `<div><div class="s-v ${acc ? "acc" : ""}">${v}</div><div class="s-l">${l}</div></div>`;
  $("story").innerHTML = `
    <div class="s-brand">VISION<i></i></div>
    <div class="s-user">${d.account ? "@" + esc(d.account.username) : ""}</div>
    <div class="s-title">підсумки<br><span>${GENITIVE[m - 1]}</span> ${y}</div>
    <div class="s-grid">
      ${cell(compact(k.reach), "охоплення", true)}
      ${cell(compact(k.views), "перегляди")}
      ${cell(net == null ? "—" : (net > 0 ? "+" : "") + num(net), "підписників", true)}
      ${cell(compact(k.interactions), "взаємодій")}
      ${cell(num(k.posts), "публікацій")}
      ${cell(k.avg_er == null ? "—" : num(k.avg_er, 1) + "%", "залученість")}
    </div>
    ${best ? `<div class="s-l" style="margin-top:4px">найкращий формат: <b style="color:#fff">${esc(best.format)}</b></div>` : ""}
    ${top ? `<div class="s-top"><div class="s-l">топ-публікація</div><div class="cap">${esc((top.caption || "без підпису").slice(0, 120))}</div>
      <div class="num">${num(top.reach)} охоплення</div></div>` : ""}
    <div class="s-foot"><span>${d.complete ? "" : "місяць ще триває"}</span><span>vision</span></div>`;
}

function chart(id, type, labels, datasets, stacked) {
  if (typeof Chart === "undefined") return;
  if (charts[id]) charts[id].destroy();
  const grid = cssVar("--line"), text = cssVar("--muted");
  Chart.defaults.font.family = getComputedStyle(document.body).fontFamily;
  charts[id] = new Chart($(id), {
    type, data: { labels, datasets },
    options: {
      responsive: true, maintainAspectRatio: false, spanGaps: true, animation: false,
      interaction: { mode: "index", intersect: false },
      plugins: { legend: { display: datasets.length > 1, labels: { color: text, boxWidth: 12 } } },
      scales: {
        x: { stacked, grid: { display: false }, ticks: { color: text, maxTicksLimit: 8 } },
        y: { stacked, grid: { color: grid }, ticks: { color: text }, beginAtZero: true },
      },
      elements: { point: { radius: 0 }, line: { tension: 0.3, borderWidth: 2 } },
    },
  });
}

function renderCharts(d) {
  const s = d.series;
  const labels = s.dates.map((x) => new Date(x).toLocaleDateString("uk-UA", { day: "numeric", month: "short" }));
  const acc = cssVar("--accent");
  chart("chReach", "line", labels, [
    { label: "Охоплення", data: s.reach, borderColor: acc, backgroundColor: acc },
    { label: "Перегляди", data: s.views, borderColor: "rgba(255,255,255,.55)", backgroundColor: "rgba(255,255,255,.55)" },
  ]);
  chart("chFollows", "bar", labels, [
    { label: "Підписалися", data: s.follows, backgroundColor: acc, borderRadius: 3 },
    { label: "Відписалися", data: s.unfollows.map((v) => (v == null ? null : -v)), backgroundColor: cssVar("--bad"), borderRadius: 3 },
  ], true);
}

$("month").onchange = (e) => {
  history.replaceState(null, "", "?month=" + e.target.value);
  load(e.target.value).catch(showError);
};

$("pdf").onclick = () => window.print();

$("png").onclick = async () => {
  if (typeof html2canvas === "undefined") { alert("Не завантажилася бібліотека для картинок — потрібен інтернет."); return; }
  const el = $("story");
  const canvas = await html2canvas(el, { backgroundColor: "#000", scale: 1080 / el.offsetWidth, useCORS: true });
  const a = document.createElement("a");
  a.download = `vision-pidsumky-${data.month}.png`;
  a.href = canvas.toDataURL("image/png");
  a.click();
};

function showError(e) {
  const b = $("banner");
  b.hidden = false;
  b.innerHTML = "<b>Не вдалося завантажити звіт:</b> " + esc(e.message || e);
}

load(monthParam()).catch(showError);
