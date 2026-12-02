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
    nav_circuit: "Circuit", nav_rules: "Rules", nav_tournaments: "Tournaments",
    nav_home: "Home", nav_leaderboard: "Leaderboard", nav_stats: "Stats",
    sub_home: "The Romanian osu! tournament scene: ratings, circuit and history.",
    sub_leaderboard: "Romanian players ranked by tournament rating.",
    sub_stats: "The Romanian tournament scene in numbers.",
    t_tournaments: "Tournaments", t_matches: "Matches", t_maps: "Maps", t_players: "Players",
    home_top: "Top players", home_latest: "Latest tournaments", all_leaderboard: "Full leaderboard",
    all_tournaments: "All tournaments", view_standings: "Circuit standings", view_rules: "Circuit rules",
    err_home: "Could not load the page right now. Try again in a minute.",
    th_rating: "Rating", th_tier: "Tier", th_scores: "Scores", all_tiers: "All tiers",
    search_players: "Find a player…", show_more: "Show more", players_count: (n) => `${n} players`,
    lb_note: (n) => `Ratings are fitted from every valid score of the stored tournaments. Players need at least ${n} scores to be listed; "Unranked" means the rating is still provisional.`,
    err_lb: "Could not load the leaderboard right now. Try again in a minute.",
    th_team: "Team", th_result: "Result", th_stage: "Stage", th_players: "Players",
    status: { finished: "Finished", ongoing: "Ongoing", registration: "Registration", cancelled: "Cancelled" },
    f_winner: "Winner", f_runner_up: "Runner-up", f_host: "Host", f_field: "Field", f_matches: "Matches", f_maps: "Maps",
    teams_n: (n, size) => (size > 1 ? `${n} teams` : `${n} players`),
    forum_post: "Forum post", circuit_excl: "This tournament does not count for the circuit.",
    other_divisions: "Other divisions", lineup: "Romanian players", match_list: "Matches", stages_h: "Stages",
    n_matches: (n) => (n === 1 ? "1 match" : `${n} matches`), qualifier_lobby: "Qualifier lobby",
    err_tournament: "Could not load this tournament right now.", no_tournament: "Tournament not found.",
    res_winner: "Winner", res_second: "Runner-up",
    skill_h: "Skill rating", rating_l: "rating", place_ro: (p, n) => `#${p} in Romania`,
    above_pct: (x) => `Above ${x}% of rated players`, next_tier: (t, n) => `${n} to ${t}`,
    margin_l: (m) => `±${m}`, provisional_rating: "Provisional rating: too few scores to be sure yet.",
    scores_l: "scores", maps_l: "maps",
    best_scores: "Best scores", th_map: "Map", th_mods: "Mods", th_score: "Score", th_above: "Above expected", th_place: "Place",
    map_link: "beatmap", by_mod: "By mod", vs_expected: "vs. expected",
    tournaments_h: "Tournaments", circuit_h: "Circuit", osu_profile: "osu! profile",
    no_skill: "No rating yet: not enough stored scores.",
    err_stats: "Could not load the statistics right now.",
    st_by_year: "Tournaments per year", st_by_format: "By format", st_active: "Most tournaments played", st_titles: "Most tournament wins",
    st_none: "Nothing here yet.", n_titles: (n) => (n === 1 ? "1 win" : `${n} wins`), n_tourn: (n) => (n === 1 ? "1 tournament" : `${n} tournaments`),
    view_player: "Profile",
    loading: "Loading…",
    sub_circuit: "Season standings of the Romanian osu! circuit.",
    sub_rules: "How points are earned in the circuit.",
    sub_tournaments: "Every tournament of the Romanian scene the bot has stored.",
    footer: "osu!Romania · a community project",
    updated: (t) => `Data updated ${t} UTC`,
    err_circuit: "Could not load the standings right now. Try again in a minute.",
    err_rules: "Could not load the rules right now.",
    err_tournaments: "Could not load the tournaments right now.",
    err_player: "Could not load this player right now.",
    no_player: "No player selected.",
    player_404: "Player not found.",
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
    nav_circuit: "Circuit", nav_rules: "Regulament", nav_tournaments: "Turnee",
    nav_home: "Acasă", nav_leaderboard: "Clasament", nav_stats: "Statistici",
    sub_home: "Scena de turnee osu! din România: ratinguri, circuit și istoric.",
    sub_leaderboard: "Jucătorii români, ordonați după ratingul de turnee.",
    sub_stats: "Scena de turnee din România în cifre.",
    t_tournaments: "Turnee", t_matches: "Meciuri", t_maps: "Hărți", t_players: "Jucători",
    home_top: "Cei mai buni jucători", home_latest: "Ultimele turnee", all_leaderboard: "Clasamentul complet",
    all_tournaments: "Toate turneele", view_standings: "Clasamentul circuitului", view_rules: "Regulamentul circuitului",
    err_home: "Nu am putut încărca pagina acum. Încearcă din nou într-un minut.",
    th_rating: "Rating", th_tier: "Nivel", th_scores: "Scoruri", all_tiers: "Toate nivelurile",
    search_players: "Caută un jucător…", show_more: "Arată mai mulți", players_count: (n) => `${n} jucători`,
    lb_note: (n) => `Ratingurile se calculează din toate scorurile valide ale turneelor stocate. Un jucător apare în clasament de la ${n} scoruri; „Unranked” înseamnă că ratingul este încă provizoriu.`,
    err_lb: "Nu am putut încărca clasamentul acum. Încearcă din nou într-un minut.",
    th_team: "Echipă", th_result: "Rezultat", th_stage: "Etapă", th_players: "Jucători",
    status: { finished: "Încheiat", ongoing: "În desfășurare", registration: "Înscrieri", cancelled: "Anulat" },
    f_winner: "Câștigător", f_runner_up: "Finalist", f_host: "Organizator", f_field: "Participanți", f_matches: "Meciuri", f_maps: "Hărți",
    teams_n: (n, size) => (size > 1 ? `${n} echipe` : `${n} jucători`),
    forum_post: "Anunț pe forum", circuit_excl: "Acest turneu nu contează pentru circuit.",
    other_divisions: "Alte divizii", lineup: "Jucători români", match_list: "Meciuri", stages_h: "Etape",
    n_matches: (n) => (n === 1 ? "un meci" : `${n} meciuri`), qualifier_lobby: "Lobby de calificare",
    err_tournament: "Nu am putut încărca turneul acum.", no_tournament: "Turneul nu a fost găsit.",
    res_winner: "Câștigător", res_second: "Locul 2",
    skill_h: "Rating de skill", rating_l: "rating", place_ro: (p, n) => `#${p} în România`,
    above_pct: (x) => `Peste ${x}% dintre jucătorii cu rating`, next_tier: (t, n) => `${n} până la ${t}`,
    margin_l: (m) => `±${m}`, provisional_rating: "Rating provizoriu: prea puține scoruri ca să fim siguri.",
    scores_l: "scoruri", maps_l: "hărți",
    best_scores: "Cele mai bune scoruri", th_map: "Hartă", th_mods: "Mod-uri", th_score: "Scor", th_above: "Peste așteptări", th_place: "Loc",
    map_link: "beatmap", by_mod: "După mod", vs_expected: "față de așteptări",
    tournaments_h: "Turnee", circuit_h: "Circuit", osu_profile: "Profil osu!",
    no_skill: "Încă fără rating: nu sunt destule scoruri stocate.",
    err_stats: "Nu am putut încărca statisticile acum.",
    st_by_year: "Turnee pe an", st_by_format: "După format", st_active: "Cele mai multe turnee jucate", st_titles: "Cele mai multe turnee câștigate",
    st_none: "Încă nimic aici.", n_titles: (n) => (n === 1 ? "o victorie" : n < 20 ? `${n} victorii` : `${n} de victorii`), n_tourn: (n) => (n === 1 ? "un turneu" : n < 20 ? `${n} turnee` : `${n} de turnee`),
    view_player: "Profil",
    loading: "Se încarcă…",
    sub_circuit: "Clasamentul sezonului circuitului osu! din România.",
    sub_rules: "Cum se câștigă puncte în circuit.",
    sub_tournaments: "Toate turneele scenei românești stocate de bot.",
    footer: "osu!Romania · un proiect al comunității",
    updated: (t) => `Date actualizate ${t} UTC`,
    err_circuit: "Nu am putut încărca clasamentul acum. Încearcă din nou într-un minut.",
    err_rules: "Nu am putut încărca regulamentul acum.",
    err_tournaments: "Nu am putut încărca turneele acum.",
    err_player: "Nu am putut încărca jucătorul acum.",
    no_player: "Niciun jucător ales.",
    player_404: "Jucătorul nu a fost găsit.",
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

