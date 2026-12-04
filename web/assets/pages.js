// ------------------------------------------------------------ circuit table
async function standingsPage() {
  addCircuitNav("standings");
  const root = $("#app");
  paint(root, skTable(9));
  let data;
  try { data = await load("/circuit"); } catch (e) { return fail(root, T.err_circuit, e); }
  seasonCard(data.season);
  footerStamp(data.generated_at);

  const groups = data.categories.map((c) => ({ key: c.key, label: c.label, players: c.players }));
  if (data.uncategorised.length) groups.push({ key: "none", label: T.no_rank, players: data.uncategorised });
  let current = new URLSearchParams(location.search).get("c") || (groups.find((g) => g.players.length) || groups[0]).key;
  if (!groups.some((g) => g.key === current)) current = groups[0].key;
  let query = "";

  const tabs = h("div", { class: "tabs", role: "tablist" });
  const search = h("input", { type: "search", placeholder: T.search_player, "aria-label": T.search_player });
  const leaders = h("div"), body = h("div");
  paint(root, tabs, leaders, h("div", { class: "tools" }, search), body);

  const leaderCard = (p) => h("a", { class: "leader", href: `player.html?id=${encodeURIComponent(p.osu_id)}` },
    h("span", { class: "lp", text: p.place }), h("img", { src: avatar(p.osu_id), alt: "", loading: "lazy", width: 44, height: 44 }),
    h("span", { class: "ln" }, h("b", { text: p.name }), h("span", { class: "muted", text: `${fmt(p.points)} ${T.th_points.toLowerCase()}` })));

  function row(p, best) {
    return h("tr", { class: p.place <= 4 ? "final" : "" },
      h("td", { class: "place", text: p.place }),
      h("td", {}, h("a", { class: "player", href: `player.html?id=${encodeURIComponent(p.osu_id)}` },
        h("img", { src: avatar(p.osu_id), alt: "", loading: "lazy", width: 34, height: 34 }), h("b", { text: p.name }))),
      h("td", { class: "num hide-sm muted", text: p.tournaments }),
      h("td", { class: "pts-cell" }, h("span", { class: "pts", text: fmt(p.points) }), h("i", { class: "ptsbar", style: `width:${Math.max(2, Math.round((p.points / best) * 100))}%` })));
  }

  function draw() {
    tabs.replaceChildren(...groups.map((g) => {
      const b = h("button", { role: "tab", "aria-selected": g.key === current }, g.label, h("span", { class: "count", text: g.players.length }));
      b.onclick = () => { current = g.key; history.replaceState(null, "", `?c=${g.key}`); draw(); };
      return b;
    }));
    const group = groups.find((g) => g.key === current);
    paint(leaders, group.players.length && current !== "none" ? h("div", { class: "leaders" }, group.players.slice(0, 4).map(leaderCard)) : null);
    const rows = group.players.filter((p) => p.name.toLowerCase().includes(query));
    if (!rows.length) return fail(body, group.players.length ? T.no_name : T.empty_category);
    const best = Math.max(1, ...group.players.map((p) => p.points));
    const items = [];
    rows.forEach((p, i) => {
      items.push(row(p, best));
      if (p.place === 4 && rows[i + 1] && !query) {
        items.push(h("tr", { class: "cutoff" }, h("td", { colspan: 4 }, h("div", { class: "dash", text: T.cutoff }))));
      }
    });
    paint(body,
      h("div", { class: "panel scroll" }, h("table", { class: "standings" },
        h("thead", {}, h("tr", {}, h("th", { text: "#" }), h("th", { text: T.th_player }), h("th", { class: "num hide-sm", text: T.th_tournaments }), h("th", { class: "num", text: T.th_points }))),
        h("tbody", {}, items))),
      h("p", { class: "note", text: T.final_note }));
  }
  search.oninput = () => { query = search.value.trim().toLowerCase(); draw(); };
  draw();
}

// ---------------------------------------------------------------- skeletons
// placeholders that keep the shape of the page while data loads
const sk = (w, hgt, cls = "") => h("i", { class: "sk " + cls, style: `width:${w};${hgt ? "height:" + hgt : ""}` });
function skTable(rows = 8, tools = true) {
  return h("div", { class: "skel", "aria-busy": "true", "aria-label": T.loading },
    tools ? h("div", { class: "sk-tools" }, sk("100%", "40px")) : null,
    h("div", { class: "panel" }, [...Array(rows)].map((_, i) => h("div", { class: "sk-row" },
      sk("30px", "30px", "round"), sk(`${44 + ((i * 17) % 28)}%`, "14px"), sk("12%", "14px", "hide-sm"), sk("14%", "14px")))));
}
const skCards = (n = 3) => h("div", { class: "skel", "aria-busy": "true", "aria-label": T.loading }, [...Array(n)].map(() =>
  h("div", { class: "panel sk-card" }, sk("40%", "20px"), sk("90%", "12px"), sk("70%", "12px"))));
const skArticle = () => h("div", { class: "skel", "aria-busy": "true", "aria-label": T.loading },
  sk("46%", "30px"), sk("100%", "13px"), sk("92%", "13px"), sk("80%", "13px"), h("div", { class: "panel sk-card" }, sk("30%", "16px"), sk("100%", "12px"), sk("100%", "12px")));
const skBlock = (hgt = "140px") => h("div", { class: "skel", "aria-busy": "true", "aria-label": T.loading }, h("div", { class: "panel" }, sk("100%", hgt, "flat")));
const skWrap = (...kids) => h("div", { class: "skel", "aria-busy": "true", "aria-label": T.loading }, kids);
const skRows = (n = 5) => skWrap(h("div", { class: "panel" }, [...Array(n)].map((_, i) => h("div", { class: "sk-row" }, sk("30px", "30px", "round"), sk(`${40 + ((i * 13) % 30)}%`, "14px"), sk("12%", "14px")))));
const skTiles = () => skWrap(h("div", { class: "tiles" }, [...Array(4)].map(() => h("div", { class: "tile" }, sk("55%", "26px"), sk("70%", "12px")))));
const skNews = () => skWrap(
  h("div", { class: "panel sk-feat" }, h("div", { class: "sk-chips" }, sk("70px", "22px", "pill"), sk("90px", "22px", "pill")), sk("62%", "28px"), sk("96%", "13px"), sk("84%", "13px"), sk("90px", "14px")),
  h("div", { class: "mini-posts" }, [0, 1].map(() => h("div", { class: "panel sk-card" }, sk("80%", "16px"), sk("40%", "20px", "pill")))));
const skSpot = () => skWrap(
  h("div", { class: "sk-spot-head" }, h("div", { class: "sk-spot-title" }, sk("260px", "30px"), sk("320px", "13px")), h("div", { class: "sk-cd" }, [...Array(4)].map(() => sk("66px", "70px")))),
  sk("100%", "34px"), sk("180px", "20px"), skRows(4).firstChild);
const skStaff = () => skWrap(sk("120px", "20px"), h("div", { class: "sgrid" }, [...Array(6)].map(() => h("div", { class: "person" }, sk("40px", "40px", "round"), sk("90px", "14px")))));
const skBars = () => skWrap(h("div", { class: "panel bars" }, [...Array(5)].map((_, i) => h("div", { class: "bar" }, sk("70px", "13px"), sk(`${90 - i * 14}%`, "10px"), sk("30px", "13px")))));
const skCal = () => skWrap(h("div", { class: "cal-bar" }, sk("150px", "32px"), sk("180px", "26px"), sk("130px", "22px")),
  h("div", { class: "sk-calgrid" }, [...Array(35)].map(() => sk("100%", "100px", "flat"))));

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

// --------------------------------------------------------- leaderboard page
async function leaderboardPage() {
  const root = $("#app");
  paint(root, skTable(10));
  let data;
  try { data = await load("/leaderboard"); } catch (e) { return fail(root, T.err_lb, e); }
  footerStamp(data.generated_at);
  const PAGE = 50;
  let shown = PAGE, query = "", tier = "", sort = "rating", dir = -1;
  const search = h("input", { type: "search", placeholder: T.search_players, "aria-label": T.search_players });
  const select = h("select", { "aria-label": T.th_tier }, h("option", { value: "", text: T.all_tiers }),
    [...TIER_NAMES, "Unranked"].map((n) => h("option", { value: n, text: n })));
  const body = h("div");
  const strip = h("div", { class: "tierstrip" });
  paint(root, strip, h("div", { class: "tools row" }, search, select), body);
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
  const counts = {};
  for (const p of data.players) { const k = p.provisional ? "Unranked" : p.tier.split(" ")[0]; counts[k] = (counts[k] || 0) + 1; }
  strip.append(...[...TIER_NAMES].reverse().concat(["Unranked"]).filter((n) => counts[n]).map((n) => {
    const b = h("button", { type: "button", class: "tier-chip", "aria-pressed": "false" }, tierBadge(n, n === "Unranked"), h("span", { class: "n", text: counts[n] }));
    b.onclick = () => { tier = tier === n ? "" : n; select.value = tier; strip.querySelectorAll("button").forEach((x) => x.setAttribute("aria-pressed", "false")); if (tier) b.setAttribute("aria-pressed", "true"); shown = PAGE; draw(); };
    return b;
  }));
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
  paint(root, skArticle());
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
  paint(root, skArticle());
  let d;
  try { d = await load(`/tournaments/${encodeURIComponent(id)}`); }
  catch (e) { return fail(root, e.status === 404 ? T.no_tournament : T.err_tournament, e); }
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
    stageBlocks.length ? h("div", {}, h("h2", { text: T.match_list }), stageBlocks) : null,
    h("p", { class: "more" }, h("a", { href: `mappool.html?id=${encodeURIComponent(d.id)}`, text: T.pool_of + " →" })),
    AUTH.can_edit ? editPanel(d, () => tournamentPage()) : null);
}

