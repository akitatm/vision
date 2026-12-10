"use strict";

const state = { days: 30, data: null, postFormat: "Усі", sortKey: "date", charts: {} };
const $ = (id) => document.getElementById(id);
const nf = new Intl.NumberFormat("uk-UA");

function esc(s) {
  return String(s ?? "").replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
}
function num(v, digits = 0) {
  if (v === null || v === undefined || Number.isNaN(v)) return "—";
  return v.toLocaleString("uk-UA", { maximumFractionDigits: digits, minimumFractionDigits: 0 });
}
function compact(v) {
  if (v === null || v === undefined) return "—";
  if (Math.abs(v) >= 10000) return (v / 1000).toLocaleString("uk-UA", { maximumFractionDigits: 1 }) + " тис";
  return nf.format(Math.round(v));
}
function fmtDate(iso, withTime) {
  const d = new Date(iso);
  const opts = { day: "numeric", month: "short" };
  if (withTime) Object.assign(opts, { hour: "2-digit", minute: "2-digit" });
  return d.toLocaleString("uk-UA", opts);
}
function cssVar(name) { return getComputedStyle(document.documentElement).getPropertyValue(name).trim(); }

function delta(cur, prev, suffix = "%", invert = false) {
  if (cur == null || prev == null || prev === 0) return '<span class="delta flat">немає порівняння</span>';
  const ch = ((cur - prev) / Math.abs(prev)) * 100;
  const good = invert ? ch < 0 : ch > 0;
  const cls = Math.abs(ch) < 1 ? "flat" : good ? "up" : "down";
  const sign = ch > 0 ? "+" : "";
  return `<span class="delta ${cls}">${sign}${num(ch, 0)}${suffix} до минулого періоду</span>`;
}

async function load() {
  const res = await fetch(`/api/dashboard?days=${state.days}`);
  const data = await res.json();
  if (data.error) throw new Error(data.error);
  state.data = data;
  render();
}

function render() {
  const d = state.data;
  renderHeader(d);
  renderBanner(d);
  renderKpis(d);
  renderTips(d);
  renderCharts(d);
  renderFormats(d);
  renderHeatmap(d);
  renderPostFilter(d);
  renderPosts();
  renderStories(d);
  renderDemographics(d);
  renderFollows(d);
  renderRetention(d);
  const last = d.meta.last_collect ? new Date(d.meta.last_collect).toLocaleString("uk-UA") : "ще не було";
  let foot = `Останній збір даних: ${last}.`;
  if (d.meta.token_expires_at) foot += ` Токен дійсний до ${new Date(d.meta.token_expires_at).toLocaleDateString("uk-UA")} (продовжується автоматично).`;
  $("footer").textContent = foot;
}

const GREETINGS = {
  morning: ["доброго ранку, {n} ☀️", "ранок, {n}. кава і цифри ☕️", "прокинувся, {n}? глянемо, як минула ніч"],
  day: ["привіт, {n} 👋", "гарного дня, {n}", "{n}, як там охоплення?", "знову тут, {n}? погнали"],
  evening: ["добрий вечір, {n} 🌙", "вечір, {n}. підіб'ємо підсумки дня?", "{n}, саме час глянути цифри"],
  night: ["не спиться, {n}? 🌌", "нічний розбір, {n}?", "на добраніч, {n}. цифри не сплять"],
  any: ["з поверненням, {n}", "радий тебе бачити, {n} ✌️", "{n}, ти в праймі 🧘🏻‍♂️", "привіт, {n}. все ок, що ок для тебе",
        "{n}, подивимось, що залетіло", "погнали, {n} 🚀", "{n}, контент сам себе не зніме", "хей, {n}! цифри чекають"],
};

function renderGreeting() {
  const h = new Date().getHours();
  const part = h < 5 ? "night" : h < 12 ? "morning" : h < 18 ? "day" : h < 23 ? "evening" : "night";
  const pool = GREETINGS[part].concat(GREETINGS.any);
  const text = pool[Math.floor(Math.random() * pool.length)];
  const show = (name) => { $("greeting").innerHTML = esc(text).replace("{n}", '<span class="acc">' + esc(name) + '</span>'); };
  show("");
  fetch("/api/settings").then(r => r.json()).then(s => show(s.owner_name || "друже")).catch(() => show("друже"));
}