document.title = `${T['nav_' + page] || T.nav_tournaments} · osu!Romania`;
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

function paint(el, ...nodes) {
  el.replaceChildren(...nodes.flat().filter((x) => x !== null && x !== undefined && x !== false));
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
  if (!box || !season) return;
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
  paint(root, tabs, h("div", { class: "tools" }, search), body);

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
    paint(body, 
      h("div", { class: "panel scroll" }, h("table", {},
        h("thead", {}, h("tr", {}, h("th", { text: "#" }), h("th", { text: T.th_player }), h("th", { class: "num hide-sm", text: T.th_tournaments }), h("th", { class: "num", text: T.th_points }))),
        h("tbody", {}, items))),
      h("p", { class: "note", text: T.final_note }));
  }
  search.oninput = () => { query = search.value.trim().toLowerCase(); draw(); };
  draw();
}


// ------------------------------------------------------------- shared bits
const TIER_NAMES = ["Bronze", "Silver", "Gold", "Platinum", "Diamond", "Master", "Grandmaster"];
function tierBadge(tier, provisional) {
  const base = provisional ? "Unranked" : String(tier || "Unranked").split(" ")[0];
  return h("span", { class: "tier", "data-tier": TIER_NAMES.includes(base) ? base : "Unranked" }, h("i"), provisional ? "Unranked" : tier);
}
const fmtInt = (n) => Number(n).toLocaleString(LANG === "ro" ? "ro-RO" : "en-US");
const playerLink = (id, name, img = true) => h("a", { class: "player", href: `player.html?id=${encodeURIComponent(id)}` },
  img ? h("img", { src: avatar(id), alt: "", loading: "lazy", width: 34, height: 34 }) : null, h("b", { text: name }));