// ---------------------------------------------------------------- stats page


// --------------------------------------------------------------- rules page
async function rulesPage() {
  addCircuitNav("rules");
  const root = $("#app"), C = CIRCUIT[LANG];
  paint(root, skArticle());
  let r;
  try { r = await load("/circuit/rules"); } catch (e) { return fail(root, T.err_rules, e); }
  const p = r.points, q = p.qualified, R = T.rules, w = T.round_words;
  const desc = (entry) => (typeof entry[1] === "function" ? entry[1](p) : entry[1]);
  const group = (title, items) => [title, items.map(([a, b, c]) => [a, b, c])];
  const groups = [
    group(PT[LANG].g_play, [
      [R.played[0], `+${fmt(p.played)}`, desc(R.played)],
      [R.qualified[0], `+${q.over_half} / +${q.quarter_to_half} / +${q.under_quarter}`, desc(R.qualified)],
      [R.first[0], `+${p.first_tournament}`, desc(R.first)],
      [R.format[0], `+${p.new_format}`, desc(R.format)],
      [R.month[0], `+${p.activity_month}`, desc(R.month)],
      [R.milestones[0], Object.entries(p.milestones).map(([n, v]) => T.n_tournaments(n, v)).join(", "), desc(R.milestones)],
    ]),
    group(PT[LANG].g_place, [[R.round[0], `${w.winner} +${p.round.winner}, ${w.final} +${p.round.final}, ${w.semifinal} +${p.round.semifinal}, ${w.quarterfinal} +${p.round.quarterfinal}`, desc(R.round)]]),
    group(PT[LANG].g_perf, [
      [R.mvp_match[0], `+${p.mvp_match}`, desc(R.mvp_match)], [R.mvp_stage[0], `+${p.mvp_stage}`, desc(R.mvp_stage)], [R.mvp_tournament[0], `+${p.mvp_tournament}`, desc(R.mvp_tournament)],
      [R.sweep[0], `+${p.clean_sweep}`, desc(R.sweep)], [R.top[0], `+${p.top_score}`, desc(R.top)],
      [R.seed[0], p.seed.map(([n, v]) => T.top_n(n, v)).join(", "), desc(R.seed)],
    ]),
    ...(p.minicup ? [group(PT[LANG].g_mini, [[R.minicup[0], `${w.winner} +${p.minicup.round.winner}, ${w.final} +${p.minicup.round.final}, ${w.semifinal} +${p.minicup.round.semifinal}, ${w.quarterfinal} +${p.minicup.round.quarterfinal} · +${p.minicup.match_win} ${PT[LANG].mini_per_match}`, desc(R.minicup)]])] : []),
    group(PT[LANG].g_staff, [[R.staff[0], `${fmt(p.role)} ${T.per_role}`, desc(R.staff)], [R.mapper[0], `+${p.mapper}`, desc(R.mapper)], [R.host[0], `+${p.host}`, desc(R.host)]]),
  ];
  const sec = (id, titlePath, ...kids) => h("section", { class: "art-sec", id }, tx(titlePath, "h2"), kids.flat());
  const ranges = h("div", { class: "panel scroll" }, h("table", {}, h("tbody", {}, r.categories.map((c) => h("tr", {},
    h("td", { text: c.label }), h("td", { class: "num muted", text: c.max ? `${T.ranges_players} ${fmt(c.min)}–${fmt(c.max)}` : `${T.ranges_players} ${fmt(c.min)}+` }))))));
  const table = h("div", { class: "panel scroll rules" }, h("table", {},
    h("thead", {}, h("tr", {}, h("th", { text: T.th_rule }), h("th", { text: T.th_pts }), h("th", { class: "hide-sm", text: T.th_means }))),
    groups.map(([title, rows]) => h("tbody", {}, h("tr", { class: "grp" }, h("th", { colspan: 3, text: title })),
      rows.map(([a, b, c]) => h("tr", {}, h("td", { text: a }), h("td", { class: "v", text: b }), h("td", { class: "hide-sm muted", text: c })))))));
  const toc = [["ranges", C.ranges[0]], ["points", C.points[0]], ["finals", C.finals[0]], ["eligibility", C.elig[0]]];
  seasonCard(r.season);
  paint(root, h("div", { class: "post-layout" },
    h("div", { class: "article" },
      sec("ranges", "C.ranges.0", tx("C.ranges.1", "p"), ranges),
      sec("points", "C.points.0", tx("C.points.1", "p", { class: "muted" }), table),
      sec("finals", "C.finals.0", tx("C.finals.1", "p")),
      sec("eligibility", "C.elig.0", h("ul", { class: "how" }, C.elig[1].map((_, i) => tx(`C.elig.1.${i}`, "li"))))),
    h("aside", { class: "facts panel toc-box" }, h("h3", { text: T.rules_toc }), h("nav", { class: "toc" }, toc.map(([id, text]) => h("a", { href: `#${id}`, text }))))));
}

// ------------------------------------------------------------ calendar page
function ymd(d) { return `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, "0")}-${String(d.getDate()).padStart(2, "0")}`; }

const dayNames = () => new Intl.DateTimeFormat(LANG === "ro" ? "ro-RO" : "en-GB", { weekday: "long", day: "numeric", month: "long" });
const until = (date) => { const a = new Date(); a.setHours(0, 0, 0, 0); const b = new Date(date); b.setHours(0, 0, 0, 0); return T.in_days(Math.round((b - a) / 86400000)); };

// one match of the schedule or of the results, in a row
function matchRow(m, withDate = false) {
  const clock = new Intl.DateTimeFormat(LANG === "ro" ? "ro-RO" : "en-GB", { hour: "2-digit", minute: "2-digit" });
  const stream = isHttps(m.stream) ? h("a", { class: "match", href: m.stream, target: "_blank", rel: "noopener" }, T.watch, external()) : null;
  const url = safeUrl(m.url);
  const score = m.result ? h("b", { class: "mscore", text: `${m.points1 ?? "–"} : ${m.points2 ?? "–"}` }) : h("span", { class: "mvs", text: "vs" });
  return h("div", { class: "mrow" + (m.mini ? " mini" : "") },
    h("div", { class: "mtime" }, withDate ? h("span", { class: "mdate", text: new Intl.DateTimeFormat(LANG === "ro" ? "ro-RO" : "en-GB", { day: "numeric", month: "short" }).format(m.at).replace(".", "") }) : null,
      h("span", { text: m.has_time === false ? T.tba : clock.format(m.at) })),
    h("div", { class: "mmain" },
      h("div", { class: "mteams" }, h("span", { text: m.team1 || "TBD" }), score, h("span", { text: m.team2 || "TBD" })),
      h("div", { class: "msub muted" }, tournamentLink({ id: m.tournament_id, name: m.tournament }), m.stage ? ` · ${stageName(m.stage)}` : "", stream ? [" · ", stream] : null,
        url ? [" · ", h("a", { class: "match", href: url, target: "_blank", rel: "noopener" }, T.match, external())] : null)),
    m.mini ? h("span", { class: "minitag", text: T.mini_tag_big }) : null);
}

// the loud block for the next Mini Cup
function miniBanner(cup) {
  const dt = new Date(cup.date);
  return h("section", { class: "cup-banner" },
    h("div", { class: "cb-main" },
      h("div", { class: "cb-kicker", text: T.next_minicup }),
      h("h2", { text: cup.name }),
      h("p", { text: `${dayNames().format(dt)} · ${until(dt)}` }),
      h("p", { class: "cb-sub", text: T.mini_stages_one_day })),
    h("div", { class: "cb-actions" }, h("a", { class: "btn", href: "minicups.html", text: T.mini_about }), h("a", { class: "btn", href: `tournament.html?id=${encodeURIComponent(cup.id)}`, text: T.th_tournament })));
}