function renderHeader(d) {
  const a = d.account;
  $("heroName").textContent = a ? (a.name || "@" + a.username) : "Немає даних";
  const u = $("username");
  u.textContent = a ? "@" + a.username : "";
  u.href = a ? "https://www.instagram.com/" + a.username + "/" : "#";
  $("heroBio").textContent = a && a.biography ? a.biography : "";
  const link = $("heroLink");
  link.hidden = !(a && a.website);
  if (a && a.website) { link.href = a.website; link.textContent = a.website.replace(/^https?:\/\/(www\.)?/, "").replace(/\/$/, ""); }
  $("profileMeta").innerHTML = a ? [[a.followers, "підписників"], [a.follows, "підписок"], [a.media_count, "публікацій"]]
    .map(([v, l]) => `<div><div class="v">${num(v)}</div><div class="l">${l}</div></div>`).join("") : "";
  const av = $("avatar");
  av.textContent = a ? (a.username || "?")[0].toUpperCase() : "?";
  if (a && a.picture) {
    const img = new Image();
    img.onload = () => { av.style.backgroundImage = `url("${a.picture}")`; av.textContent = ""; };
    img.src = a.picture;
  }
  $("refresh").hidden = d.demo;
}

function renderBanner(d) {
  const b = $("banner");
  let html = "";
  if (d.demo) html = "<b>Демо-режим.</b> Цифри згенеровані. Щоб побачити свій акаунт, налаштуйте токен за інструкцією в README.md і запустіть <code>python3 server.py</code> без прапорця --demo.";
  else if (!d.meta.has_config) html = "<b>Немає config.json.</b> Скопіюйте config.example.json у config.json і вставте токен — інструкція в README.md.";
  else if (!d.account) html = "Даних поки немає. Натисніть «Оновити дані», перший збір займе кілька хвилин.";
  if (d.collect && d.collect.running) html = "Триває збір даних з Instagram… сторінка оновиться сама.";
  else if (d.collect && d.collect.last_error) html = "<b>Помилка останнього збору:</b> " + esc(d.collect.last_error);
  b.innerHTML = html;
  b.hidden = !html;
}

function renderKpis(d) {
  const k = d.kpis, p = d.prev;
  const growth = k.followers_growth;
  const cards = [
    ["Підписники", num(k.followers), growth == null ? '<span class="delta flat">історія накопичується</span>' :
      `<span class="delta ${growth > 0 ? "up" : growth < 0 ? "down" : "flat"}">${growth > 0 ? "+" : ""}${num(growth)} за період</span>`],
    ["Підписалися", num(k.follows), delta(k.follows, p.follows)],
    ["Відписалися", num(k.unfollows), delta(k.unfollows, p.unfollows, "%", true)],
    ["Охоплення (сума по днях)", compact(k.reach), delta(k.reach, p.reach)],
    ["Перегляди", compact(k.views), delta(k.views, p.views)],
    ["Взаємодії", compact(k.interactions), delta(k.interactions, p.interactions)],
    ["Публікацій / сторіс", `${num(k.posts)} / ${num(k.stories)}`, delta(k.posts, p.posts)],
    ["Середнє охоплення поста", compact(k.avg_reach), delta(k.avg_reach, p.avg_reach)],
    ["ER від охоплення", k.avg_er == null ? "—" : num(k.avg_er, 1) + "%", delta(k.avg_er, p.avg_er)],
    ["Кліки на посилання", num(k.link_taps), delta(k.link_taps, p.link_taps)],
  ];
  $("kpis").innerHTML = cards.map(([l, v, dl]) =>
    `<div class="kpi"><div class="label">${l}</div><div class="value">${v}</div>${dl}</div>`).join("");
}

function renderTips(d) {
  $("tipsCard").hidden = !d.tips.length;
  $("tips").innerHTML = d.tips.map((t) => `<li>${esc(t)}</li>`).join("");
}