const formatLabel = (n) => (n === 1 ? "1v1" : n < 4 ? `${n}v${n}` : "4v4+");
const tournamentLink = (t) => h("a", { href: `tournament.html?id=${encodeURIComponent(t.id)}`, text: t.name });
function resultText(placement, round) {
  if (placement === 1) return T.res_winner;
  if (placement === 2) return T.res_second;
  return round ? stageName(round) : "–";
}
function tile(value, label) {
  return h("div", { class: "tile" }, h("div", { class: "v", text: value }), h("div", { class: "l", text: label }));
}
const statusTag = (st) => (st && st !== "finished" ? h("span", { class: "tag", text: T.status[st] || st }) : null);

// ---------------------------------------------------------------- home page
async function homePage() {
  const root = $("#app");
  let stats, lb, list, circuitData;
  try {
    [stats, lb, list, circuitData] = await Promise.all([load("/stats"), load("/leaderboard"), load("/tournaments"), load("/circuit").catch(() => null)]);
  } catch { return fail(root, T.err_home); }
  footerStamp(stats.generated_at);
  seasonCard((circuitData || {}).season || null);
  const t = stats.totals;
  const latest = list.tournaments.slice(0, 6);
  paint(root, 
    h("div", { class: "tiles" }, tile(fmtInt(t.tournaments), T.t_tournaments), tile(fmtInt(t.matches), T.t_matches), tile(fmtInt(t.maps), T.t_maps), tile(fmtInt(t.players), T.t_players)),
    h("div", { class: "cols" },
      h("section", {}, h("h2", { text: T.home_top }),
        h("div", { class: "panel scroll" }, h("table", {}, h("tbody", {}, lb.players.slice(0, 5).map((p) => h("tr", {},
          h("td", { class: "place", text: p.place }), h("td", {}, playerLink(p.osu_id, p.name)),
          h("td", { class: "hide-sm" }, tierBadge(p.tier, p.provisional)), h("td", { class: "num pts", text: fmtInt(p.rating) })))))),
        h("p", { class: "more" }, h("a", { href: "leaderboard.html", text: T.all_leaderboard + " →" }))),
      h("section", {}, h("h2", { text: T.home_latest }),
        h("div", { class: "panel scroll" }, h("table", {}, h("tbody", {}, latest.map((x) => h("tr", {},
          h("td", {}, tournamentLink(x), statusTag(x.status)), h("td", { class: "hide-sm muted", text: day(x.date) }), h("td", { class: "num", text: x.winner || "–" })))))),
        h("p", { class: "more" }, h("a", { href: "tournaments.html", text: T.all_tournaments + " →" })))),
    h("p", { class: "more" }, h("a", { href: "circuit.html", text: T.view_standings + " →" }), h("a", { href: "rules.html", text: T.view_rules + " →" })));
}