async function calendarPage() {
  addCircuitNav("calendar");
  const root = $("#app");
  paint(root, skCal());
  let tl, sc, rules = null;
  try { [tl, sc, rules] = await Promise.all([load("/tournaments"), load("/schedule").catch(() => ({ upcoming: [], results: [] })), load("/circuit/rules").catch(() => null)]); } catch (e) { return fail(root, T.err_tournaments, e); }
  footerStamp(tl.generated_at);

  const decorate = (m, result) => ({ ...m, result, at: new Date(m.when), mini: isMini({ name: m.tournament, series: m.series }) });
  const matches = [...sc.upcoming.filter((m) => !m.played).map((m) => decorate(m, false)), ...sc.results.map((m) => decorate(m, true))]
    .filter((m) => !isNaN(m.at)).sort((a, b) => a.at - b.at);
  const byDay = new Map(), cupDays = new Map();
  for (const m of matches) { const k = ymd(m.at); if (!byDay.has(k)) byDay.set(k, []); byDay.get(k).push(m); }
  const cups = tl.tournaments.filter((x) => isMini(x) && x.status !== "cancelled" && x.date && !isNaN(new Date(x.date)));
  for (const c of cups) cupDays.set(ymd(new Date(c.date)), c);
  for (const m of matches) if (m.mini && !cupDays.has(ymd(m.at))) cupDays.set(ymd(m.at), { id: m.tournament_id, name: m.tournament, date: m.when });
  const todayKey = ymd(new Date());
  const nextCup = cups.filter((c) => (c.status === "registration" || c.status === "ongoing") && ymd(new Date(c.date)) >= todayKey).sort((a, b) => String(a.date).localeCompare(String(b.date)))[0];

  let year, month, miniOnly = false, upShown = 8, doneShown = 10;
  { const t = new Date(); year = t.getFullYear(); month = t.getMonth(); }

  const fmtMonth = new Intl.DateTimeFormat(LANG === "ro" ? "ro-RO" : "en-GB", { month: "long", year: "numeric" });
  const weekdays = [...Array(7)].map((_, i) => new Intl.DateTimeFormat(LANG === "ro" ? "ro-RO" : "en-GB", { weekday: "short" }).format(new Date(2024, 0, 1 + i)).replace(".", ""));
  const title = h("h2", { class: "cal-title" });
  const prev = h("button", { class: "btn small", type: "button", "aria-label": "‹", text: "‹" });
  const next = h("button", { class: "btn small", type: "button", "aria-label": "›", text: "›" });
  const now = h("button", { class: "btn small", type: "button", text: T.today });
  const mini = h("input", { type: "checkbox" });
  const grid = h("div"), upBox = h("div"), doneBox = h("div");
  paint(root, nextCup ? miniBanner(nextCup) : null,
    h("div", { class: "cal-bar" }, h("div", { class: "cal-nav" }, prev, now, next), title, h("label", { class: "check" }, mini, T.mini_only)), grid, h("p", { class: "note", text: T.tz_note }),
    h("h2", { text: T.upcoming_matches }), upBox, h("h2", { text: T.finished_matches }), doneBox);

  const inSeason = (k) => rules && k >= rules.season.start && k <= rules.season.end;
  const visible = (k) => (byDay.get(k) || []).filter((m) => !miniOnly || m.mini);

  function openDay(k, opener) {
    const [y, mo, d] = k.split("-").map(Number), rows = visible(k), cup = cupDays.get(k);
    openModal({ kicker: T.matches_of_the_day, title: dayNames().format(new Date(y, mo - 1, d)), wide: true, opener,
      chips: [cup ? h("span", { class: "chip hot", text: `${T.mini_tag_big} · ${cup.name}` }) : null, h("span", { class: "chip", text: T.n_matches(rows.length) })],
      body: rows.length ? h("div", { class: "daymatches" }, rows.map((m) => matchRow(m, true))) : h("p", { class: "muted", text: T.no_matches_day }) });
  }

  function draw() {
    title.textContent = fmtMonth.format(new Date(year, month, 1));
    const first = new Date(year, month, 1), lead = (first.getDay() + 6) % 7, days = new Date(year, month + 1, 0).getDate();
    const cells = [];
    for (let i = 0; i < lead; i++) cells.push(h("div", { class: "day pad" }));
    for (let n = 1; n <= days; n++) {
      const k = ymd(new Date(year, month, n)), here = visible(k), cup = cupDays.get(k), clickable = here.length || cup;
      const cls = "day" + (k === todayKey ? " today" : "") + (inSeason(k) ? " season" : "") + (cup ? " cup" : "") + (here.length ? " has" : "") + (clickable ? "" : " empty-day");
      const cell = h(clickable ? "button" : "div", { class: cls, type: clickable ? "button" : null, "aria-label": clickable ? `${n} · ${T.n_matches(here.length)}` : null },
        h("span", { class: "dn", text: n }),
        cup ? h("span", { class: "cup-mark", text: T.mini_tag_big }) : null,
        here.length ? h("span", { class: "mcount", text: T.n_matches(here.length) }) : null);
      if (clickable) cell.addEventListener("click", (e) => openDay(k, e.currentTarget));
      cells.push(cell);
    }
    paint(grid, h("div", { class: "cal-grid" }, weekdays.map((w) => h("div", { class: "wd", text: w })), cells),
      rules ? h("p", { class: "note", text: `${T.season(rules.season.name)}: ${shortDate(rules.season.start)} – ${shortDate(rules.season.end, true)}` }) : null);
  }
  const more = (shown, total, bump) => (total > shown ? h("button", { class: "btn more-btn", type: "button", text: `${T.show_more} (${total - shown})`, onclick: bump }) : null);
  function drawLists() {
    const from = new Date(); from.setHours(0, 0, 0, 0);
    const up = matches.filter((m) => !m.result && m.at >= from && (!miniOnly || m.mini));
    const done = matches.filter((m) => m.result && (!miniOnly || m.mini)).reverse();
    const block = (rows, shown, empty) => (rows.length ? h("div", { class: "panel" }, rows.slice(0, shown).map((m) => matchRow(m, true))) : h("div", { class: "panel empty", text: empty }));
    paint(upBox, block(up, upShown, T.no_matches_soon), more(upShown, up.length, () => { upShown += 10; drawLists(); }));
    paint(doneBox, block(done, doneShown, T.no_results_yet), more(doneShown, done.length, () => { doneShown += 15; drawLists(); }));
  }
  const shift = (n) => { const t = new Date(year, month + n, 1); year = t.getFullYear(); month = t.getMonth(); draw(); };
  prev.onclick = () => shift(-1); next.onclick = () => shift(1);
  now.onclick = () => { const t = new Date(); year = t.getFullYear(); month = t.getMonth(); draw(); };
  mini.onchange = () => { miniOnly = mini.checked; upShown = 8; doneShown = 10; draw(); drawLists(); };
  draw(); drawLists();
}

// ---------------------------------------------------------- mini cups page
// written like the forum post of a tournament
async function minicupsPage() {
  addCircuitNav("minicups");
  const root = $("#app"), K = CIRCUIT[LANG].cup;
  const sec = (id, hPath, ...kids) => h("section", { class: "art-sec", id }, tx(hPath, "h2"), kids.flat());
  const upBox = h("div"), pastBox = h("div");
  const discord = isHttps(CFG.discord) ? h("a", { class: "btn primary", href: CFG.discord, target: "_blank", rel: "noopener" }, T.btn_discord, external()) : null;
  const stagesRow = h("ol", { class: "stages" }, K.stages.map((_, i) => h("li", {}, tx(`C.cup.stages.${i}`, "b"), h("span", { class: "muted", text: T.tba }))));
  const facts = h("aside", { class: "facts panel" }, h("h3", { text: T.mini_facts_h }), h("dl", {}, K.facts.flatMap(([k, v], i) => [tx(`C.cup.facts.${i}.0`, "dt"), tx(`C.cup.facts.${i}.1`, "dd")])),
    h("div", { class: "side-links" }, h("a", { class: "btn small", href: "calendar.html", text: T.nav_calendar }), h("a", { class: "btn small", href: "rules.html", text: T.nav_rules })));
  paint(root,
    h("div", { class: "post-layout" },
      h("div", { class: "article" },
        tx("C.cup.intro", "p", { class: "lead" }),
        sec("format", "C.cup.format_h", h("ul", { class: "how" }, K.format.map((_, i) => tx(`C.cup.format.${i}`, "li")))),
        sec("points", "C.cup.points_h", tx("C.cup.points", "p")),
        sec("stream", "C.cup.stream_h", tx("C.cup.stream", "p")),
        sec("schedule", "C.cup.sched_h", tx("C.cup.sched", "p"), stagesRow),
        sec("help", "C.cup.help_h", tx("C.cup.help", "p"), discord ? h("p", {}, discord) : null),
        h("section", { class: "art-sec" }, h("h2", { text: T.upcoming }), upBox),
        h("section", { class: "art-sec" }, h("h2", { text: T.past }), pastBox)),
      facts));
  paint(upBox, skRows(3)); paint(pastBox, skRows(3));
  let d;
  try { d = await load("/tournaments"); } catch (e) { fail(upBox, T.err_tournaments, e); pastBox.replaceChildren(); return; }
  footerStamp(d.generated_at);
  const all = d.tournaments.filter(isMini);
  const up = all.filter((x) => x.status === "registration" || x.status === "ongoing").sort((a, b) => String(a.date || "9999").localeCompare(String(b.date || "9999")));
  const past = all.filter((x) => x.status === "finished").sort((a, b) => String(b.date || "").localeCompare(String(a.date || "")));
  paint(upBox, up.length ? calendarList(up, CIRCUIT[LANG]) : h("div", { class: "panel empty", text: T.mini_upcoming_none }));
  paint(pastBox, past.length ? h("div", { class: "panel scroll" }, h("table", {},
    h("thead", {}, h("tr", {}, h("th", { text: T.th_tournament }), h("th", { class: "hide-sm", text: T.th_date }), h("th", { class: "num", text: T.th_winner }))),
    h("tbody", {}, past.slice(0, 24).map((x) => h("tr", {}, h("td", {}, tournamentLink(x)), h("td", { class: "hide-sm muted", text: day(x.date) }), h("td", { class: "num", text: x.winner || "–" })))))) : h("div", { class: "panel empty", text: T.no_mini }));
}

