// osu!Romania website: plain JavaScript, no build step.
// Every value from the API is put into the page with textContent, never
// as HTML, so a strange player name cannot inject anything.
// Language: Romanian for visitors whose browser is Romanian, English otherwise,
// until they pick one with the button.
const LANG = (() => {
  let saved = null;
  try { saved = localStorage.getItem("osuro-lang"); } catch {}
  if (saved === "ro" || saved === "en") return saved;
  return (navigator.language || "").toLowerCase().startsWith("ro") ? "ro" : "en";
})();
document.documentElement.lang = LANG;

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
    b.className = "theme"; b.type = "button"; b.setAttribute("aria-label", LANG === "ro" ? "Comută între modul întunecat și luminos" : "Switch between dark and light");
    const paint = () => { b.textContent = dark() ? "☀" : "☾"; };
    b.onclick = () => {
      const next = dark() ? "light" : "dark";
      document.documentElement.dataset.theme = next;
      try { localStorage.setItem("osuro-theme", next); } catch {}
      paint();
    };
    paint(); wrap.append(b);
    const lang = document.createElement("button");
    lang.className = "theme lang"; lang.type = "button";
    lang.textContent = LANG === "ro" ? "EN" : "RO";
    lang.setAttribute("aria-label", LANG === "ro" ? "Switch to English" : "Treci pe română");
    lang.title = lang.getAttribute("aria-label");
    lang.onclick = () => {
      try { localStorage.setItem("osuro-lang", LANG === "ro" ? "en" : "ro"); } catch {}
      location.reload();
    };
    wrap.insertBefore(lang, b);
    b.style.marginLeft = "0";
  });
})();

const API = window.OSURO_API || "/api/v1";
const page = document.body.dataset.page;

// ------------------------------------------------------------------ texts
const RO_MONTHS = ["ian", "feb", "mar", "apr", "mai", "iun", "iul", "aug", "sep", "oct", "nov", "dec"];
const EN_MONTHS = ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"];
function roDays(n) {
  if (n === 1) return "o zi";
  const m = n % 100;
  return m === 0 || m >= 20 ? `${n} de zile` : `${n} zile`;
}
const enDays = (n) => (n === 1 ? "1 day" : `${n} days`);