// --------------------------------------------------------- leaderboard page
async function leaderboardPage() {
  const root = $("#app");
  let data;
  try { data = await load("/leaderboard"); } catch { return fail(root, T.err_lb); }
  footerStamp(data.generated_at);
  const PAGE = 50;
  let shown = PAGE, query = "", tier = "", sort = "rating", dir = -1;
  const search = h("input", { type: "search", placeholder: T.search_players, "aria-label": T.search_players });
  const select = h("select", { "aria-label": T.th_tier }, h("option", { value: "", text: T.all_tiers }),
    [...TIER_NAMES, "Unranked"].map((n) => h("option", { value: n, text: n })));
  const body = h("div");
  paint(root, h("div", { class: "tools row" }, search, select), body);
  const baseTier = (p) => (p.provisional ? "Unranked" : p.tier.split(" ")[0]);
  function draw() {
    let rows = data.players.filter((p) => p.name.toLowerCase().includes(query) && (!tier || baseTier(p) === tier));
    rows = rows.slice().sort((a, b) => dir * (a[sort] - b[sort]) || a.place - b.place);
    if (!rows.length) return fail(body, T.no_name);
    const th = (key, label, cls = "num") => {
      const b = h("button", { class: "sort", "aria-pressed": sort === key, text: label + (sort === key ? (dir < 0 ? " ↓" : " ↑") : "") });
      b.onclick = () => { if (sort === key) dir = -dir; else { sort = key; dir = -1; } draw(); };
      return h("th", { class: cls }, b);
    };
    const visible = rows.slice(0, shown);
    paint(body, 
      h("div", { class: "panel scroll" }, h("table", {},
        h("thead", {}, h("tr", {}, h("th", { text: "#" }), h("th", { text: T.th_player }), h("th", { class: "hide-sm", text: T.th_tier }),
          th("rating", T.th_rating), th("tournaments", T.th_tournaments, "num hide-sm"), th("scores", T.th_scores, "num hide-sm"))),
        h("tbody", {}, visible.map((p) => h("tr", {},
          h("td", { class: "place", text: p.place }), h("td", {}, playerLink(p.osu_id, p.name)),
          h("td", { class: "hide-sm" }, tierBadge(p.tier, p.provisional)),
          h("td", { class: "num pts", text: fmtInt(p.rating) }),
          h("td", { class: "num hide-sm muted", text: p.tournaments }), h("td", { class: "num hide-sm muted", text: fmtInt(p.scores) })))))),
      rows.length > shown ? h("button", { class: "btn", text: T.show_more, onclick: () => { shown += PAGE; draw(); } }) : null,
      h("p", { class: "note", text: `${T.players_count(rows.length)} · ${T.lb_note(data.min_scores)}` }));
  }
  search.oninput = () => { query = search.value.trim().toLowerCase(); shown = PAGE; draw(); };
  select.onchange = () => { tier = select.value; shown = PAGE; draw(); };
  draw();
}

// -------------------------------------------------------------- player page
function circuitSection(d) {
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
  return h("section", {},
    h("h2", { text: `${T.circuit_h} · ${T.season(d.season.name)}` }),
    h("p", { class: "muted", text: `${d.category_label}${d.locked ? "" : T.unlocked}` }),
    h("div", { class: "score" },
      h("div", {}, h("div", { class: "big", text: fmt(d.points) }), h("div", { class: "l", text: T.points_label })),
      h("div", {}, h("div", { class: "v", text: d.place ? `#${d.place}` : "–" }), h("div", { class: "l", text: d.place ? T.of_in(d.of) : T.no_place })),
      h("div", {}, h("div", { class: "v", text: d.tournaments }), h("div", { class: "l", text: T.tournaments_played }))),
    h("h3", { text: T.where_from }),
    h("div", { class: "panel bars" }, rules.map(([rule, v]) => h("div", { class: "bar" },
      h("span", { text: ruleLabel(rule, d.labels[rule]) }),
      h("div", { class: "stitch" }, h("i", { style: `width:${Math.max(4, Math.round((Math.abs(v) / top) * 100))}%` })),
      h("span", { class: "n", text: fmt(v) })))),
    h("h3", { text: T.every_point }),
    h("div", { class: "panel" }, ledger),
    h("p", { class: "note", text: T.wrong_points }));
}

