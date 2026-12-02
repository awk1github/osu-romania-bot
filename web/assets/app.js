// osu!Romania website: plain JavaScript, no build step.
// Every value from the API is put into the page with textContent, never
// as HTML, so a strange player name cannot inject anything.
// Theme: follows the system until the visitor picks one with the button.
(function theme() {
  let saved = null;
  try { saved = localStorage.getItem("osuro-theme"); } catch {}
  if (saved === "dark" || saved === "light") document.documentElement.dataset.theme = saved;
  window.addEventListener("DOMContentLoaded", () => {
    const wrap = document.querySelector("header.site .wrap");
    if (!wrap) return;
    const dark = () => (document.documentElement.dataset.theme
      ? document.documentElement.dataset.theme === "dark"
      : matchMedia("(prefers-color-scheme: dark)").matches);
    const b = document.createElement("button");
    b.className = "theme"; b.type = "button"; b.setAttribute("aria-label", "Switch between dark and light");
    const paint = () => { b.textContent = dark() ? "☀" : "☾"; };
    b.onclick = () => {
      const next = dark() ? "light" : "dark";
      document.documentElement.dataset.theme = next;
      try { localStorage.setItem("osuro-theme", next); } catch {}
      paint();
    };
    paint(); wrap.append(b);
  });
})();

const API = window.OSURO_API || "/api/v1";
const page = document.body.dataset.page;

function h(tag, attrs, ...children) {
  const el = document.createElement(tag);
  for (const [k, v] of Object.entries(attrs || {})) {
    if (v === null || v === undefined || v === false) continue;
    if (k === "class") el.className = v;
    else if (k === "text") el.textContent = v;
    else el.setAttribute(k, v === true ? "" : v);
  }
  for (const c of children.flat()) {
    if (c === null || c === undefined || c === false) continue;
    el.append(c.nodeType ? c : document.createTextNode(String(c)));
  }
  return el;
}

const $ = (s, r = document) => r.querySelector(s);
const fmt = (n) => {
  const x = Math.round(Number(n) * 100) / 100;
  return Number.isInteger(x) ? String(x) : x.toFixed(2).replace(/0+$/, "").replace(/\.$/, "");
};
const safeUrl = (u) => (typeof u === "string" && u.startsWith("https://osu.ppy.sh/") ? u : null);
const avatar = (id) => `https://a.ppy.sh/${encodeURIComponent(id)}`;
const day = (iso) => (iso ? String(iso).slice(0, 10) : "");

async function load(path) {
  const res = await fetch(`${API}${path}`);
  if (!res.ok) throw Object.assign(new Error(`HTTP ${res.status}`), { status: res.status });
  return res.json();
}

function fail(target, message) {
  target.replaceChildren(h("div", { class: "card empty", text: message }));
}

function footerStamp(iso) {
  const el = $("#stamp");
  if (el && iso) el.textContent = `Data updated ${String(iso).replace("T", " ").slice(0, 16)} UTC`;
}

// ------------------------------------------------------------ circuit table
async function circuitPage() {
  const root = $("#app");
  let data;
  try { data = await load("/circuit"); } catch { return fail(root, "Could not load the circuit right now. Try again in a minute."); }

  $("#season").textContent = `${data.season.name} · ${data.season.start} to ${data.season.end}`;
  footerStamp(data.generated_at);

  const groups = data.categories.map((c) => ({ key: c.key, label: c.label, players: c.players }));
  if (data.uncategorised.length) groups.push({ key: "none", label: "No rank known", players: data.uncategorised });
  let current = new URLSearchParams(location.search).get("c") || (groups.find((g) => g.players.length) || groups[0]).key;
  if (!groups.some((g) => g.key === current)) current = groups[0].key;
  let query = "";

  const tabs = h("div", { class: "tabs", role: "tablist" });
  const search = h("input", { type: "search", placeholder: "Find a player…", "aria-label": "Find a player" });
  const body = h("div");
  root.replaceChildren(tabs, h("div", { class: "tools" }, search), body);

  function draw() {
    tabs.replaceChildren(...groups.map((g) => {
      const b = h("button", { role: "tab", "aria-selected": g.key === current }, g.label, h("span", { class: "count", text: g.players.length }));
      b.onclick = () => { current = g.key; history.replaceState(null, "", `?c=${g.key}`); draw(); };
      return b;
    }));
    const group = groups.find((g) => g.key === current);
    const rows = group.players.filter((p) => p.name.toLowerCase().includes(query));
    if (!rows.length) return fail(body, group.players.length ? "Nobody matches that name." : "Nobody has points in this category yet.");
    const table = h("table", {},
      h("thead", {}, h("tr", {}, h("th", { text: "#" }), h("th", { text: "Player" }), h("th", { class: "num hide-sm", text: "Tournaments" }), h("th", { class: "num", text: "Points" }))),
      h("tbody", {}, rows.map((p) => h("tr", { class: p.place <= 4 ? "finals" : "" },
        h("td", { class: "place", text: p.place }),
        h("td", {}, h("a", { class: "player", href: `player.html?id=${encodeURIComponent(p.osu_id)}` },
          h("img", { src: avatar(p.osu_id), alt: "", loading: "lazy", width: 32, height: 32 }),
          h("b", { text: p.name }),
          p.place <= 4 ? h("span", { class: "badge", text: "Finals spot" }) : null)),
        h("td", { class: "num hide-sm", text: p.tournaments }),
        h("td", { class: "num pts", text: fmt(p.points) })))));
    body.replaceChildren(h("div", { class: "card scroll" }, table),
      h("p", { class: "note", text: "The top 4 of every category at the end of the season meet in a single-elimination final. Open a player to see every point and its match link." }));
  }
  search.oninput = () => { query = search.value.trim().toLowerCase(); draw(); };
  draw();
}

