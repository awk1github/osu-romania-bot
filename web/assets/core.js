// osu!Romania website: plain JavaScript, no build step.
// Every value from the API is put into the page with textContent, never
// as HTML, so a strange player name cannot inject anything.
// Language: Romanian for visitors whose browser is Romanian, English otherwise,
// until they pick one with the button.
try { const t = localStorage.getItem("osuro-theme"); if (t === "dark" || t === "light") document.documentElement.dataset.theme = t; } catch {}
const LANG = (() => {
  let saved = null;
  try { saved = localStorage.getItem("osuro-lang"); } catch {}
  if (saved === "ro" || saved === "en") return saved;
  return (navigator.language || "").toLowerCase().startsWith("ro") ? "ro" : "en";
})();
document.documentElement.lang = LANG;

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
      seed: ["Qualifier seed", (p) => `Your place by zsum in the qualifiers. Only when the qualifiers had at least ${p.seed_min_players} players.`],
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
      minicup: ["Mini Cup", "Extra points, on top of everything else, only in Mini Cups: for every match you win and for winning the cup."],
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
      seed: ["Seed la calificări", (p) => `Locul tău după zsum la calificări. Doar dacă la calificări au jucat cel puțin ${p.seed_min_players} jucători.`],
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
      minicup: ["Mini Cup", "Puncte în plus, peste toate celelalte, doar în Mini Cup-uri: pentru fiecare meci câștigat și pentru câștigarea cupei."],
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
      minicup_match: "Meci câștigat în Mini Cup", minicup_winner: "Câștigător Mini Cup",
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

function applyI18n(root = document) {
  root.querySelectorAll("[data-i18n]").forEach((el) => { const v = T[el.dataset.i18n]; if (typeof v === "string") { el.textContent = v; el.dataset.t = "T." + el.dataset.i18n; } });
}

function h(tag, attrs, ...children) {
  const el = document.createElement(tag);
  for (const [k, v] of Object.entries(attrs || {})) {
    if (v === null || v === undefined || v === false) continue;
    if (k === "class") el.className = v;
    else if (k === "text") el.textContent = v;
    else if (k.startsWith("on") && typeof v === "function") el.addEventListener(k.slice(2), v);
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
  let res;
  try { res = await fetch(`${API}${path}`, { credentials: "same-origin" }); }
  catch (e) { throw Object.assign(new Error("network"), { path, status: 0 }); }
  if (!res.ok) {
    let info = "";
    try { const d = await res.json(); info = d.detail || d.error || ""; } catch {}
    throw Object.assign(new Error(`HTTP ${res.status}`), { status: res.status, path, info });
  }
  return res.json();
}

// POST / PUT / DELETE with JSON (editors only; the server checks the login again).
async function send(method, path, body) {
  const res = await fetch(`${API}${path}`, {
    method, credentials: "same-origin",
    headers: body === undefined ? {} : { "Content-Type": "application/json" },
    body: body === undefined ? undefined : JSON.stringify(body),
  });
  let data = null;
  try { data = await res.json(); } catch {}
  if (!res.ok) throw Object.assign(new Error((data && data.error) || `HTTP ${res.status}`), { status: res.status });
  return data;
}

function paint(el, ...nodes) {
  el.replaceChildren(...nodes.flat().filter((x) => x !== null && x !== undefined && x !== false));
}

// An error box; the small line says which request failed, to help whoever runs the site.
function fail(target, message, err) {
  const why = err && err.path ? `${err.path} · ${err.status ? err.info ? err.message + ": " + err.info : err.message : "no answer from the server"}` : "";
  target.replaceChildren(h("div", { class: "panel empty" }, h("div", { text: message }), why ? h("div", { class: "why", text: why }) : null));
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