async function playerPage() {
  const root = $("#app");
  const id = new URLSearchParams(location.search).get("id");
  if (!id) return fail(root, T.no_player);
  let d;
  try { d = await load(`/player/${encodeURIComponent(id)}`); }
  catch (e) { return fail(root, e.status === 404 ? T.player_404 : T.err_player); }
  const circuitData = await load(`/circuit/player/${encodeURIComponent(id)}`).catch(() => null);

  document.title = `${d.name} · osu!Romania`;
  footerStamp(d.generated_at);
  const r = d.rating;
  const skill = r ? h("section", {},
    h("h2", { text: T.skill_h }),
    h("div", { class: "score" },
      h("div", {}, h("div", { class: "big", text: fmtInt(r.value) }), h("div", { class: "l" }, tierBadge(r.tier, r.provisional), r.margin ? ` ${T.margin_l(r.margin)}` : "")),
      h("div", {}, h("div", { class: "v", text: r.place ? T.place_ro(r.place) : "–" }),
        h("div", { class: "l", text: r.percentile !== null && r.percentile !== undefined ? T.above_pct(Math.round(r.percentile)) : `${fmtInt(r.scores)} ${T.scores_l}` })),
      h("div", {}, h("div", { class: "v", text: `${fmtInt(r.scores)} ${T.scores_l}` }),
        h("div", { class: "l", text: r.next_tier ? T.next_tier(r.next_tier, r.points_to_next) : `${fmtInt(r.maps)} ${T.maps_l}` }))),
    r.provisional ? h("p", { class: "note", text: T.provisional_rating }) : null,
    d.best_scores.length ? h("div", {}, h("h3", { text: T.best_scores }),
      h("div", { class: "panel scroll" }, h("table", {},
        h("thead", {}, h("tr", {}, h("th", { text: T.th_map }), h("th", { text: T.th_mods }), h("th", { class: "num", text: T.th_score }), h("th", { class: "num hide-sm", text: T.th_above }), h("th", { class: "num hide-sm", text: T.th_place }))),
        h("tbody", {}, d.best_scores.map((b) => h("tr", {},
          h("td", {}, h("a", { class: "match", href: safeUrl(b.beatmap_url) || "#", target: "_blank", rel: "noopener" }, `${T.map_link} ${b.beatmap_id}`, external())),
          h("td", { class: "muted", text: b.mods }), h("td", { class: "num", text: fmtInt(b.score) }),
          h("td", { class: "num hide-sm", text: `+${fmt(b.above_expected)}%` }), h("td", { class: "num hide-sm muted", text: `${b.place}/${b.field}` }))))))) : null,
    Object.keys(r.mods || {}).length ? h("div", {}, h("h3", { text: T.by_mod }),
      h("div", { class: "chips" }, Object.entries(r.mods).map(([m, v]) => h("span", { class: "pill", text: `${m} · ${v.scores} ${T.scores_l} · ${v.vs_expected > 0 ? "+" : ""}${fmt(v.vs_expected)}% ${T.vs_expected}` })))) : null)
    : h("p", { class: "muted", text: T.no_skill });

  const ts = d.tournaments.length ? h("section", {},
    h("h2", { text: T.tournaments_h }),
    h("div", { class: "panel scroll" }, h("table", {},
      h("thead", {}, h("tr", {}, h("th", { text: T.th_tournament }), h("th", { class: "hide-sm", text: T.th_date }), h("th", { class: "hide-sm", text: T.th_team }), h("th", { text: T.th_result }))),
      h("tbody", {}, d.tournaments.map((x) => h("tr", {},
        h("td", {}, tournamentLink(x), statusTag(x.status)), h("td", { class: "hide-sm muted", text: day(x.date) }),
        h("td", { class: "hide-sm muted", text: x.team || "–" }), h("td", { text: resultText(x.placement, x.round) }))))))) : null;

  paint(root, 
    h("div", { class: "who" },
      h("img", { class: "avatar", src: avatar(d.osu_id), alt: "", width: 80, height: 80 }),
      h("div", {}, h("h1", { text: d.name }),
        h("p", { class: "sub" }, h("a", { class: "match", href: `https://osu.ppy.sh/users/${encodeURIComponent(d.osu_id)}`, target: "_blank", rel: "noopener" }, T.osu_profile, external())))),
    skill, ts, circuitData ? circuitSection(circuitData) : null);
}