// -------------------------------------------------------------- player page
async function playerPage() {
  const root = $("#app");
  const id = new URLSearchParams(location.search).get("id");
  if (!id) return fail(root, "No player selected.");
  let d;
  try { d = await load(`/circuit/player/${encodeURIComponent(id)}`); }
  catch (e) { return fail(root, e.status === 404 ? "This player has no circuit points yet." : "Could not load this player right now."); }

  document.title = `${d.name} · osu!Romania`;
  footerStamp(d.generated_at);
  const rules = Object.entries(d.by_rule).sort((a, b) => b[1] - a[1]);
  const top = Math.max(...rules.map(([, v]) => Math.abs(v)), 1);

  const groups = new Map();
  for (const e of d.events) {
    const key = e.tournament || "Manual points";
    if (!groups.has(key)) groups.set(key, []);
    groups.get(key).push(e);
  }

  const ledger = [...groups.entries()].map(([name, events]) => h("div", {},
    h("div", { class: "group" }, h("span", { text: name }), h("span", { text: fmt(events.reduce((s, e) => s + e.points, 0)) })),
    events.map((e) => {
      const url = safeUrl(e.match_url);
      return h("div", { class: "ev" },
        h("div", { class: "what" }, h("div", { class: "rule", text: e.label }), h("div", { class: "detail", text: e.detail }),
          e.provisional ? h("div", { class: "prov", text: "Provisional: the qualifier size is not known yet" }) : null),
        h("div", { class: "side" }, h("div", { class: "p", text: (e.points > 0 ? "+" : "") + fmt(e.points) }),
          url ? h("a", { class: "match", href: url, target: "_blank", rel: "noopener", text: "match ↗" }) : null));
    })));

  root.replaceChildren(
    h("div", { class: "hero" },
      h("img", { class: "avatar", src: avatar(d.osu_id), alt: "", width: 72, height: 72 }),
      h("div", {}, h("h1", { text: d.name }),
        h("p", { class: "sub", text: `${d.category_label} · ${d.season.name}${d.locked ? "" : " · category not locked yet"}` }))),
    h("div", { class: "stats" },
      h("div", { class: "card stat" }, h("div", { class: "v", text: fmt(d.points) }), h("div", { class: "l", text: "Points" })),
      h("div", { class: "card stat" }, h("div", { class: "v", text: d.place ? `#${d.place}` : "–" }), h("div", { class: "l", text: d.place ? `of ${d.of} in this category` : "No place yet" })),
      h("div", { class: "card stat" }, h("div", { class: "v", text: d.tournaments }), h("div", { class: "l", text: "Tournaments played" }))),
    h("h2", { text: "Where the points come from" }),
    h("div", { class: "card bars" }, rules.map(([rule, v]) => h("div", { class: "bar" },
      h("span", { text: d.labels[rule] || rule }),
      h("div", { class: "track" }, h("div", { class: "fill", style: `width:${Math.max(2, Math.round((Math.abs(v) / top) * 100))}%` })),
      h("span", { class: "n", text: fmt(v) })))),
    h("h2", { text: "Every point" }),
    h("div", { class: "card" }, ledger),
    h("p", { class: "note" }, "Wrong or missing points? Tell the tournament staff in the Discord server."));
}