function chart(id, type, labels, datasets, opts = {}) {
  if (state.charts[id]) state.charts[id].destroy();
  const grid = cssVar("--line"), text = cssVar("--muted");
  state.charts[id] = new Chart($(id), {
    type,
    data: { labels, datasets },
    options: {
      responsive: true, maintainAspectRatio: false, spanGaps: true,
      interaction: { mode: "index", intersect: false },
      plugins: { legend: { display: datasets.length > 1, labels: { color: text, boxWidth: 12 } } },
      scales: {
        x: { stacked: !!opts.stacked, grid: { display: false }, ticks: { color: text, maxTicksLimit: 8 } },
        y: { stacked: !!opts.stacked, grid: { color: grid }, ticks: { color: text }, beginAtZero: opts.zero !== false },
      },
      elements: { point: { radius: 0, hoverRadius: 4 }, line: { tension: 0.3, borderWidth: 2 } },
    },
  });
}

function renderCharts(d) {
  if (typeof Chart === "undefined") return;
  Chart.defaults.font.family = getComputedStyle(document.body).fontFamily;
  const s = d.series;
  const labels = s.dates.map((x) => fmtDate(x));
  const acc = cssVar("--accent"), acc2 = cssVar("--accent2"), acc3 = cssVar("--accent3");
  chart("chFollowers", "line", labels, [{ label: "Підписники", data: s.followers, borderColor: acc, backgroundColor: acc }], { zero: false });
  const bad = cssVar("--bad");
  chart("chNew", "bar", labels, [
    { label: "Підписалися", data: s.follows, backgroundColor: acc, borderRadius: 3, stack: "f" },
    { label: "Відписалися", data: s.unfollows.map((v) => (v == null ? null : -v)), backgroundColor: bad, borderRadius: 3, stack: "f" },
  ], { stacked: true });
  chart("chReach", "line", labels, [
    { label: "Охоплення", data: s.reach, borderColor: acc, backgroundColor: acc },
    { label: "Перегляди", data: s.views, borderColor: "rgba(255,255,255,.55)", backgroundColor: "rgba(255,255,255,.55)" },
  ]);
  chart("chInter", "bar", labels, [{ label: "Взаємодії", data: s.total_interactions, backgroundColor: "rgba(255,255,255,.75)", borderRadius: 3 }]);
}

function renderFormats(d) {
  if (!d.formats.length) { $("formats").innerHTML = '<tr><td class="muted">Немає публікацій за період</td></tr>'; return; }
  $("formats").innerHTML =
    "<tr><th>Формат</th><th>К-сть</th><th>Сер. охоплення</th><th>Сер. ER</th><th>Збереження</th><th>Репости</th></tr>" +
    d.formats.map((f) => `<tr><td><span class="chip">${esc(f.format)}</span></td><td>${f.count}</td>
      <td>${compact(f.avg_reach)}</td><td>${f.avg_er == null ? "—" : num(f.avg_er, 1) + "%"}</td>
      <td>${f.save_rate == null ? "—" : num(f.save_rate, 1) + "%"}</td>
      <td>${f.share_rate == null ? "—" : num(f.share_rate, 1) + "%"}</td></tr>`).join("");
}

function renderHeatmap(d) {
  const h = d.heatmap;
  const max = Math.max(0, ...h.grid.flat().filter((v) => v != null));
  let html = '<div></div>' + h.slots.map((s) => `<div class="h">${s}</div>`).join("");
  h.weekdays.forEach((w, i) => {
    html += `<div class="d">${w}</div>`;
    h.slots.forEach((_, j) => {
      const v = h.grid[i][j];
      if (v == null) { html += '<div class="c"></div>'; return; }
      const a = max ? 0.12 + 0.88 * (v / max) : 0.2;
      const color = a > 0.45 ? "#000" : "inherit";
      html += `<div class="c" style="background: rgba(var(--heat), ${a.toFixed(2)}); color:${color}"
        title="${w}, ${h.slots[j]}: середнє охоплення ${num(v)}, постів: ${h.counts[i][j]}">${compact(v)}</div>`;
    });
  });
  $("heatmap").innerHTML = html;
  $("heatNote").textContent = h.posts ? `· за ${h.posts} постами` : "";
}

function renderPostFilter(d) {
  const formats = ["Усі", ...new Set(d.posts.map((p) => p.format))];
  if (!formats.includes(state.postFormat)) state.postFormat = "Усі";
  $("postFilter").innerHTML = formats.map((f) =>
    `<button data-f="${esc(f)}" class="${f === state.postFormat ? "active" : ""}">${esc(f)}</button>`).join("");
}