// ---------------------------------------------------------- tournament page
async function tournamentPage() {
  const root = $("#app");
  const id = new URLSearchParams(location.search).get("id");
  if (!id) return fail(root, T.no_tournament);
  let d;
  try { d = await load(`/tournaments/${encodeURIComponent(id)}`); }
  catch (e) { return fail(root, e.status === 404 ? T.no_tournament : T.err_tournament); }
  document.title = `${d.name} · osu!Romania`;
  footerStamp(d.generated_at);

  const facts = h("div", { class: "tiles" },
    d.winner ? tile(d.winner, T.f_winner) : null,
    d.runner_up ? tile(d.runner_up, T.f_runner_up) : null,
    d.host ? tile(d.host, T.f_host) : null,
    d.teams ? tile(T.teams_n(d.teams, d.team_size), T.f_field) : null,
    d.matches_total ? tile(fmtInt(d.matches_total), T.f_matches) : null,
    d.maps_total ? tile(fmtInt(d.maps_total), T.f_maps) : null);
  const roster = (names) => (names && names.length ? names.join(", ") : "");

  const byStage = new Map();
  for (const m of d.matches) {
    const k = m.stage || "–";
    if (!byStage.has(k)) byStage.set(k, []);
    byStage.get(k).push(m);
  }
  const stageBlocks = [...byStage.entries()].map(([stage, list]) => h("details", { class: "stage" },
    h("summary", {}, h("b", { text: stageName(stage) }), h("span", { class: "muted", text: ` · ${T.n_matches(list.length)}` })),
    h("div", { class: "panel scroll" }, h("table", {}, h("tbody", {}, list.map((m) => {
      const url = safeUrl(m.url);
      const title = m.kind === "qualifier" ? T.qualifier_lobby : m.team_a && m.team_b ? `${m.team_a} – ${m.team_b}` : m.name || `#${m.mp_id}`;
      const score = m.kind === "match" && m.points_a !== null && m.points_b !== null ? `${m.points_a} – ${m.points_b}` : "";
      return h("tr", {}, h("td", { text: title }), h("td", { class: "num pts", text: score }), h("td", { class: "hide-sm muted", text: day(m.played_at) }),
        h("td", { class: "num" }, url ? h("a", { class: "match", href: url, target: "_blank", rel: "noopener" }, T.match, external()) : null));
    }))))));

  const links = [];
  if (d.forum_url && d.forum_url.startsWith("https://")) links.push({ label: T.forum_post, url: d.forum_url });
  for (const l of d.links) if (typeof l.url === "string" && l.url.startsWith("https://")) links.push(l);

  paint(root, 
    h("div", { class: "who" }, h("div", {},
      h("h1", { text: d.name }),
      h("p", { class: "sub" }, [d.format, day(d.date), d.division, T.status[d.status] || d.status].filter(Boolean).join(" · ")))),
    links.length ? h("div", { class: "chips" }, links.map((l) => h("a", { class: "pill link", href: l.url, target: "_blank", rel: "noopener" }, l.label, external()))) : null,
    d.counts_for_circuit ? null : h("p", { class: "note", text: T.circuit_excl }),
    facts,
    (d.winner_players.length || d.runner_up_players.length)
      ? h("p", { class: "muted" }, [d.winner_players.length ? `${T.f_winner}: ${roster(d.winner_players)}` : "", d.runner_up_players.length ? `${T.f_runner_up}: ${roster(d.runner_up_players)}` : ""].filter(Boolean).join("  ·  ")) : null,
    d.description ? h("p", { class: "desc", text: d.description }) : null,
    d.siblings.length ? h("div", {}, h("h2", { text: T.other_divisions }),
      h("div", { class: "chips" }, d.siblings.map((x) => h("span", { class: "pill", text: `${x.name}${x.winner ? " · " + x.winner : ""}` })))) : null,
    d.participants.length ? h("div", {}, h("h2", { text: T.lineup }),
      h("div", { class: "panel scroll" }, h("table", {},
        h("thead", {}, h("tr", {}, h("th", { text: T.th_player }), h("th", { class: "hide-sm", text: T.th_team }), h("th", { text: T.th_result }))),
        h("tbody", {}, d.participants.map((p) => h("tr", {}, h("td", {}, playerLink(p.osu_id, p.name)), h("td", { class: "hide-sm muted", text: p.team || "–" }), h("td", { text: resultText(p.placement, p.round) }))))))) : null,
    stageBlocks.length ? h("div", {}, h("h2", { text: T.match_list }), stageBlocks) : null);
}