// --------------------------------------------------------------- rules page
async function rulesPage() {
  const root = $("#app");
  let r;
  try { r = await load("/circuit/rules"); } catch { return fail(root, "Could not load the rules right now."); }
  const p = r.points;
  const q = p.qualified;
  const rows = [
    ["Played", `+${fmt(p.played)}`, "A match of the main stages. Qualifier lobbies alone do not count."],
    ["Qualified", `+${q.over_half} / +${q.quarter_to_half} / +${q.under_quarter}`, "Making the bracket, by how hard the cut was: more than half of the qualifier players advanced / a quarter to a half / under a quarter. Nothing when everyone advanced."],
    ["Qualifier seed", p.seed.map(([n, v]) => `top ${n} +${v}`).join(", "), `Only when the qualifiers had at least ${p.seed_min_players} players.`],
    ["First tournament ever", `+${p.first_tournament}`, "Your first tournament in the stored history, if it falls in the season."],
    ["New format", `+${p.new_format}`, "Each of 1v1, 2v2, 3v3 and 4v4+ once per season."],
    ["Active month", `+${p.activity_month}`, "Every calendar month of the season with a match played."],
    ["Round reached", `winner +${p.round.winner}, final +${p.round.final}, semifinal +${p.round.semifinal}, quarterfinal +${p.round.quarterfinal}`, "Only the furthest round counts."],
    ["Match MVP", `+${p.mvp_match}`, "Best match cost of a match."],
    ["Stage MVP", `+${p.mvp_stage}`, "Highest zsum of a stage."],
    ["Tournament MVP", `+${p.mvp_tournament}`, "Highest zsum of the whole tournament."],
    ["Clean sweep", `+${p.clean_sweep}`, "A match won without losing a map."],
    ["Top score of a stage", `+${p.top_score}`, "The single highest score of a stage."],
    ["Milestones", Object.entries(p.milestones).map(([n, v]) => `${n} tournaments +${v}`).join(", "), "One-time bonuses, they add up."],
    ["Staff", `${fmt(p.role)} per role`, `Referee, mappooler, caster, streamer, playtester. Another role in the same tournament is worth ${Math.round(p.role_decay * 100)}% of the one before.`],
    ["Mapper", `+${p.mapper}`, "A map you made is in the pool."],
    ["Host", `+${p.host}`, "Hosting the tournament."],
  ];
  $("#season").textContent = `${r.season.name} · ${r.season.start} to ${r.season.end}`;
  root.replaceChildren(
    h("div", { class: "card scroll rules" }, h("table", {},
      h("thead", {}, h("tr", {}, h("th", { text: "Rule" }), h("th", { text: "Points" }), h("th", { class: "hide-sm", text: "What it means" }))),
      h("tbody", {}, rows.map(([a, b, c]) => h("tr", {}, h("td", { text: a }), h("td", { text: b }), h("td", { class: "hide-sm muted", text: c })))))),
    h("h2", { text: "Rank categories" }),
    h("p", { class: "muted", text: "Your category is set by your osu! world rank when the season starts and stays the same all season." }),
    h("div", {}, r.categories.map((c) => h("span", { class: "pill", text: c.label }))),
    h("h2", { text: "How it works" }),
    h("p", { class: "muted", text: "Every tournament counts, whatever its size. Showing up always pays; doing well pays extra. Points are calculated automatically from the match history, with a few things (staff roles, hosts, qualifier sizes) entered by tournament staff. The tournament staff can mark a tournament as not counting." }));
}

// ---------------------------------------------------------- tournaments page
async function tournamentsPage() {
  const root = $("#app");
  let data;
  try { data = await load("/tournaments"); } catch { return fail(root, "Could not load the tournaments right now."); }
  footerStamp(data.generated_at);
  const search = h("input", { type: "search", placeholder: "Find a tournament…", "aria-label": "Find a tournament" });
  const body = h("div");
  root.replaceChildren(h("div", { class: "tools" }, search), body);
  function draw() {
    const q = search.value.trim().toLowerCase();
    const rows = data.tournaments.filter((t) => t.name.toLowerCase().includes(q) || (t.winner || "").toLowerCase().includes(q));
    if (!rows.length) return fail(body, "No tournaments found.");
    body.replaceChildren(h("div", { class: "card scroll" }, h("table", {},
      h("thead", {}, h("tr", {}, h("th", { text: "Tournament" }), h("th", { class: "hide-sm", text: "Date" }), h("th", { class: "hide-sm", text: "Format" }), h("th", { text: "Winner" }))),
      h("tbody", {}, rows.map((t) => h("tr", {},
        h("td", {}, t.forum_url && t.forum_url.startsWith("https://") ? h("a", { href: t.forum_url, target: "_blank", rel: "noopener", text: t.name }) : t.name,
          t.status !== "finished" ? h("span", { class: "badge", text: t.status }) : null),
        h("td", { class: "hide-sm muted", text: day(t.date) }),
        h("td", { class: "hide-sm muted", text: t.format }),
        h("td", { text: t.winner || "–" })))))),
      h("p", { class: "note", text: `${rows.length} tournament(s)` }));
  }
  search.oninput = draw;
  draw();
}

({ circuit: circuitPage, player: playerPage, rules: rulesPage, tournaments: tournamentsPage }[page] || (() => {}))();