const POST_COLS = [
  ["date", "Дата"], ["reach", "Охоплення"], ["views", "Перегляди"], ["likes", "Лайки"],
  ["comments", "Комент."], ["saved", "Збер."], ["shares", "Репости"], ["avg_watch", "Досм., с"], ["er", "ER"],
];

function postRow(p, story) {
  const thumb = p.thumbnail ? `<img class="thumb" loading="lazy" src="${esc(p.thumbnail)}" onerror="this.replaceWith(Object.assign(document.createElement('span'),{className:'thumb'}))">` : '<span class="thumb"></span>';
  if (story) {
    return `<tr><td>${thumb}</td><td>${fmtDate(p.timestamp, true)}</td><td>${num(p.reach)}</td><td>${num(p.views)}</td>
      <td>${num(p.replies)}</td><td>${num(p.shares)}</td><td>${num(p.interactions)}</td></tr>`;
  }
  return `<tr><td>${thumb}</td><td class="caption"><a class="clamp" href="${esc(p.permalink)}" target="_blank" rel="noopener">${esc(p.caption) || '<span class="muted">без підпису</span>'}</a>
      <div class="muted small"><span class="chip">${esc(p.format)}</span> ${fmtDate(p.timestamp, true)}</div></td>
    <td>${num(p.reach)}</td><td>${num(p.views)}</td><td>${num(p.likes)}</td><td>${num(p.comments)}</td>
    <td>${num(p.saved)}</td><td>${num(p.shares)}</td><td>${p.avg_watch ? num(p.avg_watch, 1) : "—"}</td><td>${p.er == null ? "—" : num(p.er, 1) + "%"}</td></tr>`;
}

function renderPosts() {
  const d = state.data;
  let rows = d.posts.filter((p) => state.postFormat === "Усі" || p.format === state.postFormat);
  const k = state.sortKey;
  rows = rows.slice().sort((a, b) => k === "date" ? b.timestamp.localeCompare(a.timestamp) : (b[k] ?? -1) - (a[k] ?? -1));
  const head = "<tr><th></th><th data-k=\"date\" class=\"" + (k === "date" ? "sorted" : "") + "\" style=\"text-align:left\">Публікація</th>" +
    POST_COLS.slice(1).map(([key, label]) => `<th data-k="${key}" class="${k === key ? "sorted" : ""}">${label}</th>`).join("") + "</tr>";
  $("posts").innerHTML = head + (rows.length ? rows.map((p) => postRow(p)).join("") :
    '<tr><td colspan="10" class="muted">Немає публікацій за період</td></tr>');
}

function renderStories(d) {
  $("storiesCard").hidden = !d.stories.length;
  if (!d.stories.length) return;
  $("stories").innerHTML = "<tr><th></th><th>Дата</th><th>Охоплення</th><th>Перегляди</th><th>Відповіді</th><th>Репости</th><th>Взаємод.</th></tr>" +
    d.stories.map((p) => postRow(p, true)).join("");
}

const COUNTRY = new Intl.DisplayNames(["uk"], { type: "region" });
function bars(el, items, label = (x) => x, limit = 7) {
  const total = items.reduce((s, x) => s + x.value, 0);
  if (!items.length) { el.innerHTML = '<p class="muted small">Немає даних</p>'; return; }
  el.innerHTML = items.slice(0, limit).map((x) => {
    const pct = total ? (x.value / total) * 100 : 0;
    return `<div class="bar"><div class="bar-top"><span>${esc(label(x.key))}</span><span class="muted">${num(pct, 1)}%</span></div>
      <div class="track"><div class="fill" style="width:${pct}%"></div></div></div>`;
  }).join("");
}

function renderDemographics(d) {
  const dm = d.demographics;
  const country = (k) => { try { return COUNTRY.of(k) || k; } catch (e) { return k; } };
  bars($("demCountry"), dm.country || [], country);
  bars($("demCity"), dm.city || []);
  const age = (dm.age || []).slice().sort((a, b) => a.key.localeCompare(b.key, "ru", { numeric: true }));
  bars($("demAge"), age, (x) => x, 10);
  const g = dm.gender || [];
  const total = g.reduce((s, x) => s + x.value, 0);
  const names = { F: "Жінки", M: "Чоловіки", U: "Не вказано" };
  const colors = { F: "var(--accent)", M: "var(--accent2)", U: "var(--muted)" };
  $("demGender").innerHTML = total ? `<div class="gender">${g.map((x) => `<div style="width:${x.value / total * 100}%;background:${colors[x.key] || "var(--muted)"}"></div>`).join("")}</div>
    <div class="gender-legend">${g.map((x) => `<span>${names[x.key] || x.key}: ${num(x.value / total * 100, 0)}%</span>`).join("")}</div>` : "";
}