// ---------------------------------------------------------- tournaments page
async function tournamentsPage() {
  const root = $("#app");
  paint(root, skTable(10));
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


// ------------------------------------------------------------------ helpers
const isHttps = (u) => typeof u === "string" && u.startsWith("https://");
function communityLinks() {
  const out = [];
  if (isHttps(CFG.discord)) out.push({ label: T.btn_discord, url: CFG.discord, primary: true });
  if (isHttps(CFG.youtube)) out.push({ label: T.btn_youtube, url: CFG.youtube });
  for (const l of CFG.links || []) if (isHttps(l.url)) out.push({ label: (l.label && (l.label[LANG] || l.label.en)) || l.url, url: l.url });
  return out;
}
const smallFail = (box, err) => fail(box, LANG === "ro" ? "Nu am putut încărca această secțiune." : "Could not load this section.", err);
const section = (...children) => h("section", { class: "block reveal" }, h("div", { class: "wrap" }, children));
const when = (iso) => (iso ? shortDate(day(iso), true) : "");
function seasonInfo(season) {
  const DAY = 86400000, start = Date.parse(season.start + "T00:00:00Z"), end = Date.parse(season.end + "T23:59:59Z"), now = Date.now();
  const total = Math.round((end - start) / DAY);
  if (now < start) return { status: T.starts_in(Math.ceil((start - now) / DAY)), pct: 0, started: false };
  if (now > end) return { status: T.ended, pct: 100, started: true };
  const n = Math.floor((now - start) / DAY) + 1;
  return { status: T.day_of(n, total), pct: Math.round((n / total) * 100), started: true };
}

// the four best players of every rank range: the places in the final
function topFour(data) {
  const cols = data.categories.map((c) => {
    const best = Math.max(1, ...c.players.map((p) => p.points));
    return h("div", { class: "panel mini" },
      h("div", { class: "mini-h", text: c.label }),
      c.players.length
        ? c.players.slice(0, 4).map((p) => h("div", { class: "mini-r", style: `--w:${Math.round((p.points / best) * 100)}%` }, h("span", { class: "n", text: p.place }), playerLink(p.osu_id, p.name, false), h("span", { class: "pts", text: fmt(p.points) })))
        : h("div", { class: "mini-e muted", text: "–" }));
  });
  return h("div", { class: "minis" }, cols);
}

// ---------------------------------------------------------------- news
function newsForm(post, done) {
  const title = h("input", { type: "text", maxlength: 120, value: post ? post.title : "", "aria-label": T.post_title, placeholder: T.post_title });
  const body = h("textarea", { rows: 6, maxlength: 4000, "aria-label": T.post_body, placeholder: T.post_body }); body.value = post ? post.body : "";
  const pin = h("input", { type: "checkbox" }); pin.checked = !!(post && post.pinned);
  const save = h("button", { class: "btn primary small", type: "submit", text: T.publish });
  const cancel = h("button", { class: "btn small", type: "button", text: T.cancel, onclick: () => done(false) });
  const msg = h("span", { class: "formmsg" });
  const form = h("form", { class: "panel formbox" }, title, body, h("label", { class: "check" }, pin, T.post_pin), h("div", { class: "formrow" }, save, cancel, msg));
  form.onsubmit = async (e) => {
    e.preventDefault(); save.disabled = true; msg.textContent = T.saving;
    try {
      const payload = { title: title.value, body: body.value, pinned: pin.checked };
      if (post) await send("PUT", `/admin/news/${post.id}`, payload); else await send("POST", "/admin/news", payload);
      toast(T.saved_ok); done(true);
    } catch (err) { msg.textContent = `${T.save_failed}: ${err.message}`; save.disabled = false; }
  };
  return form;
}

// -------------------------------------------------------------- news popup
let modalOpener = null;
function linkify(text) {
  const out = [], re = /https?:\/\/[^\s<>"')]+/g;
  let last = 0, m;
  while ((m = re.exec(text))) {
    if (m.index > last) out.push(text.slice(last, m.index));
    const url = m[0].replace(/[.,;:!?]+$/, "");
    out.push(h("a", { href: url, target: "_blank", rel: "noopener noreferrer", text: url }));
    last = m.index + url.length; re.lastIndex = last;
  }
  if (last < text.length) out.push(text.slice(last));
  return out;
}
function closePost() {
  const m = document.getElementById("post-modal");
  if (m) m.remove();
  document.body.classList.remove("modal-open");
  if (location.hash.startsWith("#post-")) history.replaceState(null, "", location.pathname + location.search);
  if (modalOpener && modalOpener.focus) modalOpener.focus();
  modalOpener = null;
}
function openModal({ kicker, title, chips, body, hash, opener, wide }) {
  closePost();
  modalOpener = opener || document.activeElement;
  const close = h("button", { class: "modal-x", type: "button", "aria-label": T.close, text: "×", onclick: closePost });
  const box = h("div", { class: "modal" + (wide ? " wide" : ""), role: "dialog", "aria-modal": "true", "aria-labelledby": "post-modal-title" },
    h("div", { class: "modal-top" }, h("span", { text: kicker }), close),
    h("div", { class: "modal-body" },
      h("h2", { id: "post-modal-title", text: title }), chips ? h("div", { class: "chips" }, chips) : null, h("hr"), body));
  const back = h("div", { id: "post-modal", class: "modal-back" }, box);
  back.addEventListener("mousedown", (e) => { if (e.target === back) closePost(); });
  document.body.append(back);
  document.body.classList.add("modal-open");
  if (hash) history.replaceState(null, "", hash);
  close.focus();
}
function openPost(p, opener) {
  const paras = String(p.body).split(/\n{1,}/).filter((x) => x.trim());
  openModal({ kicker: T.news_from_staff, title: p.title, opener, hash: `#post-${p.id}`,
    chips: [p.pinned ? h("span", { class: "chip hot", text: T.pinned }) : null,
      h("span", { class: "chip", text: `${T.posted_by(p.author)} · ${ago(p.created_at)}` }), p.updated_at ? h("span", { class: "chip", text: T.edited }) : null],
    body: paras.map((t) => h("p", {}, linkify(t))) });
}
document.addEventListener("keydown", (e) => {
  if (e.key === "Escape") closePost();
  if (e.key === "Tab") {
    const m = document.querySelector("#post-modal .modal");
    if (!m) return;
    const f = [...m.querySelectorAll("a,button")]; if (!f.length) return;
    const first = f[0], last = f[f.length - 1];
    if (e.shiftKey && document.activeElement === first) { e.preventDefault(); last.focus(); }
    else if (!e.shiftKey && document.activeElement === last) { e.preventDefault(); first.focus(); }
  }
});

async function newsSection(box, limit, withActions = true) {
  await authReady;
  let data;
  try { data = await load("/news"); } catch (e) { return smallFail(box, e); }
  const items = data.news.slice(0, limit || 100);
  const draw = () => load("/news").then((d) => { data = d; render(); });
  function render() {
    const posts = data.news.slice(0, limit || 100);
    const bar = AUTH.can_edit && withActions ? h("div", { class: "newsbar" }, h("button", { class: "btn small", type: "button", text: "+ " + T.new_post, onclick: () => {
      const f = newsForm(null, (ok) => (ok ? draw() : render())); list.prepend(f); f.querySelector("input").focus();
    } })) : null;
    const list = h("div", { class: "news" });
    posts.forEach((p) => list.append(newsCard(p)));
    if (!posts.length) list.append(h("div", { class: "panel empty", text: T.no_news }));
    paint(box, bar, list);
    const hit = location.hash.startsWith("#post-") ? data.news.find((x) => `#post-${x.id}` === location.hash) : null;
    if (hit && !document.getElementById("post-modal")) openPost(hit);
    function newsCard(p) {
      const text = p.body.length > 260 ? p.body.slice(0, 260).replace(/\s+\S*$/, "") + "…" : p.body;
      const card = h("article", { class: "panel post", id: `post-${p.id}` },
        h("div", { class: "post-meta" }, p.pinned ? h("span", { class: "tag", text: T.pinned }) : null,
          h("span", { class: "muted", text: `${T.posted_by(p.author)} · ${when(p.created_at)}${p.updated_at ? " · " + T.edited : ""}` })),
        h("h3", {}, h("button", { class: "linkbtn", type: "button", text: p.title, onclick: (e) => openPost(p, e.currentTarget) })), h("p", { class: "post-body", text: text }),
        h("button", { class: "readmore linkbtn", type: "button", text: T.read_post + " ›", onclick: (e) => openPost(p, e.currentTarget) }));
      if (AUTH.can_edit && withActions) {
        card.append(h("div", { class: "post-actions" },
          h("button", { class: "btn small", type: "button", text: T.edit, onclick: () => card.replaceWith(newsForm(p, (ok) => (ok ? draw() : render()))) }),
          h("button", { class: "btn small danger", type: "button", text: T.delete, onclick: async () => {
            if (!confirm(T.confirm_delete)) return;
            try { await send("DELETE", `/admin/news/${p.id}`); toast(T.saved_ok); draw(); } catch (err) { toast(`${T.save_failed}: ${err.message}`, true); }
          } })));
      }
      return card;
    }
  }
  render();
}

async function newsPage() {
  const box = h("div", {}, skCards(3)); paint($("#app"), box);
  await newsSection(box, 0);
}

// ---------------------------------------------------------------- home page
function ago(iso) {
  const days = Math.floor((Date.now() - Date.parse(iso)) / 86400000);
  const ro = LANG === "ro";
  if (!(days >= 0)) return when(iso);
  if (days === 0) return T.ago_today;
  if (days === 1) return ro ? "ieri" : "yesterday";
  if (days < 14) return ro ? `acum ${days} zile` : `${days} days ago`;
  if (days < 60) { const w = Math.round(days / 7); return ro ? `acum ${w} săptămâni` : `${w} weeks ago`; }
  const m = Math.round(days / 30);
  return ro ? (m === 1 ? "acum o lună" : `acum ${m} luni`) : (m === 1 ? "1 month ago" : `${m} months ago`);
}

async function newsHome(box) {
  await authReady;
  let d;
  try { d = await load("/news"); } catch (e) { return smallFail(box, e); }
  const posts = d.news;
  if (!posts.length) return paint(box, h("div", { class: "panel empty", text: T.no_news }));
  const chip = (text, cls) => h("span", { class: "chip " + (cls || ""), text });
  const [first, ...rest] = posts;
  const excerpt = first.body.length > 240 ? first.body.slice(0, 240).replace(/\s+\S*$/, "") + "…" : first.body;
  const feature = h("button", { class: "panel feat-post", type: "button", onclick: (e) => openPost(first, e.currentTarget) },
    h("div", { class: "chips" }, chip(first.pinned ? T.pinned : T.latest, "hot"), chip(ago(first.created_at))),
    h("h3", { text: first.title }), h("p", { text: excerpt }), h("span", { class: "readmore", text: T.read_post + " ›" }));
  const small = rest.slice(0, 2).map((p) => h("button", { class: "panel mini-post", type: "button", onclick: (e) => openPost(p, e.currentTarget) },
    h("b", { text: p.title }), h("div", { class: "chips" }, p.pinned ? chip(T.pinned, "hot") : null, chip(ago(p.created_at)))));
  paint(box, feature, small.length ? h("div", { class: "mini-posts" }, small) : null,
    AUTH.can_edit ? h("p", { class: "more" }, h("a", { href: "news.html", text: T.manage_posts + " →" })) : null);
  const hit = location.hash.startsWith("#post-") ? posts.find((x) => `#post-${x.id}` === location.hash) : null;
  if (hit) openPost(hit);
}

const seasonLive = (season) => Date.now() >= Date.parse(season.start + "T00:00:00+02:00");

function countdown(season, tick = true) {
  const L = CD[LANG], name = T.season(season.name);
  const start = Date.parse(season.start + "T00:00:00+02:00"), end = Date.parse(season.end + "T23:59:59+03:00");
  const now = Date.now(), DAY = 86400000;
  if (now >= start && now <= end) {
    const n = Math.floor((now - start) / DAY) + 1, total = Math.round((end - start) / DAY);
    return h("div", { class: "countdown live" }, h("div", { class: "cd-label", text: `${name} · ${LANG === "ro" ? "în desfășurare" : "live"}` }),
      h("div", { class: "cd-day" }, h("b", { text: n }), h("span", { text: `/ ${total}` })), h("div", { class: "cd-left muted", text: L.left(Math.max(0, Math.ceil((end - now) / DAY))) }));
  }
  if (now > end) return h("div", { class: "countdown" }, h("div", { class: "cd-label", text: L.ended(name) }));
  const cells = ["d", "h", "m", "s"].map((k) => ({ k, v: h("b", { text: "00" }) }));
  const box = h("div", { class: "countdown" }, h("div", { class: "cd-label", text: L.starts(name) }),
    h("div", { class: "cd-row" }, cells.map(({ k, v }) => h("div", { class: "cd" }, v, h("span", { text: L[k] })))));
  const update = () => {
    let left = Math.max(0, start - Date.now());
    if (left === 0 && tick) return location.reload();
    const parts = [Math.floor(left / DAY), Math.floor(left / 3600000) % 24, Math.floor(left / 60000) % 60, Math.floor(left / 1000) % 60];
    cells.forEach(({ v }, i) => { v.textContent = String(parts[i]).padStart(2, "0"); });
  };
  update();
  if (tick) { const id = setInterval(() => (box.isConnected ? update() : clearInterval(id)), 1000); }
  return box;
}

// the season as a bar, one segment per month, filled up to today
function seasonTimeline(season) {
  const A = Date.parse(season.start + "T00:00:00Z"), B = Date.parse(season.end + "T23:59:59Z"), DAY = 86400000;
  const fmt = new Intl.DateTimeFormat(LANG === "ro" ? "ro-RO" : "en-GB", { month: "short", timeZone: "UTC" });
  const segs = [];
  for (let t = A; t < B;) {
    const d = new Date(t), next = Math.min(Date.UTC(d.getUTCFullYear(), d.getUTCMonth() + 1, 1), B);
    segs.push({ label: fmt.format(d).replace(".", ""), w: ((next - t) / (B - A)) * 100 });
    t = next;
  }
  const pct = Math.max(0, Math.min(100, ((Date.now() - A) / (B - A)) * 100));
  return h("div", { class: "timeline", role: "img", "aria-label": T.season(season.name) },
    h("div", { class: "tl-track" }, h("i", { class: "tl-fill", style: `width:${pct}%` }), segs.map((s) => h("span", { class: "tl-seg", style: `width:${s.w}%` }))),
    h("div", { class: "tl-labels" }, segs.map((s) => h("span", { style: `width:${s.w}%`, text: s.label }))));
}

async function homePage() {
  const app = $("#app");
  const buttons = communityLinks();
  const hero = h("section", { class: "hero" },
    h("div", { class: "hero-in" },
      h("img", { class: "hero-logo", src: "assets/icon.png", alt: "", width: 104, height: 104 }),
      tx("T.hero_title", "h1"),
      tx("T.hero_sub", "p", { class: "hero-sub" }),
      h("div", { class: "hero-actions" },
        buttons.map((b) => h("a", { class: "btn big" + (b.primary ? " primary" : ""), href: b.url, target: "_blank", rel: "noopener" }, b.label, external())),
        h("a", { class: "btn big ghost", href: "circuit.html", text: T.btn_circuit }))),
    h("a", { class: "scroll-hint", href: "#news" }, h("span", { text: T.hero_scroll }), icon("M6 9l6 6 6-6")));

  const newsBox = h("div"), spBody = h("div"), topBox = h("div"), matchBox = h("div"), tourBox = h("div"), tilesBox = h("div"), staffBox = h("div");
  newsBox.append(skNews()); spBody.append(skSpot()); topBox.append(skRows(5)); matchBox.append(skRows(5)); tourBox.append(skRows(6)); tilesBox.append(skTiles()); staffBox.append(skStaff());

  const newsSec = h("section", { class: "block reveal", id: "news" }, h("div", { class: "wrap" },
    h("div", { class: "sec-head" }, h("div", {}, tx("T.news_h", "h2", { class: "bar" }), tx("T.news_sub", "p", { class: "muted" })), h("a", { class: "more-link", href: "news.html", text: T.all_news + " →" })), newsBox));

  const preBox = h("div", {}, skRows(3));
  const spotlight = h("section", { class: "spotlight reveal" }, h("div", { class: "wrap" }, spBody));

  const features = h("section", { class: "block reveal" }, h("div", { class: "wrap" },
    tx("T.feat_h", "h2"),
    h("div", { class: "notes" }, [["leaderboard", "n1"], ["tournaments", "n2"], ["mappools", "n3"], ["stats", "n4"], ["docs", "n5"]].map(([k, c]) => h("div", { class: "note " + c }, tx(`T.feat.${k}.0`, "b"), tx(`T.feat.${k}.1`, "span"))))));

  const duo = section(h("div", { class: "cols" },
    h("div", {}, h("h2", { text: T.home_top }), topBox, h("p", { class: "more" }, h("a", { href: "leaderboard.html", text: T.all_leaderboard + " →" }))),
    h("div", {}, h("h2", { text: T.recent_matches }), matchBox)));
  const tourSec = section(h("h2", { text: T.home_latest }), tilesBox, tourBox, h("p", { class: "more" }, h("a", { href: "tournaments.html", text: T.all_tournaments + " →" })));
  const staffSec = section(h("div", { class: "sec-head" }, h("h2", { text: T.staff_h }), h("a", { class: "more-link", href: "about.html", text: T.all_staff + " →" })), staffBox);

  paint(app, hero, newsSec, spotlight, features, duo, tourSec, staffSec);
  reveal();

  // every section loads on its own: one failing never takes the page down
  newsHome(newsBox);
  Promise.all([load("/circuit/rules"), load("/circuit")]).then(([rules, d]) => {
    const live = seasonLive(rules.season), any = live && d.categories.some((c) => c.players.length);
    paint(spBody,
      h("div", { class: "sp-head" },
        h("div", { class: "sp-title" }, h("span", { class: "flagbar", "aria-hidden": "true" }, h("i"), h("i"), h("i")), tx("T.circuit_banner", "h2"), tx("T.circuit_banner_sub", "p", { class: "muted" })),
        countdown(rules.season)),
      seasonTimeline(rules.season),
      any ? [h("h3", { text: T.final_spots }), topFour(d)] : h("div", { class: "pre" }, h("h3", { text: T.pre_h }), h("p", { class: "muted", text: T.pre_text }), preBox),
      h("div", { class: "banner-actions" }, h("a", { class: "btn primary", href: "circuit.html", text: T.circuit_more }), h("a", { class: "btn", href: "standings.html", text: T.open_standings }), h("a", { class: "btn", href: "rules.html", text: T.open_rules })));
  }).catch((e) => smallFail(spBody, e));
  load("/tournaments").then((d) => {
    const up = d.tournaments.filter((x) => x.status === "registration" || x.status === "ongoing").sort((a, b) => String(a.date || "9999").localeCompare(String(b.date || "9999")));
    const minis = up.filter(isMini).slice(0, 1), rest = up.filter((x) => !isMini(x)).slice(0, 3);
    paint(preBox, calendarList(minis.concat(rest), CIRCUIT[LANG]));
  }).catch((e) => smallFail(preBox, e));
  load("/leaderboard").then((lb) => paint(topBox, h("div", { class: "panel scroll" }, h("table", {}, h("tbody", {}, lb.players.slice(0, 5).map((p) => h("tr", {},
    h("td", { class: "place", text: p.place }), h("td", {}, playerLink(p.osu_id, p.name)), h("td", { class: "hide-sm" }, tierBadge(p.tier, p.provisional)), h("td", { class: "num pts", text: fmtInt(p.rating) })))))))).catch((e) => smallFail(topBox, e));
  load("/stats").then((st) => {
    const t = st.totals;
    paint(tilesBox, h("div", { class: "tiles" }, tile(fmtInt(t.tournaments), T.t_tournaments), tile(fmtInt(t.matches), T.t_matches), tile(fmtInt(t.maps), T.t_maps), tile(fmtInt(t.players), T.t_players)));
    paint(matchBox, st.recent_matches.length ? h("div", { class: "panel" }, st.recent_matches.map((m) => {
      const url = safeUrl(m.url);
      return h("div", { class: "rm" },
        h("div", { class: "rm-teams" }, h("span", { text: m.team_a }), h("b", { text: `${m.points_a ?? "–"} : ${m.points_b ?? "–"}` }), h("span", { text: m.team_b })),
        h("div", { class: "rm-sub muted" }, h("a", { href: `tournament.html?id=${encodeURIComponent(m.tournament_id)}`, text: m.tournament }), ` · ${m.stage ? stageName(m.stage) + " · " : ""}${when(m.played_at)}`,
          url ? h("a", { class: "match", href: url, target: "_blank", rel: "noopener" }, T.match, external()) : null));
    })) : h("div", { class: "panel empty", text: T.no_matches }));
  }).catch((e) => { smallFail(tilesBox, e); smallFail(matchBox, e); });
  load("/tournaments").then((d) => paint(tourBox, h("div", { class: "panel scroll" }, h("table", {}, h("tbody", {}, d.tournaments.slice(0, 6).map((x) => h("tr", {},
    h("td", {}, tournamentLink(x), statusTag(x.status)), h("td", { class: "hide-sm muted", text: day(x.date) }), h("td", { class: "num", text: x.winner || "–" })))))))).catch((e) => smallFail(tourBox, e));
  load("/staff").then((d) => paint(staffBox, staffGrid(d, true))).catch((e) => { smallFail(staffBox, e); });
}

function staffGrid(d, compact) {
  if (!d.groups.length) return h("div", { class: "panel empty", text: T.no_staff });
  return h("div", { class: "staff" }, d.groups.map((g) => h("div", { class: "sgroup" },
    h("h3", { text: g.role }),
    h("div", { class: "sgrid" }, g.people.slice(0, compact ? 8 : 200).map((p) => {
      const img = p.osu_id ? avatar(p.osu_id) : isHttps(p.avatar) ? p.avatar : null;
      const inner = [img ? h("img", { src: img, alt: "", width: 40, height: 40, loading: "lazy" }) : h("span", { class: "noimg" }), h("span", { class: "sn" }, h("b", { text: p.name }), p.osu_name ? h("span", { class: "muted", text: p.osu_name }) : null)];
      return p.osu_id ? h("a", { class: "person", href: `https://osu.ppy.sh/users/${encodeURIComponent(p.osu_id)}`, target: "_blank", rel: "noopener", title: T.osu_profile }, inner) : h("div", { class: "person" }, inner);
    })))));
}

// ------------------------------------------------------------ circuit hub
// the secondary menu of the circuit pages
const isMini = (x) => /mini\s*-?\s*cup/i.test(`${x.name} ${x.series || ""}`);
function circuitNav(active) {
  return h("nav", { class: "subnav", "aria-label": T.nav_circuit }, [["circuit", "circuit.html", T.hub_overview], ["standings", "standings.html", T.nav_standings], ["rules", "rules.html", T.nav_rules], ["calendar", "calendar.html", T.nav_calendar], ["minicups", "minicups.html", T.nav_minicups]]
    .map(([k, href, text]) => h("a", { href, text, "aria-current": k === active ? "page" : null })));
}
const addCircuitNav = (active) => { const w = document.querySelector("main .wrap"); if (w) w.prepend(circuitNav(active)); };

function pointsTable(p) {
  const L = PT[LANG], v = (n) => "+" + String(n).replace(/\.0+$/, "");
  const groups = [
    [L.g_play, [
      [L.played, v(p.played)],
      [`${L.qualified} ${L.qual}`, [p.qualified.over_half, p.qualified.quarter_to_half, p.qualified.under_quarter].map(v).join(" / ")],
      [L.first, v(p.first_tournament)], [L.format, v(p.new_format)], [L.month, v(p.activity_month)],
      [L.milestone(Object.keys(p.milestones).join(" / ") + " " + L.tournaments), Object.values(p.milestones).map(v).join(" / ")],
    ]],
    [L.g_place, [[L.winner, v(p.round.winner)], [L.final, v(p.round.final)], [L.semifinal, v(p.round.semifinal)], [L.quarterfinal, v(p.round.quarterfinal)]]],
    [L.g_perf, [
      [L.mvp_match(p.mvp_match_min_maps), v(p.mvp_match)], [L.mvp_stage(p.mvp_stage_min_maps), v(p.mvp_stage)], [L.mvp_tournament(p.mvp_tournament_min_maps), v(p.mvp_tournament)],
      [L.sweep(p.clean_sweep_min_maps), v(p.clean_sweep)], [L.top_score, v(p.top_score)],
      [L.seed(p.seed_min_players), p.seed.map(([n, pts]) => `${L.seed_row(n)} ${v(pts)}`).join(" · ")],
    ]],
    ...(p.minicup ? [[L.g_mini, [[L.winner, v(p.minicup.round.winner)], [L.final, v(p.minicup.round.final)], [L.semifinal, v(p.minicup.round.semifinal)], [L.quarterfinal, v(p.minicup.round.quarterfinal)], [L.mini_match, v(p.minicup.match_win)]]]] : []),
    [L.g_staff, [[L.role, v(p.role)], [L.role_more, "×" + p.role_decay], [L.mapper, v(p.mapper)], [L.host, v(p.host)]]],
  ];
  return h("div", { class: "panel scroll" }, h("table", { class: "points" },
    h("thead", {}, h("tr", {}, h("th", { text: L.head[0] }), h("th", { class: "num", text: L.head[1] }))),
    groups.map(([title, rows]) => h("tbody", {}, h("tr", { class: "grp" }, h("th", { colspan: 2, text: title })),
      rows.map(([a, b]) => h("tr", {}, h("td", { text: a }), h("td", { class: "num pts", text: b })))))));
}

function calendarList(items, C) {
  if (!items.length) return h("div", { class: "panel empty", text: C.cal[2] });
  const mon = new Intl.DateTimeFormat(LANG === "ro" ? "ro-RO" : "en-GB", { month: "short" });
  return h("div", { class: "panel cal" }, items.map((x) => {
    const dt = x.date ? new Date(x.date) : null, ok = dt && !isNaN(dt);
    return h("div", { class: "cal-row" },
      h("div", { class: "cal-date" }, ok ? [h("b", { text: dt.getDate() }), h("span", { text: mon.format(dt).replace(".", "") })] : h("span", { text: "–" })),
      h("div", { class: "cal-main" }, h("div", {}, tournamentLink(x), statusTag(x.status), isMini(x) ? h("span", { class: "tag", text: T.mini_tag }) : null),
        h("div", { class: "muted small", text: formatLabel(x.team_size) })));
  }));
}

async function circuitHubPage() {
  const root = $("#app"), C = CIRCUIT[LANG];
  const cdBox = h("div", { class: "hub-cd" }), main = h("div", { class: "article" }), side = h("aside", { class: "facts panel" });
  const sec = (id, titlePath, ...kids) => h("section", { class: "art-sec", id }, tx(titlePath, "h2"), kids.flat());
  const paras = (path, list) => list.map((_, i) => tx(`${path}.${i}`, "p"));
  const calBox = h("div"), topBox = h("div");
  calBox.append(skRows(4)); topBox.append(skRows(4));
  let seasonStart = null, standings = null;
  const drawTop = () => { if (!standings || !seasonStart) return; paint(topBox, seasonLive({ start: seasonStart }) && standings.categories.some((c) => c.players.length) ? topFour(standings) : h("p", { class: "muted", text: T.season_soon })); };

  paint(main,
    sec("why", "C.why.0", paras("C.why.1", C.why[1])),
    sec("how", "C.how.0", paras("C.how.1", C.how[1])),
    sec("calendar", "C.cal.0", tx("C.cal.1", "p", { class: "muted" }), calBox, h("p", { class: "more" }, h("a", { href: "calendar.html", text: T.nav_calendar + " →" })), tx("C.mini.0", "h3"), tx("C.mini.1", "p"), h("p", { class: "more" }, h("a", { href: "minicups.html", text: T.nav_minicups + " →" }))),
    sec("standings", "T.final_spots", topBox, h("p", { class: "more" }, h("a", { href: "standings.html", text: T.open_standings + " →" }))));
  paint(root, circuitNav("circuit"), h("h1", { class: "hub-title", text: T.nav_circuit }), cdBox, h("div", { class: "post-layout" }, main, side));

  load("/circuit/rules").then((r) => {
    paint(cdBox, countdown(r.season), seasonTimeline(r.season));
    const dates = `${shortDate(r.season.start)} – ${shortDate(r.season.end, true)}`;
    paint(side, h("h3", { text: T.facts_h }), h("dl", {}, C.facts.flatMap(([k, f]) => [h("dt", { text: k }), h("dd", { text: f(T.season(r.season.name), dates) })])),
      h("div", { class: "side-links" }, h("a", { class: "btn small", href: "standings.html", text: T.nav_standings }), h("a", { class: "btn small", href: "rules.html", text: T.nav_rules })));
    seasonStart = r.season.start;
    drawTop();
  }).catch((e) => { fail(cdBox, T.err_circuit, e); });
  load("/tournaments").then((d) => {
    const up = d.tournaments.filter((x) => x.status === "registration" || x.status === "ongoing")
      .sort((a, b) => (a.date || "9999").localeCompare(b.date || "9999")).slice(0, 12);
    paint(calBox, calendarList(up, C));
  }).catch((e) => smallFail(calBox, e));
  load("/circuit").then((d) => { footerStamp(d.generated_at); standings = d; drawTop(); }).catch((e) => smallFail(topBox, e));
}

// ---------------------------------------------------------------- mappools
async function mappoolsPage() {
  const root = $("#app");
  paint(root, skTable(8));
  let data;
  try { data = await load("/mappools"); } catch (e) { return fail(root, T.err_mappools, e); }
  footerStamp(data.generated_at);
  const search = h("input", { type: "search", placeholder: T.search_pool, "aria-label": T.search_pool });
  const body = h("div"); paint(root, h("div", { class: "tools" }, search), body);
  function draw() {
    const q = search.value.trim().toLowerCase();
    const rows = data.pools.filter((p) => p.name.toLowerCase().includes(q) || (p.label || "").toLowerCase().includes(q));
    if (!rows.length) return fail(body, data.pools.length ? T.none_found : T.no_pools);
    paint(body, h("div", { class: "panel scroll" }, h("table", {},
      h("thead", {}, h("tr", {}, h("th", { text: T.th_tournament }), h("th", { class: "hide-sm", text: T.th_date }), h("th", { class: "num", text: T.th_maps }), h("th", { class: "num hide-sm", text: T.th_stages }))),
      h("tbody", {}, rows.map((p) => h("tr", {}, h("td", {}, h("a", { href: `mappool.html?id=${encodeURIComponent(p.id)}`, text: p.name }), p.label ? h("span", { class: "tag", text: p.label }) : null),
        h("td", { class: "hide-sm muted", text: day(p.date) }), h("td", { class: "num", text: p.maps }), h("td", { class: "num hide-sm muted", text: p.stages })))))));
  }
  search.oninput = draw; draw();
}

async function mappoolPage() {
  const root = $("#app");
  const id = new URLSearchParams(location.search).get("id");
  if (!id) return fail(root, T.no_pool);
  paint(root, skTable(8, false));
  let d;
  try { d = await load(`/mappools/${encodeURIComponent(id)}`); } catch (e) { return fail(root, e.status === 404 ? T.no_pool : T.err_pool, e); }
  document.title = `${T.pool_of} · ${d.name} · osu!Romania`;
  footerStamp(d.generated_at);
  const stages = new Map();
  for (const m of d.maps) { const k = m.stage || "–"; if (!stages.has(k)) stages.set(k, []); stages.get(k).push(m); }
  paint(root,
    h("div", { class: "who" }, h("div", {}, h("h1", { text: d.name }), h("p", { class: "sub", text: [T.pool_of, d.label, d.format, day(d.date)].filter(Boolean).join(" · ") }))),
    h("div", { class: "chips" }, h("a", { class: "pill link", href: `tournament.html?id=${encodeURIComponent(d.id)}`, text: T.back_tournament }), h("a", { class: "pill link", href: "mappools.html", text: T.back_pool })),
    [...stages.entries()].map(([stage, maps]) => h("div", {}, h("h2", { text: stageName(stage) }),
      h("div", { class: "panel scroll" }, h("table", {}, h("thead", {}, h("tr", {}, h("th", { text: T.slot }), h("th", { text: T.th_map }))),
        h("tbody", {}, maps.map((m) => h("tr", {}, h("td", { class: "slot", text: m.slot || "–" }),
          h("td", {}, h("a", { class: "match", href: safeUrl(m.url) || "#", target: "_blank", rel: "noopener" }, m.title || `${T.map_link} ${m.beatmap_id} (${T.title_missing})`, external())))))))))); 
}

// --------------------------------------------------------------- stats page
function barsBlock(rows, label, value) {
  const top = Math.max(...rows.map(value), 1);
  return h("div", { class: "panel bars" }, rows.length ? rows.map((r) => h("div", { class: "bar" }, h("span", { text: label(r) }),
    h("div", { class: "stitch" }, h("i", { style: `width:${Math.max(3, Math.round((value(r) / top) * 100))}%` })), h("span", { class: "n", text: fmtInt(value(r)) }))) : h("p", { class: "muted pad", text: T.s_none }));
}

async function statsPage() {
  const root = $("#app");
  let tab = new URLSearchParams(location.search).get("tab") === "server" ? "server" : "scene";
  const tabs = h("div", { class: "tabs", role: "tablist" });
  const body = h("div");
  paint(root, tabs, body);
  const sceneLoaded = {};
  function drawTabs() {
    tabs.replaceChildren(...[["scene", T.stats_scene], ["server", T.stats_server]].map(([k, label]) => {
      const b = h("button", { role: "tab", "aria-selected": k === tab, text: label });
      b.onclick = () => { tab = k; history.replaceState(null, "", k === "scene" ? "stats.html" : "stats.html?tab=server"); drawTabs(); show(); };
      return b;
    }));
  }
  async function show() { paint(body, skTiles(), skBars()); await (tab === "scene" ? scene() : serverTab()); }
  async function scene() {
    let d;
    try { d = await load("/stats"); } catch (e) { return fail(body, T.err_stats, e); }
    footerStamp(d.generated_at);
    const t = d.totals;
    const people = (rows, text) => h("div", { class: "panel scroll" }, rows.length ? h("table", {}, h("tbody", {}, rows.map((r, i) => h("tr", {}, h("td", { class: "place", text: i + 1 }), h("td", {}, playerLink(r.osu_id, r.name)), h("td", { class: "num muted", text: text(r) }))))) : h("p", { class: "muted pad", text: T.st_none }));
    paint(body, h("div", { class: "tiles" }, tile(fmtInt(t.tournaments), T.t_tournaments), tile(fmtInt(t.matches), T.t_matches), tile(fmtInt(t.maps), T.t_maps), tile(fmtInt(t.players), T.t_players)),
      h("div", { class: "cols" }, h("section", {}, h("h2", { text: T.st_by_year }), barsBlock(d.by_year, (r) => r.year, (r) => r.tournaments)),
        h("section", {}, h("h2", { text: T.st_by_format }), barsBlock(d.by_format, (r) => formatLabel(r.team_size), (r) => r.tournaments))),
      h("div", { class: "cols" }, h("section", {}, h("h2", { text: T.st_active }), people(d.most_active, (r) => T.n_tourn(r.tournaments))),
        h("section", {}, h("h2", { text: T.st_titles }), people(d.most_titles, (r) => T.n_titles(r.titles)))));
  }
  async function serverTab() {
    let d;
    try { d = await load("/server"); } catch (e) { return fail(body, T.err_server, e); }
    footerStamp(d.generated_at);
    const tiles = [];
    if (d.members !== undefined) tiles.push(tile(fmtInt(d.members), T.s_members), tile(fmtInt(d.text_channels + d.voice_channels), T.s_channels), tile(fmtInt(d.roles), T.s_roles), tile(`${fmtInt(d.boosts)} · ${LANG === "ro" ? "nivel" : "level"} ${d.boost_level}`, T.s_boosts), tile(shortDate(d.created_at, true), T.s_created));
    tiles.push(tile(fmtInt(d.linked_accounts), T.s_linked), tile(fmtInt(d.messages_30d), T.s_messages));
    const days = d.messages_by_day, top = Math.max(...days.map((x) => x.messages), 1);
    paint(body, h("div", { class: "tiles" }, tiles),
      h("h2", { text: T.s_activity }),
      days.length ? h("div", { class: "panel spark", role: "img", "aria-label": T.s_activity }, days.map((x) => h("i", { style: `height:${Math.max(3, Math.round((x.messages / top) * 100))}%`, title: `${x.day}: ${fmtInt(x.messages)}` }))) : h("div", { class: "panel empty", text: T.s_none }),
      d.tracking_since ? h("p", { class: "note", text: T.s_since(day(d.tracking_since)) }) : null,
      h("div", { class: "cols" },
        h("section", {}, h("h2", { text: T.s_top_channels }), barsBlock(d.top_channels, (r) => "#" + r.name, (r) => r.messages)),
        h("section", {}, h("h2", { text: T.s_ranks }), barsBlock(d.rank_buckets, (r) => r.label, (r) => r.players))),
      h("h2", { text: T.s_counties }), barsBlock(d.counties, (r) => r.name, (r) => r.players));
  }
  drawTabs(); show();
}

// ----------------------------------------------------------- docs and about
async function docsPage() {
  const sections = DOCS[LANG].filter((s) => s.id !== "commands"), ref = REF[LANG];
  const toc = h("nav", { class: "toc", "aria-label": T.docs_toc }, h("b", { text: T.docs_toc }),
    sections.map((s) => h("a", { href: `#${s.id}`, text: s.title })),
    h("b", { class: "toc-sub", text: T.docs_commands_h }),
    ref.map((g) => h("a", { href: `#${g.id}`, text: g.title })));
  const guide = DOCS[LANG].map((s, si) => [s, si]).filter(([s]) => s.id !== "commands").map(([s, si]) => h("section", { id: s.id },
    tx(`D.${si}.title`, "h2"), s.paras.map((_, pi) => tx(`D.${si}.paras.${pi}`, "p"))));
  const reference = ref.map((g) => h("section", { id: g.id },
    h("h2", { text: g.title }), h("p", {}, g.intro),
    h("div", { class: "panel scroll" }, h("table", { class: "cmds" }, h("tbody", {}, g.rows.map(([c, d]) => h("tr", {}, h("td", {}, h("code", { text: c })), h("td", { class: "muted", text: d })))))),
    (g.notes || []).map(([title, text]) => h("div", { class: "docnote" }, h("b", { text: title }), h("p", { text })))));
  paint($("#app"), h("div", { class: "docgrid" }, toc, h("div", { class: "doc" }, guide, h("h1", { class: "ref-title", text: T.docs_commands_h }), h("p", { class: "muted", text: T.docs_commands_sub }), reference)),
    CFG.github ? h("p", { class: "more" }, h("a", { href: CFG.github, target: "_blank", rel: "noopener" }, "GitHub", external())) : null);
}

async function aboutPage() {
  const root = $("#app");
  const staffBox = h("div", {}, skStaff());
  const links = communityLinks().concat(isHttps(CFG.github) ? [{ label: "GitHub", url: CFG.github }] : []);
  paint(root, h("div", { class: "doc" }, T.about_text.map((_, i) => tx(`T.about_text.${i}`, "p"))),
    h("h2", { text: T.community_h }),
    links.length ? h("div", { class: "hero-actions left" }, links.map((b) => h("a", { class: "btn", href: b.url, target: "_blank", rel: "noopener" }, b.label, external()))) : h("p", { class: "muted", text: T.links_empty }),
    h("h2", { text: T.staff_h }), staffBox);
  load("/staff").then((d) => paint(staffBox, staffGrid(d, false))).catch((e) => fail(staffBox, T.no_staff, e));
}

// ------------------------------------------------------- tournament editing
function editPanel(d, reload) {
  const f = (label, input, wide) => h("label", { class: "field" + (wide ? " wide" : "") }, h("span", { text: label }), input);
  const text = (v, attrs = {}) => { const i = h("input", { type: "text", ...attrs }); i.value = v ?? ""; return i; };
  const num = (v, attrs = {}) => { const i = h("input", { type: "number", ...attrs }); i.value = v ?? ""; return i; };
  const name = text(d.name, { maxlength: 100 });
  const status = h("select", {}, ["registration", "ongoing", "finished", "cancelled"].map((s) => h("option", { value: s, text: T.status_names[s] })));
  status.value = d.status;
  const teams = num(d.teams, { min: 2, max: 1024 });
  const host = text(d.host, { maxlength: 100 }), winner = text(d.winner, { maxlength: 100 }), runner = text(d.runner_up, { maxlength: 100 });
  const forum = text(d.forum_url, { maxlength: 300, placeholder: "https://" });
  const desc = h("textarea", { rows: 5, maxlength: 1500 }); desc.value = d.description || "";
  const counts = h("input", { type: "checkbox" }); counts.checked = !!d.circuit.counts;
  const mult = num(d.circuit.multiplier, { min: 0, max: 5, step: "0.25" });
  const slots = num(d.circuit.bracket_slots, { min: 1, max: 4096 }), quals = num(d.circuit.qualifier_players, { min: 1, max: 4096 });
  const linkLabel = text("", { maxlength: 50, placeholder: T.f_link_label }), linkUrl = text("", { maxlength: 300, placeholder: T.f_link_url });
  const msg = h("div", { class: "formmsg", role: "status" });
  const save = h("button", { class: "btn primary", type: "submit", text: T.save });

  async function post(body, okText) {
    msg.textContent = T.saving;
    try { const r = await send("POST", `/admin/tournaments/${d.id}`, body); toast(okText || T.saved_ok); await reload(); return r; }
    catch (err) { msg.textContent = `${T.save_failed}: ${err.message}`; msg.className = "formmsg bad"; throw err; }
  }
  const existing = h("div", { class: "chips" }, (d.links || []).map((l) => h("span", { class: "pill" }, l.label, " ", h("button", { type: "button", class: "x", title: T.f_remove_link, "aria-label": `${T.f_remove_link} ${l.label}`, text: "×", onclick: () => post({ remove_link: l.label }).catch(() => {}) }))));
  const addBtn = h("button", { class: "btn small", type: "button", text: T.f_add_link, onclick: () => post({ add_link: { label: linkLabel.value, url: linkUrl.value } }).catch(() => {}) });

  const form = h("form", { class: "panel formbox edit" },
    h("h2", { text: T.edit_h }), h("p", { class: "muted", text: `${T.editors_only} ${T.f_hint_clear}` }),
    h("div", { class: "grid" }, f(T.f_name, name), f(T.f_status, status), f(T.f_teams, teams), f(T.f_host2, host), f(T.f_winner2, winner), f(T.f_runner2, runner), f(T.f_forum, forum, true), f(T.f_description, desc, true)),
    h("h3", { text: T.f_links }), existing, h("div", { class: "linkadd" }, linkLabel, linkUrl, addBtn),
    h("h3", { text: T.f_circuit }),
    h("div", { class: "grid" }, h("label", { class: "check" }, counts, T.f_counts), f(T.f_multiplier, mult), f(T.f_slots, slots), f(T.f_qualifiers, quals)),
    h("div", { class: "formrow" }, save, msg));
  form.onsubmit = async (e) => {
    e.preventDefault(); save.disabled = true;
    const body = {}, was = (v) => (v === null || v === undefined ? "" : String(v));
    if (name.value !== d.name) body.name = name.value;
    if (status.value !== d.status) body.status = status.value;
    if (teams.value !== was(d.teams) && teams.value !== "") body.teams = teams.value;
    if (host.value !== was(d.host)) body.host = host.value || "-";
    if (winner.value !== was(d.winner)) body.winner = winner.value || "-";
    if (runner.value !== was(d.runner_up)) body.runner_up = runner.value || "-";
    if (desc.value !== was(d.description)) body.description = desc.value || "-";
    if (forum.value !== was(d.forum_url)) body.forum_url = forum.value;
    const c = {};
    if (counts.checked !== !!d.circuit.counts) c.counts = counts.checked;
    if (mult.value !== was(d.circuit.multiplier) && mult.value !== "") c.multiplier = mult.value;
    if (slots.value !== was(d.circuit.bracket_slots)) c.bracket_slots = slots.value;
    if (quals.value !== was(d.circuit.qualifier_players)) c.qualifier_players = quals.value;
    if (Object.keys(c).length) body.circuit = c;
    if (!Object.keys(body).length) { msg.textContent = T.saved_ok; save.disabled = false; return; }
    try { await post(body); } catch { save.disabled = false; }
  };
  return form;
}

(async () => {
  await Promise.all([authReady, textsReady]);
  const pages = { home: homePage, news: newsPage, circuit: circuitHubPage, standings: standingsPage, rules: rulesPage, calendar: calendarPage, minicups: minicupsPage, leaderboard: leaderboardPage, player: playerPage, tournaments: tournamentsPage, tournament: tournamentPage, mappools: mappoolsPage, mappool: mappoolPage, stats: statsPage, docs: docsPage, about: aboutPage };
  try { await (pages[page] || (() => {}))(); reveal(); }
  catch (e) { console.error(e); const app = $("#app"); if (app) fail(app, T.err_generic || "Error", e); }
})();