// ---------------------------------------------------------------- stats page
async function statsPage() {
  const root = $("#app");
  let d;
  try { d = await load("/stats"); } catch { return fail(root, T.err_stats); }
  footerStamp(d.generated_at);
  const t = d.totals;
  const bars = (rows, label, value) => {
    const top = Math.max(...rows.map(value), 1);
    return h("div", { class: "panel bars" }, rows.length ? rows.map((r) => h("div", { class: "bar" }, h("span", { text: label(r) }),
      h("div", { class: "stitch" }, h("i", { style: `width:${Math.max(3, Math.round((value(r) / top) * 100))}%` })), h("span", { class: "n", text: value(r) }))) : h("p", { class: "muted", text: T.st_none }));
  };
  const people = (rows, text) => h("div", { class: "panel scroll" }, rows.length ? h("table", {}, h("tbody", {}, rows.map((r, i) => h("tr", {},
    h("td", { class: "place", text: i + 1 }), h("td", {}, playerLink(r.osu_id, r.name)), h("td", { class: "num muted", text: text(r) }))))) : h("p", { class: "muted pad", text: T.st_none }));
  paint(root, 
    h("div", { class: "tiles" }, tile(fmtInt(t.tournaments), T.t_tournaments), tile(fmtInt(t.matches), T.t_matches), tile(fmtInt(t.maps), T.t_maps), tile(fmtInt(t.players), T.t_players)),
    h("div", { class: "cols" },
      h("section", {}, h("h2", { text: T.st_by_year }), bars(d.by_year, (r) => r.year, (r) => r.tournaments)),
      h("section", {}, h("h2", { text: T.st_by_format }), bars(d.by_format, (r) => formatLabel(r.team_size), (r) => r.tournaments))),
    h("div", { class: "cols" },
      h("section", {}, h("h2", { text: T.st_active }), people(d.most_active, (r) => T.n_tourn(r.tournaments))),
      h("section", {}, h("h2", { text: T.st_titles }), people(d.most_titles, (r) => T.n_titles(r.titles)))));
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
  paint(root, 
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
  paint(root, h("div", { class: "tools" }, search), body);
  function draw() {
    const q = search.value.trim().toLowerCase();
    const rows = data.tournaments.filter((t) => t.name.toLowerCase().includes(q) || (t.winner || "").toLowerCase().includes(q));
    if (!rows.length) return fail(body, T.none_found);
    paint(body, h("div", { class: "panel scroll" }, h("table", {},
      h("thead", {}, h("tr", {}, h("th", { text: T.th_tournament }), h("th", { class: "hide-sm", text: T.th_date }), h("th", { class: "hide-sm", text: T.th_format }), h("th", { text: T.th_winner }))),
      h("tbody", {}, rows.map((t) => h("tr", {},
        h("td", {}, tournamentLink(t), statusTag(t.status)),
        h("td", { class: "hide-sm muted", text: day(t.date) }),
        h("td", { class: "hide-sm muted", text: t.format }),
        h("td", { text: t.winner || "–" })))))),
      h("p", { class: "note", text: T.count(rows.length) }));
  }
  search.oninput = draw;
  draw();
}

({ home: homePage, leaderboard: leaderboardPage, circuit: circuitPage, player: playerPage, rules: rulesPage, tournaments: tournamentsPage, tournament: tournamentPage, stats: statsPage }[page] || (() => {}))();