const TEXT = {
  en: {
    nav_circuit: "Standings", nav_rules: "Rules", nav_tournaments: "Tournaments",
    loading: "Loading…",
    sub_circuit: "Circuit standings of the Romanian osu! scene.",
    sub_rules: "How points are earned in the circuit.",
    sub_tournaments: "Every tournament of the Romanian scene the bot has stored.",
    footer: "osu!Romania · a community project",
    updated: (t) => `Data updated ${t} UTC`,
    err_circuit: "Could not load the standings right now. Try again in a minute.",
    err_rules: "Could not load the rules right now.",
    err_tournaments: "Could not load the tournaments right now.",
    err_player: "Could not load this player right now.",
    no_player: "No player selected.",
    player_404: "This player has no circuit points yet.",
    no_rank: "No rank known",
    search_player: "Find a player…",
    no_name: "Nobody matches that name.",
    empty_category: "Nobody has points in this category yet.",
    th_player: "Player", th_tournaments: "Tournaments", th_points: "Points",
    final_spot: "Place in the final",
    cutoff: "The final is played by the top 4",
    final_note: "At the end of the season the top 4 of every category play the final in a single-elimination bracket. Open a player to see every point and its match link.",
    season: (n) => n,
    starts_in: (n) => `Starts in ${enDays(n)}`,
    ended: "Season over",
    day_of: (n, total) => `Day ${n} of ${total} · ${enDays(total - n)} left`,
    month: (i) => EN_MONTHS[i],
    manual: "Points added by hand",
    provisional: "Provisional: the number of qualifier players is not known yet",
    match: "match",
    unlocked: " · category not locked yet",
    points_label: "points",
    of_in: (n) => `of ${n} in this category`,
    no_place: "no place yet",
    tournaments_played: "tournaments played",
    where_from: "Where the points come from",
    every_point: "Every point",
    wrong_points: "Wrong or missing points? Tell the tournament staff on the Discord server.",
    th_rule: "Rule", th_pts: "Points", th_means: "What it means",
    rank_categories: "Rank categories",
    rank_text: "Your category is set by your osu! world rank when the season starts and stays the same all season.",
    in_short: "In short",
    in_short_text: "Every tournament counts, whatever its size. Showing up always pays and doing well pays extra. Points are calculated automatically from the match history; a few things (staff roles, hosts, the number of qualifier players) are entered by tournament staff, who can also mark a tournament as not counting.",
    search_tournament: "Find a tournament or a winner…",
    th_tournament: "Tournament", th_date: "Date", th_format: "Format", th_winner: "Winner",
    ongoing: "ongoing", registration: "registration",
    none_found: "No tournaments found.",
    count: (n) => `${n} tournament(s)`,
    rules: {
      played: ["Played", "A match of the main stages. Qualifier lobbies alone do not count."],
      qualified: ["Qualified", "Making the bracket, by how hard the cut was: more than half of the qualifier players advanced / a quarter to a half / under a quarter. Nothing when everyone advanced."],
      seed: ["Qualifier seed", (p) => `Only when the qualifiers had at least ${p.seed_min_players} players.`],
      first: ["First tournament ever", "Your first tournament in the stored history, if it falls in the season."],
      format: ["New format", "Each of 1v1, 2v2, 3v3 and 4v4+ once per season."],
      month: ["Active month", "Every calendar month of the season with a match played."],
      round: ["Round reached", "Only the furthest round counts."],
      mvp_match: ["Match MVP", "Best match cost of a match."],
      mvp_stage: ["Stage MVP", "Highest zsum of a stage."],
      mvp_tournament: ["Tournament MVP", "Highest zsum of the whole tournament."],
      sweep: ["Clean sweep", "A match won without losing a map."],
      top: ["Top score of a stage", "The single highest score of a stage."],
      milestones: ["Milestones", "One-time bonuses, they add up."],
      staff: ["Staff", (p) => `Referee, mappooler, caster, streamer, playtester. Another role in the same tournament is worth ${Math.round(p.role_decay * 100)}% of the one before.`],
      mapper: ["Mapper", "A map you made is in the pool."],
      host: ["Host", "Hosting the tournament."],
    },
    round_words: { winner: "winner", final: "final", semifinal: "semifinal", quarterfinal: "quarterfinal" },
    per_role: "per role",
    top_n: (n, v) => `top ${n} +${v}`,
    n_tournaments: (n, v) => `${n} tournaments +${v}`,
    labels: {},
  },
  ro: {
    nav_circuit: "Clasament", nav_rules: "Regulament", nav_tournaments: "Turnee",
    loading: "Se încarcă…",
    sub_circuit: "Clasamentul circuitului scenei osu! din România.",
    sub_rules: "Cum se câștigă puncte în circuit.",
    sub_tournaments: "Toate turneele scenei românești stocate de bot.",
    footer: "osu!Romania · un proiect al comunității",
    updated: (t) => `Date actualizate ${t} UTC`,
    err_circuit: "Nu am putut încărca clasamentul acum. Încearcă din nou într-un minut.",
    err_rules: "Nu am putut încărca regulamentul acum.",
    err_tournaments: "Nu am putut încărca turneele acum.",
    err_player: "Nu am putut încărca jucătorul acum.",
    no_player: "Niciun jucător ales.",
    player_404: "Acest jucător nu are încă puncte în circuit.",
    no_rank: "Fără rang cunoscut",
    search_player: "Caută un jucător…",
    no_name: "Niciun jucător cu acest nume.",
    empty_category: "Nimeni nu are încă puncte în această categorie.",
    th_player: "Jucător", th_tournaments: "Turnee", th_points: "Puncte",
    final_spot: "Loc în finală",
    cutoff: "Finala se joacă între primii 4",
    final_note: "La finalul sezonului, primii 4 din fiecare categorie joacă finala într-un bracket cu eliminare directă. Deschide un jucător ca să vezi fiecare punct, cu linkul meciului.",
    season: (n) => n.replace("Season", "Sezonul"),
    starts_in: (n) => `Începe în ${roDays(n)}`,
    ended: "Sezon încheiat",
    day_of: (n, total) => `Ziua ${n} din ${total} · ${roDays(total - n)} rămase`,
    month: (i) => RO_MONTHS[i],
    manual: "Puncte acordate manual",
    provisional: "Provizoriu: nu se știe încă câți jucători au intrat în calificări",
    match: "meci",
    unlocked: " · categorie încă nefixată",
    points_label: "puncte",
    of_in: (n) => `din ${n} în categorie`,
    no_place: "fără loc încă",
    tournaments_played: "turnee jucate",
    where_from: "De unde vin punctele",
    every_point: "Fiecare punct",
    wrong_points: "Puncte greșite sau lipsă? Spune-le staff-ului de turnee pe serverul de Discord.",
    th_rule: "Regulă", th_pts: "Puncte", th_means: "Ce înseamnă",
    rank_categories: "Categorii de rang",
    rank_text: "Categoria ta se stabilește după rangul mondial osu! de la începutul sezonului și rămâne aceeași tot sezonul.",
    in_short: "Pe scurt",
    in_short_text: "Orice turneu contează, indiferent de mărime. Participarea aduce mereu puncte, iar rezultatele bune aduc și mai multe. Punctele se calculează automat din istoricul meciurilor; câteva lucruri (rolurile de staff, gazdele, numărul de jucători din calificări) sunt introduse de staff, care poate marca și un turneu ca necontând.",
    search_tournament: "Caută un turneu sau un câștigător…",
    th_tournament: "Turneu", th_date: "Data", th_format: "Format", th_winner: "Câștigător",
    ongoing: "în desfășurare", registration: "înscrieri",
    none_found: "Niciun turneu găsit.",
    count: (n) => `${n} turnee`,
    rules: {
      played: ["Participare", "Un meci din etapele principale. Doar lobby-urile de calificare nu contează."],
      qualified: ["Calificare", "Intrarea în bracket, în funcție de cât de grea a fost selecția: au avansat peste jumătate dintre jucătorii din calificări / între un sfert și jumătate / sub un sfert. Nimic dacă au avansat toți."],
      seed: ["Seed la calificări", (p) => `Doar dacă la calificări au jucat cel puțin ${p.seed_min_players} jucători.`],
      first: ["Primul turneu", "Primul tău turneu din istoricul stocat, dacă pică în sezon."],
      format: ["Format nou", "Fiecare dintre 1v1, 2v2, 3v3 și 4v4+, o dată pe sezon."],
      month: ["Lună activă", "Fiecare lună calendaristică din sezon în care ai jucat un meci."],
      round: ["Runda atinsă", "Contează doar cea mai îndepărtată rundă."],
      mvp_match: ["MVP meci", "Cel mai bun match cost dintr-un meci."],
      mvp_stage: ["MVP etapă", "Cel mai mare zsum dintr-o etapă."],
      mvp_tournament: ["MVP turneu", "Cel mai mare zsum din tot turneul."],
      sweep: ["Clean sweep", "Un meci câștigat fără nicio hartă pierdută."],
      top: ["Cel mai bun scor al etapei", "Cel mai mare scor dintr-o etapă."],
      milestones: ["Praguri", "Bonusuri acordate o singură dată; se adună."],
      staff: ["Staff", (p) => `Referee, mappooler, caster, streamer, playtester. Un al doilea rol în același turneu valorează ${Math.round(p.role_decay * 100)}% din precedentul.`],
      mapper: ["Mapper", "O hartă făcută de tine e în pool."],
      host: ["Organizator", "Organizarea turneului."],
    },
    round_words: { winner: "câștigător", final: "finală", semifinal: "semifinală", quarterfinal: "sferturi" },
    per_role: "pe rol",
    top_n: (n, v) => `primii ${n} +${v}`,
    n_tournaments: (n, v) => `${n} turnee +${v}`,
    labels: {
      played: "Participare", qualified: "Calificare", seed: "Seed la calificări", first_tournament: "Primul turneu",
      new_format: "Format nou", activity_month: "Lună activă", round: "Runda atinsă", mvp_match: "MVP meci",
      mvp_stage: "MVP etapă", mvp_tournament: "MVP turneu", clean_sweep: "Clean sweep",
      top_score: "Cel mai bun scor al etapei", milestone: "Prag atins", staff: "Staff", host: "Organizator",
      mapper: "Mapper", adjustment: "Ajustare",
    },
  },
};
const T = TEXT[LANG];
const ruleLabel = (rule, fallback) => T.labels[rule] || fallback || rule;
const MONTHS = LANG === "ro" ? RO_MONTHS : EN_MONTHS;