function renderFollows(d) {
  const days = d.unfollow_days || [];
  $("followsCard").hidden = !days.length;
  $("unfollowDays").innerHTML = days.map((u) => `<div class="item"><span class="k">${fmtDate(u.date)}</span>
    <span class="bad">−${u.unfollows}</span><span class="muted small">${u.posts.length ? u.posts.map(esc).join(" · ") : "публікацій не було"}</span></div>`).join("");
}

function renderRetention(d) {
  const r = d.retention || {};
  $("retentionCard").hidden = !r.count;
  if (!r.count) return;
  const items = [
    [num(r.avg_watch, 1) + " с", "в середньому дивляться Reels"],
    [num(r.median_watch, 1) + " с", "медіана"],
    [r.views_per_reach ? num(r.views_per_reach, 2) : "—", "переглядів на глядача"],
    [r.total_watch_hours ? num(r.total_watch_hours, 0) + " год" : "—", "загальний час перегляду"],
    [num(r.count), "Reels з даними"],
  ];
  $("retKpis").innerHTML = items.map(([v, l]) => `<div><div class="v">${v}</div><div class="l">${l}</div></div>`).join("");
  if (typeof Chart !== "undefined") {
    const b = r.buckets.filter((x) => x.count);
    chart("chRetention", "bar", b.map((x) => `${x.label} (${x.count})`),
      [{ label: "Середнє охоплення", data: b.map((x) => x.avg_reach), backgroundColor: cssVar("--accent"), borderRadius: 4 }]);
  }
  $("retTable").innerHTML = "<tr><th style='text-align:left'>Reels</th><th>Досм., с</th><th>Охоплення</th><th>ER</th></tr>" +
    r.reels.slice(0, 8).map((p) => `<tr><td class="caption"><a class="clamp" href="${esc(p.permalink)}" target="_blank" rel="noopener">${esc(p.caption) || "без підпису"}</a></td>
      <td>${num(p.avg_watch, 1)}</td><td>${num(p.reach)}</td><td>${p.er == null ? "—" : num(p.er, 1) + "%"}</td></tr>`).join("");
}

// Події
$("period").addEventListener("click", (e) => {
  const b = e.target.closest("button"); if (!b) return;
  state.days = +b.dataset.days;
  [...$("period").children].forEach((x) => x.classList.toggle("active", x === b));
  load().catch(showError);
});
$("postFilter").addEventListener("click", (e) => {
  const b = e.target.closest("button"); if (!b) return;
  state.postFormat = b.dataset.f; renderPostFilter(state.data); renderPosts();
});
$("posts").addEventListener("click", (e) => {
  const th = e.target.closest("th[data-k]"); if (!th) return;
  state.sortKey = th.dataset.k; renderPosts();
});
$("refresh").addEventListener("click", async () => {
  const btn = $("refresh");
  btn.disabled = true;
  const res = await fetch("/api/collect", { method: "POST" }).then((r) => r.json()).catch(() => ({ message: "Сервер недоступний" }));
  if (!res.ok) { alert(res.message); btn.disabled = false; return; }
  await load().catch(showError);
  pollCollect();
});

function pollCollect() {
  const timer = setInterval(async () => {
    const st = await fetch("/api/status").then((r) => r.json()).catch(() => null);
    if (st && !st.running) {
      clearInterval(timer);
      $("refresh").disabled = false;
      load().catch(showError);
    }
  }, 3000);
}

function showError(e) {
  const b = $("banner");
  b.hidden = false;
  b.innerHTML = "<b>Не вдалося завантажити дані:</b> " + esc(e.message || e) + ". Чи запущено server.py?";
}

renderGreeting();
load().then(() => { if (state.data.collect && state.data.collect.running) { $("refresh").disabled = true; pollCollect(); } }).catch(showError);