// Texts of single events come from the bot in English; Romanian visitors get them translated here.
const RO_MONTH_FULL = ["ianuarie", "februarie", "martie", "aprilie", "mai", "iunie", "iulie", "august", "septembrie", "octombrie", "noiembrie", "decembrie"];
const RO_STAGES = {
  "Qualifiers": "Calificări", "Round of 128": "Runda de 128", "Round of 64": "Runda de 64", "Round of 32": "Runda de 32",
  "Round of 16": "Optimi", "Quarterfinals": "Sferturi", "Semifinals": "Semifinale", "Finals": "Finala",
  "Grand Finals": "Marea finală", "Losers Finals": "Finala perdanților", "match": "meci",
};
const stageName = (x) => (LANG === "ro" ? RO_STAGES[x] || x : x);
const RO_ROLES = { "Referee": "Referee", "Mappooler": "Mappooler", "Caster": "Caster", "Streamer": "Streamer", "Playtester": "Playtester" };
function detail(text) {
  if (LANG !== "ro" || !text) return text;
  let m;
  if (text === "Played") return "Participare";
  if (text === "Hosted the tournament") return "A organizat turneul";
  if (text === "First tournament in the stored history") return "Primul turneu din istoricul stocat";
  if (text === "Adjustment") return "Ajustare";
  if ((m = text.match(/^Qualifier seed #(\d+)$/))) return `Seed #${m[1]} la calificări`;
  if ((m = text.match(/^Qualified: (\d+) slots for (\d+) players \((\d+%)\)$/))) return `Calificat: ${m[1]} locuri pentru ${m[2]} jucători (${m[3]})`;
  if ((m = text.match(/^Qualified: everyone advanced \((\d+) of (\d+)\)$/))) return `Calificat: au avansat toți (${m[1]} din ${m[2]})`;
  if (text === "Qualified: qualifier size not entered yet") return "Calificat: numărul de jucători din calificări nu e introdus încă";
  if ((m = text.match(/^First (.+) tournament of the season$/))) return `Primul turneu ${m[1]} al sezonului`;
  if ((m = text.match(/^Played in (\d{4})-(\d{2})$/))) return `Meci jucat în ${RO_MONTH_FULL[Number(m[2]) - 1]} ${m[1]}`;
  if ((m = text.match(/^(\d+) tournaments this season$/))) return `${m[1]} turnee în acest sezon`;
  if ((m = text.match(/^Reached: (\w+)( \(entered by staff\))?$/))) return `Runda atinsă: ${T.round_words[m[1]] || m[1]}${m[2] ? " (introdus de staff)" : ""}`;
  if ((m = text.match(/^Match cost ([\d.]+) \((.+)\)$/))) return `Match cost ${m[1]} (${stageName(m[2])})`;
  if ((m = text.match(/^Tournament MVP: zsum ([\d.]+) over (\d+) maps$/))) return `MVP turneu: zsum ${m[1]} pe ${m[2]} hărți`;
  if ((m = text.match(/^(.+) MVP: zsum ([\d.]+) over (\d+) maps$/))) return `MVP ${stageName(m[1])}: zsum ${m[2]} pe ${m[3]} hărți`;
  if ((m = text.match(/^([\d,]+) was the best score of (.+)$/))) return `${m[1]} a fost cel mai bun scor din ${stageName(m[2])}`;
  if ((m = text.match(/^Won (\d+)-0 \((.+)\)$/))) return `Câștigat cu ${m[1]}-0 (${stageName(m[2])})`;
  if ((m = text.match(/^Mapped a pool map \(beatmap (\d+)\)$/))) return `Hartă din pool (beatmap ${m[1]})`;
  if ((m = text.match(/^(\w+)( \(role (\d+) of (\d+), reduced\))?$/)) && RO_ROLES[m[1]]) return RO_ROLES[m[1]] + (m[2] ? ` (rolul ${m[3]} din ${m[4]}, redus)` : "");
  return text;
}

document.title = page === "player" ? document.title : `${T['nav_' + page] || ''} · osu!Romania`;
// fill the fixed texts of the page (the page titles stay Romanian on purpose)
document.querySelectorAll("[data-i18n]").forEach((el) => { el.textContent = T[el.dataset.i18n] ?? el.textContent; });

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
function shortDate(iso, withYear) {
  const [y, m, d] = iso.split("-").map(Number);
  return `${d} ${MONTHS[m - 1]}${withYear ? " " + y : ""}`;
}

// small arrow for links that leave the site (an SVG, so no font has to have it)
function external() {
  const ns = "http://www.w3.org/2000/svg";
  const svg = document.createElementNS(ns, "svg");
  svg.setAttribute("viewBox", "0 0 12 12");
  svg.setAttribute("aria-hidden", "true");
  const p = document.createElementNS(ns, "path");
  p.setAttribute("d", "M3 1h8v8M11 1 1 11");
  p.setAttribute("fill", "none");
  p.setAttribute("stroke", "currentColor");
  p.setAttribute("stroke-width", "1.6");
  svg.append(p);
  return svg;
}

async function load(path) {
  const res = await fetch(`${API}${path}`);
  if (!res.ok) throw Object.assign(new Error(`HTTP ${res.status}`), { status: res.status });
  return res.json();
}

function fail(target, message) {
  target.replaceChildren(h("div", { class: "panel empty", text: message }));
}

function footerStamp(iso) {
  const el = $("#stamp");
  if (el && iso) el.textContent = T.updated(String(iso).replace("T", " ").slice(0, 16));
}

// The season card: where we are in the season.
function seasonCard(season) {
  const box = $("#season-card");
  if (!box) return;
  const DAY = 86400000;
  const start = Date.parse(season.start + "T00:00:00Z");
  const end = Date.parse(season.end + "T23:59:59Z");
  const now = Date.now();
  const total = Math.round((end - start) / DAY);
  let status, pct;
  if (now < start) { status = T.starts_in(Math.ceil((start - now) / DAY)); pct = 0; }
  else if (now > end) { status = T.ended; pct = 100; }
  else {
    const n = Math.floor((now - start) / DAY) + 1;
    status = T.day_of(n, total); pct = Math.round((n / total) * 100);
  }
  box.replaceChildren(
    h("b", { text: T.season(season.name) }),
    h("div", { class: "when", text: `${shortDate(season.start)} – ${shortDate(season.end, true)}` }),
    h("div", { class: "stitch", role: "progressbar", "aria-valuenow": pct, "aria-valuemin": 0, "aria-valuemax": 100 }, h("i", { style: `width:${pct}%` })),
    h("div", { class: "left", text: status }));
  box.hidden = false;
}

// ------------------------------------------------------------ circuit table
async function circuitPage() {
  const root = $("#app");
  let data;
  try { data = await load("/circuit"); } catch { return fail(root, T.err_circuit); }
  seasonCard(data.season);
  footerStamp(data.generated_at);

  const groups = data.categories.map((c) => ({ key: c.key, label: c.label, players: c.players }));
  if (data.uncategorised.length) groups.push({ key: "none", label: T.no_rank, players: data.uncategorised });
  let current = new URLSearchParams(location.search).get("c") || (groups.find((g) => g.players.length) || groups[0]).key;
  if (!groups.some((g) => g.key === current)) current = groups[0].key;
  let query = "";

  const tabs = h("div", { class: "tabs", role: "tablist" });
  const search = h("input", { type: "search", placeholder: T.search_player, "aria-label": T.search_player });
  const body = h("div");
  root.replaceChildren(tabs, h("div", { class: "tools" }, search), body);

  function row(p) {
    return h("tr", {},
      h("td", { class: "place" }, p.place <= 4 ? h("span", { class: "romb", title: T.final_spot, text: p.place }) : p.place),
      h("td", {}, h("a", { class: "player", href: `player.html?id=${encodeURIComponent(p.osu_id)}` },
        h("img", { src: avatar(p.osu_id), alt: "", loading: "lazy", width: 34, height: 34 }), h("b", { text: p.name }))),
      h("td", { class: "num hide-sm muted", text: p.tournaments }),
      h("td", { class: "num pts", text: fmt(p.points) }));
  }

  function draw() {
    tabs.replaceChildren(...groups.map((g) => {
      const b = h("button", { role: "tab", "aria-selected": g.key === current }, g.label, h("span", { class: "count", text: g.players.length }));
      b.onclick = () => { current = g.key; history.replaceState(null, "", `?c=${g.key}`); draw(); };
      return b;
    }));
    const group = groups.find((g) => g.key === current);
    const rows = group.players.filter((p) => p.name.toLowerCase().includes(query));
    if (!rows.length) return fail(body, group.players.length ? T.no_name : T.empty_category);
    const items = [];
    rows.forEach((p, i) => {
      items.push(row(p));
      if (p.place === 4 && rows[i + 1] && !query) {
        items.push(h("tr", { class: "cutoff" }, h("td", { colspan: 4 }, h("div", { class: "dash", text: T.cutoff }))));
      }
    });
    body.replaceChildren(
      h("div", { class: "panel scroll" }, h("table", {},
        h("thead", {}, h("tr", {}, h("th", { text: "#" }), h("th", { text: T.th_player }), h("th", { class: "num hide-sm", text: T.th_tournaments }), h("th", { class: "num", text: T.th_points }))),
        h("tbody", {}, items))),
      h("p", { class: "note", text: T.final_note }));
  }
  search.oninput = () => { query = search.value.trim().toLowerCase(); draw(); };
  draw();
}

// -------------------------------------------------------------- player page
async function playerPage() {
  const root = $("#app");
  const id = new URLSearchParams(location.search).get("id");
  if (!id) return fail(root, T.no_player);
  let d;
  try { d = await load(`/circuit/player/${encodeURIComponent(id)}`); }
  catch (e) { return fail(root, e.status === 404 ? T.player_404 : T.err_player); }

  document.title = `${d.name} · osu!Romania`;
  footerStamp(d.generated_at);
  const rules = Object.entries(d.by_rule).sort((a, b) => b[1] - a[1]);
  const top = Math.max(...rules.map(([, v]) => Math.abs(v)), 1);

  const groups = new Map();
  for (const e of d.events) {
    const key = e.tournament || T.manual;
    if (!groups.has(key)) groups.set(key, []);
    groups.get(key).push(e);
  }

  const ledger = [...groups.entries()].map(([name, events]) => h("div", {},
    h("div", { class: "group" }, h("span", { text: name }), h("span", { text: fmt(events.reduce((s, e) => s + e.points, 0)) })),
    events.map((e) => {
      const url = safeUrl(e.match_url);
      return h("div", { class: "ev" },
        h("div", {}, h("div", { class: "rule", text: ruleLabel(e.rule, e.label) }), h("div", { class: "detail", text: detail(e.detail) }),
          e.provisional ? h("div", { class: "prov", text: T.provisional }) : null),
        h("div", { class: "side" }, h("div", { class: "p", text: (e.points > 0 ? "+" : "") + fmt(e.points) }),
          url ? h("a", { class: "match", href: url, target: "_blank", rel: "noopener" }, T.match, external()) : null));
    })));

  root.replaceChildren(
    h("div", { class: "who" },
      h("img", { class: "avatar", src: avatar(d.osu_id), alt: "", width: 92, height: 92 }),
      h("div", {}, h("h1", { text: d.name }),
        h("p", { class: "sub", text: `${d.category_label} · ${T.season(d.season.name)}${d.locked ? "" : T.unlocked}` }))),
    h("div", { class: "score" },
      h("div", {}, h("div", { class: "big", text: fmt(d.points) }), h("div", { class: "l", text: T.points_label })),
      h("div", {}, h("div", { class: "v", text: d.place ? `#${d.place}` : "–" }), h("div", { class: "l", text: d.place ? T.of_in(d.of) : T.no_place })),
      h("div", {}, h("div", { class: "v", text: d.tournaments }), h("div", { class: "l", text: T.tournaments_played }))),
    h("h2", { text: T.where_from }),
    h("div", { class: "panel bars" }, rules.map(([rule, v]) => h("div", { class: "bar" },
      h("span", { text: ruleLabel(rule, d.labels[rule]) }),
      h("div", { class: "stitch" }, h("i", { style: `width:${Math.max(4, Math.round((Math.abs(v) / top) * 100))}%` })),
      h("span", { class: "n", text: fmt(v) })))),
    h("h2", { text: T.every_point }),
    h("div", { class: "panel" }, ledger),
    h("p", { class: "note", text: T.wrong_points }));
}

// --------------------------------------------------------------- rules page
async function rulesPage() {
  const root = $("#app");
  let r;
  try { r = await load("/circuit/rules"); } catch { return fail(root, T.err_rules); }
  const p = r.points;
  const q = p.qualified;
  const R = T.rules;
  const desc = (entry) => (typeof entry[1] === "function" ? entry[1](p) : entry[1]);
  const w = T.round_words;
  const rows = [
    [R.played[0], `+${fmt(p.played)}`, desc(R.played)],
    [R.qualified[0], `+${q.over_half} / +${q.quarter_to_half} / +${q.under_quarter}`, desc(R.qualified)],
    [R.seed[0], p.seed.map(([n, v]) => T.top_n(n, v)).join(", "), desc(R.seed)],
    [R.first[0], `+${p.first_tournament}`, desc(R.first)],
    [R.format[0], `+${p.new_format}`, desc(R.format)],
    [R.month[0], `+${p.activity_month}`, desc(R.month)],
    [R.round[0], `${w.winner} +${p.round.winner}, ${w.final} +${p.round.final}, ${w.semifinal} +${p.round.semifinal}, ${w.quarterfinal} +${p.round.quarterfinal}`, desc(R.round)],
    [R.mvp_match[0], `+${p.mvp_match}`, desc(R.mvp_match)],
    [R.mvp_stage[0], `+${p.mvp_stage}`, desc(R.mvp_stage)],
    [R.mvp_tournament[0], `+${p.mvp_tournament}`, desc(R.mvp_tournament)],
    [R.sweep[0], `+${p.clean_sweep}`, desc(R.sweep)],
    [R.top[0], `+${p.top_score}`, desc(R.top)],
    [R.milestones[0], Object.entries(p.milestones).map(([n, v]) => T.n_tournaments(n, v)).join(", "), desc(R.milestones)],
    [R.staff[0], `${fmt(p.role)} ${T.per_role}`, desc(R.staff)],
    [R.mapper[0], `+${p.mapper}`, desc(R.mapper)],
    [R.host[0], `+${p.host}`, desc(R.host)],
  ];
  seasonCard(r.season);
  root.replaceChildren(
    h("div", { class: "panel scroll rules" }, h("table", {},
      h("thead", {}, h("tr", {}, h("th", { text: T.th_rule }), h("th", { text: T.th_pts }), h("th", { class: "hide-sm", text: T.th_means }))),
      h("tbody", {}, rows.map(([a, b, c]) => h("tr", {}, h("td", { text: a }), h("td", { class: "v", text: b }), h("td", { class: "hide-sm muted", text: c })))))),
    h("h2", { text: T.rank_categories }),
    h("p", { class: "muted", text: T.rank_text }),
    h("div", {}, r.categories.map((c) => h("span", { class: "pill", text: c.label }))),
    h("h2", { text: T.in_short }),
    h("p", { class: "muted", style: "max-width:62ch", text: T.in_short_text }));
}

// ---------------------------------------------------------- tournaments page
async function tournamentsPage() {
  const root = $("#app");
  let data;
  try { data = await load("/tournaments"); } catch { return fail(root, T.err_tournaments); }
  footerStamp(data.generated_at);
  const search = h("input", { type: "search", placeholder: T.search_tournament, "aria-label": T.search_tournament });
  const body = h("div");
  root.replaceChildren(h("div", { class: "tools" }, search), body);
  function draw() {
    const q = search.value.trim().toLowerCase();
    const rows = data.tournaments.filter((t) => t.name.toLowerCase().includes(q) || (t.winner || "").toLowerCase().includes(q));
    if (!rows.length) return fail(body, T.none_found);
    body.replaceChildren(h("div", { class: "panel scroll" }, h("table", {},
      h("thead", {}, h("tr", {}, h("th", { text: T.th_tournament }), h("th", { class: "hide-sm", text: T.th_date }), h("th", { class: "hide-sm", text: T.th_format }), h("th", { text: T.th_winner }))),
      h("tbody", {}, rows.map((t) => h("tr", {},
        h("td", {}, t.forum_url && t.forum_url.startsWith("https://") ? h("a", { href: t.forum_url, target: "_blank", rel: "noopener", text: t.name }) : t.name,
          t.status !== "finished" ? h("span", { class: "tag", text: T[t.status] || t.status }) : null),
        h("td", { class: "hide-sm muted", text: day(t.date) }),
        h("td", { class: "hide-sm muted", text: t.format }),
        h("td", { text: t.winner || "–" })))))),
      h("p", { class: "note", text: T.count(rows.length) }));
  }
  search.oninput = draw;
  draw();
}

({ circuit: circuitPage, player: playerPage, rules: rulesPage, tournaments: tournamentsPage }[page] || (() => {}))();
