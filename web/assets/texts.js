// More texts of the site, Romanian and English. They are merged into TEXT (core.js).
const EXTRA = {
  en: {
    nav_mappools: "Mappools", nav_more: "More", nav_docs: "Documentation", nav_about: "About us", nav_news: "News", nav_github: "GitHub",
    nav_standings: "Standings",
    login: "Log in", logout: "Log out", editor: "Editor", login_title: "Log in with Discord",
    footer_links: "Links",
    hero_title: "Welcome to osu!Romania", hero_sub: "The home of Romanian osu! players: tournaments, the circuit, ratings and a community that plays together.",
    hero_scroll: "Scroll down", btn_circuit: "The circuit", btn_discord: "Join our Discord", btn_youtube: "YouTube", btn_github: "GitHub",
    feat_h: "Everything the community builds, in one place",
    feat: {
      circuit: ["Circuit", "A season of tournaments with points for playing, qualifying and winning, and a final for the best four of every rank range."],
      leaderboard: ["Skill rating", "Every Romanian player rated from real tournament scores, with tiers and a profile for each."],
      tournaments: ["Tournaments", "The history of the Romanian scene: winners, lineups, matches and links to every lobby."],
      mappools: ["Mappools", "The pools of past tournaments, stage by stage, to practise or take ideas from."],
      stats: ["Statistics", "The scene and the server in numbers: tournaments per year, most wins, members and activity."],
      docs: ["Documentation", "How the bot, the rating and the circuit work, and every command in one place."],
    },
    circuit_banner: "The osu!Romania circuit", circuit_banner_sub: "Play tournaments, collect points, reach the final of your rank range.",
    final_spots: "In the final spots right now", season_soon: "The season has not started yet: the first points appear on 1 January.",
    open_standings: "Standings", open_rules: "Rules", open_hub: "About the circuit",
    news_h: "Latest news", news_sub: "Announcements from the staff.", all_news: "All news", no_news: "No news yet.",
    new_post: "New post", edit: "Edit", delete: "Delete", pinned: "Pinned", confirm_delete: "Delete this post?",
    post_title: "Title", post_body: "Text", post_pin: "Pin to the top", save: "Save", cancel: "Cancel", publish: "Publish",
    posted_by: (n) => `by ${n}`, edited: "edited",
    recent_matches: "Recent matches", no_matches: "No matches stored yet.",
    staff_h: "Staff", all_staff: "Meet the staff", no_staff: "The staff list is not available right now.",
    sub_news: "Announcements from the staff.",
    sub_circuit_hub: "Season 1 of the Romanian tournament circuit.",
    hub_standings: ["Standings", "Points of every player in the four rank ranges, and the places in the final."],
    hub_rules: ["Rules", "Every way to earn points, with its value."],
    hub_players: ["Find your points", "Open the standings, pick your category and search your name to see every point with its match link."],
    hub_how_h: "How it works", hub_how: [
      "Four rank ranges: 1–999, 1,000–9,999, 10,000–99,999 and 100,000+. Your range is locked from your osu! rank when the season starts.",
      "Every tournament counts, whatever its size. Playing, qualifying, going deep in the bracket, MVPs and staff work all earn points.",
      "When the season ends, the top 4 of each range play a single-elimination final.",
    ],
    hub_tournaments: ["Tournaments", "All stored tournaments, with winners and match links."],
    sub_mappools: "The mappools of stored tournaments.",
    search_pool: "Find a mappool…", th_maps: "Maps", th_stages: "Stages", pool_label: "Pool",
    err_mappools: "Could not load the mappools right now.", no_pools: "No mappools stored yet.",
    err_pool: "Could not load this mappool right now.", no_pool: "This tournament has no stored mappool.",
    slot: "Slot", title_missing: "title unavailable", pool_of: "Mappool", back_pool: "All mappools", back_tournament: "Tournament page",
    stats_scene: "Scene", stats_server: "Server",
    err_server: "Could not load the server statistics right now.",
    s_members: "Members", s_channels: "Public channels", s_roles: "Roles", s_boosts: "Boosts", s_created: "Server created", s_linked: "Linked osu! accounts",
    s_messages: "Messages in 30 days", s_activity: "Messages per day", s_top_channels: "Busiest channels (30 days)",
    s_ranks: "Linked players by osu! rank", s_counties: "Players by county",
    s_since: (d) => `Counting messages since ${d}. Only numbers are stored, never the text.`,
    s_none: "No data yet.",
    edit_h: "Edit this tournament", editors_only: "Only editors see this panel.",
    f_name: "Name", f_status: "Status", f_teams: "Field size (teams or players)", f_host2: "Host", f_winner2: "Winner", f_runner2: "Runner-up",
    f_description: "Description", f_forum: "Forum link (https://…)", f_links: "Extra links", f_link_label: "Label", f_link_url: "https://…", f_add_link: "Add link",
    f_remove_link: "Remove", f_circuit: "Circuit settings", f_counts: "Counts for the circuit", f_multiplier: "Multiplier", f_slots: "Bracket slots", f_qualifiers: "Qualifier players",
    f_hint_clear: "Leave a field empty to clear it.", saving: "Saving…", saved_ok: "Saved.", save_failed: "Could not save",
    status_names: { registration: "Registration", ongoing: "Ongoing", finished: "Finished", cancelled: "Cancelled" },
    login_to_edit: "Log in with Discord to edit.",
    sub_docs: "How the bot, the rating and the circuit work.", sub_about: "Who we are and who keeps this running.",
    about_h: "About osu!Romania",
    about_text: [
      "osu!Romania is the community of Romanian osu! players. We run a Discord server, follow and organise tournaments, and keep the history of the Romanian tournament scene in one place.",
      "This site is built on the data of our Discord bot: every tournament match the bot has stored becomes part of a player's profile, the skill rating, the circuit and the statistics. Nothing here is typed in twice.",
      "Found a mistake or want something added? Tell the staff on Discord, or open an issue on GitHub.",
    ],
    community_h: "Community", links_empty: "Links of the community will appear here.",
    docs_toc: "On this page",
  },
  ro: {
    nav_mappools: "Mappool-uri", nav_more: "Mai multe", nav_docs: "Documentație", nav_about: "Despre noi", nav_news: "Noutăți", nav_github: "GitHub",
    nav_standings: "Clasament",
    login: "Autentificare", logout: "Deconectare", editor: "Editor", login_title: "Autentifică-te cu Discord",
    footer_links: "Link-uri",
    hero_title: "Bine ai venit pe osu!Romania", hero_sub: "Casa jucătorilor români de osu!: turnee, circuitul, ratinguri și o comunitate care joacă împreună.",
    hero_scroll: "Derulează în jos", btn_circuit: "Circuitul", btn_discord: "Intră pe Discord", btn_youtube: "YouTube", btn_github: "GitHub",
    feat_h: "Tot ce construiește comunitatea, într-un singur loc",
    feat: {
      circuit: ["Circuit", "Un sezon de turnee cu puncte pentru participare, calificare și victorii, și o finală pentru primii patru din fiecare interval de rang."],
      leaderboard: ["Rating de skill", "Fiecare jucător român, evaluat după scoruri reale din turnee, cu niveluri și un profil pentru fiecare."],
      tournaments: ["Turnee", "Istoria scenei românești: câștigători, loturi, meciuri și link-uri către fiecare lobby."],
      mappools: ["Mappool-uri", "Mappool-urile turneelor trecute, etapă cu etapă, ca să exersezi sau să te inspiri."],
      stats: ["Statistici", "Scena și serverul în cifre: turnee pe an, cele mai multe victorii, membri și activitate."],
      docs: ["Documentație", "Cum funcționează botul, ratingul și circuitul, plus toate comenzile într-un singur loc."],
    },
    circuit_banner: "Circuitul osu!Romania", circuit_banner_sub: "Joacă turnee, strânge puncte, ajunge în finala intervalului tău de rang.",
    final_spots: "Pe locurile din finală acum", season_soon: "Sezonul nu a început încă: primele puncte apar pe 1 ianuarie.",
    open_standings: "Clasament", open_rules: "Regulament", open_hub: "Despre circuit",
    news_h: "Ultimele noutăți", news_sub: "Anunțuri de la staff.", all_news: "Toate noutățile", no_news: "Încă nu sunt noutăți.",
    new_post: "Postare nouă", edit: "Editează", delete: "Șterge", pinned: "Fixat", confirm_delete: "Ștergi această postare?",
    post_title: "Titlu", post_body: "Text", post_pin: "Fixează sus", save: "Salvează", cancel: "Anulează", publish: "Publică",
    posted_by: (n) => `de ${n}`, edited: "editat",
    recent_matches: "Meciuri recente", no_matches: "Încă nu sunt meciuri stocate.",
    staff_h: "Staff", all_staff: "Cunoaște staff-ul", no_staff: "Lista de staff nu este disponibilă acum.",
    sub_news: "Anunțuri de la staff.",
    sub_circuit_hub: "Sezonul 1 al circuitului de turnee din România.",
    hub_standings: ["Clasament", "Punctele fiecărui jucător din cele patru intervale de rang și locurile din finală."],
    hub_rules: ["Regulament", "Toate modurile de a câștiga puncte, cu valoarea fiecăruia."],
    hub_players: ["Găsește-ți punctele", "Deschide clasamentul, alege categoria și caută-ți numele ca să vezi fiecare punct, cu linkul meciului."],
    hub_how_h: "Cum funcționează", hub_how: [
      "Patru intervale de rang: 1–999, 1.000–9.999, 10.000–99.999 și 100.000+. Intervalul tău se fixează după rangul osu! de la începutul sezonului.",
      "Orice turneu contează, indiferent de mărime. Participarea, calificarea, runda atinsă, MVP-urile și munca de staff aduc puncte.",
      "La finalul sezonului, primii 4 din fiecare interval joacă o finală cu eliminare directă.",
    ],
    hub_tournaments: ["Turnee", "Toate turneele stocate, cu câștigători și link-uri către meciuri."],
    sub_mappools: "Mappool-urile turneelor stocate.",
    search_pool: "Caută un mappool…", th_maps: "Hărți", th_stages: "Etape", pool_label: "Pool",
    err_mappools: "Nu am putut încărca mappool-urile acum.", no_pools: "Încă nu sunt mappool-uri stocate.",
    err_pool: "Nu am putut încărca acest mappool acum.", no_pool: "Acest turneu nu are un mappool stocat.",
    slot: "Slot", title_missing: "titlu indisponibil", pool_of: "Mappool", back_pool: "Toate mappool-urile", back_tournament: "Pagina turneului",
    stats_scene: "Scenă", stats_server: "Server",
    err_server: "Nu am putut încărca statisticile serverului acum.",
    s_members: "Membri", s_channels: "Canale publice", s_roles: "Roluri", s_boosts: "Boost-uri", s_created: "Serverul a fost creat", s_linked: "Conturi osu! legate",
    s_messages: "Mesaje în 30 de zile", s_activity: "Mesaje pe zi", s_top_channels: "Cele mai active canale (30 de zile)",
    s_ranks: "Jucători legați, după rangul osu!", s_counties: "Jucători pe județe",
    s_since: (d) => `Numărăm mesajele din ${d}. Se păstrează doar cifre, niciodată textul.`,
    s_none: "Încă nu sunt date.",
    edit_h: "Editează acest turneu", editors_only: "Doar editorii văd acest panou.",
    f_name: "Nume", f_status: "Stare", f_teams: "Număr de participanți (echipe sau jucători)", f_host2: "Organizator", f_winner2: "Câștigător", f_runner2: "Finalist",
    f_description: "Descriere", f_forum: "Link forum (https://…)", f_links: "Link-uri suplimentare", f_link_label: "Etichetă", f_link_url: "https://…", f_add_link: "Adaugă link",
    f_remove_link: "Șterge", f_circuit: "Setări pentru circuit", f_counts: "Contează pentru circuit", f_multiplier: "Multiplicator", f_slots: "Locuri în bracket", f_qualifiers: "Jucători în calificări",
    f_hint_clear: "Lasă un câmp gol ca să îl ștergi.", saving: "Se salvează…", saved_ok: "Salvat.", save_failed: "Nu am putut salva",
    status_names: { registration: "Înscrieri", ongoing: "În desfășurare", finished: "Încheiat", cancelled: "Anulat" },
    login_to_edit: "Autentifică-te cu Discord ca să editezi.",
    sub_docs: "Cum funcționează botul, ratingul și circuitul.", sub_about: "Cine suntem și cine ține totul în picioare.",
    about_h: "Despre osu!Romania",
    about_text: [
      "osu!Romania este comunitatea jucătorilor români de osu!. Avem un server de Discord, urmărim și organizăm turnee și păstrăm istoria scenei românești de turnee într-un singur loc.",
      "Site-ul se bazează pe datele botului nostru de Discord: fiecare meci de turneu stocat de bot devine parte din profilul unui jucător, din ratingul de skill, din circuit și din statistici. Nimic nu se scrie de două ori.",
      "Ai găsit o greșeală sau vrei să adăugăm ceva? Spune-le staff-ului pe Discord sau deschide un issue pe GitHub.",
    ],
    community_h: "Comunitate", links_empty: "Link-urile comunității vor apărea aici.",
    docs_toc: "Pe această pagină",
  },
};

// The documentation page.
const DOCS = {
  en: [
    { id: "start", title: "Getting started", paras: [
      "Link your osu! account with /link in the Discord server. After that the bot knows who you are: your profile, your rank role and your tournament history follow you.",
      "Everything on this site that belongs to a player is found by searching the name on the leaderboard, or by opening a tournament and clicking a name.",
    ] },
    { id: "tournaments", title: "Tournaments", paras: [
      "The Tournaments page lists every stored tournament with its winner. Each one has a page with the lineup of Romanian players, stages, matches and links to the osu! lobbies.",
      "In Discord, #tournament-hub shows the active tournaments; follow one to get a message when something happens. Anyone can suggest a tournament with /tournament submit by pasting its forum link; staff review it.",
    ] },
    { id: "rating", title: "Skill rating", paras: [
      "The rating is fitted from every valid tournament score: each score is compared with everyone who played the same map with the same mods, and strong fields count for more. With few scores the rating stays near the average.",
      "Tiers: Unranked, then Bronze, Silver, Gold, Platinum, Diamond and Master (four divisions each) and Grandmaster. Players with fewer than 30 scores are Unranked and their rating can still change a lot.",
      "Only valid scores count: NoFail and ScoreV2, a sane score, and a map of the tournament's pool.",
    ] },
    { id: "circuit", title: "Circuit", paras: [
      "Season 1 runs from 1 January to 30 June 2027. Points are calculated automatically from the stored tournaments, in four rank ranges; the top 4 of each range play the final.",
      "The Circuit pages list the standings and every rule with its value; each player's page shows every point and the match it came from. Points that look wrong? Tell the staff.",
    ] },
    { id: "mappools", title: "Mappools", paras: [
      "Pools are read from the Mappool tab of each tournament's sheet. The Mappools page shows them stage by stage with the slot of every map.",
    ] },
    { id: "commands", title: "Commands", paras: ["The ones you will use most:"], cmds: [
      ["/link", "Link your Discord account to your osu! account."],
      ["/profile, /recent, /top", "Your osu! profile, latest score and top plays."],
      ["/tournament-profile", "A player's tournament history: titles, record, best finish."],
      ["/tournament-skill", "A player's skill rating with an explanation and every score."],
      ["/tournament-leaderboard", "Romanian players ranked by skill rating."],
      ["/tournament-wiki", "A tournament's page: winner, stages, lineup, links."],
      ["/tournament-pool", "The mappool of a tournament, with the stats of every map."],
      ["/tournament history", "The tournaments a player has played, with their placement."],
      ["/circuit standings", "The circuit table of a rank range."],
      ["/circuit player", "One player's circuit points, with a file of every point."],
      ["/circuit rules", "The rules of the circuit."],
    ] },
    { id: "staff", title: "For staff", paras: [
      "Editors (administrators and chosen roles) can log in with Discord: tournaments can then be edited on their page, and news posted on the home page.",
      "The /tournament and /circuit commands in Discord do the same and more: creating and importing tournaments, lineups, staff roles, seeds and manual adjustments.",
    ] },
  ],
  ro: [
    { id: "start", title: "Primii pași", paras: [
      "Leagă-ți contul osu! cu /link pe serverul de Discord. După aceea botul știe cine ești: profilul, rolul de rang și istoricul tău de turnee te urmează.",
      "Tot ce ține de un jucător se găsește căutând numele în clasamentul de rating sau deschizând un turneu și apăsând pe un nume.",
    ] },
    { id: "tournaments", title: "Turnee", paras: [
      "Pagina Turnee listează fiecare turneu stocat, cu câștigătorul. Fiecare are o pagină cu lotul jucătorilor români, etapele, meciurile și link-uri către lobby-urile din osu!.",
      "Pe Discord, #tournament-hub arată turneele active; urmărește unul ca să primești mesaj când se întâmplă ceva. Oricine poate propune un turneu cu /tournament submit, lipind linkul de pe forum; staff-ul îl verifică.",
    ] },
    { id: "rating", title: "Rating de skill", paras: [
      "Ratingul se calculează din toate scorurile valide din turnee: fiecare scor se compară cu al tuturor celor care au jucat aceeași hartă cu aceleași mod-uri, iar câmpurile puternice contează mai mult. Cu puține scoruri, ratingul rămâne aproape de medie.",
      "Niveluri: Unranked, apoi Bronze, Silver, Gold, Platinum, Diamond și Master (câte patru divizii) și Grandmaster. Jucătorii cu mai puțin de 30 de scoruri sunt Unranked, iar ratingul lor se poate schimba mult.",
      "Contează doar scorurile valide: NoFail și ScoreV2, un scor rezonabil și o hartă din pool-ul turneului.",
    ] },
    { id: "circuit", title: "Circuit", paras: [
      "Sezonul 1 se desfășoară între 1 ianuarie și 30 iunie 2027. Punctele se calculează automat din turneele stocate, în patru intervale de rang; primii 4 din fiecare interval joacă finala.",
      "Paginile Circuitului arată clasamentul și fiecare regulă cu valoarea ei; pagina fiecărui jucător arată fiecare punct și meciul din care vine. Puncte care par greșite? Spune-le staff-ului.",
    ] },
    { id: "mappools", title: "Mappool-uri", paras: [
      "Pool-urile se citesc din tab-ul Mappool al sheet-ului fiecărui turneu. Pagina Mappool-uri le arată etapă cu etapă, cu slotul fiecărei hărți.",
    ] },
    { id: "commands", title: "Comenzi", paras: ["Cele pe care le vei folosi cel mai des:"], cmds: [
      ["/link", "Leagă contul de Discord de contul osu!."],
      ["/profile, /recent, /top", "Profilul tău osu!, ultimul scor și cele mai bune scoruri."],
      ["/tournament-profile", "Istoricul de turnee al unui jucător: titluri, rezultate, cel mai bun loc."],
      ["/tournament-skill", "Ratingul de skill al unui jucător, cu explicație și fiecare scor."],
      ["/tournament-leaderboard", "Jucătorii români ordonați după ratingul de skill."],
      ["/tournament-wiki", "Pagina unui turneu: câștigător, etape, lot, link-uri."],
      ["/tournament-pool", "Mappool-ul unui turneu, cu statisticile fiecărei hărți."],
      ["/tournament history", "Turneele jucate de un jucător, cu locul obținut."],
      ["/circuit standings", "Tabelul circuitului pentru un interval de rang."],
      ["/circuit player", "Punctele de circuit ale unui jucător, cu un fișier cu fiecare punct."],
      ["/circuit rules", "Regulamentul circuitului."],
    ] },
    { id: "staff", title: "Pentru staff", paras: [
      "Editorii (administratorii și rolurile alese) se pot autentifica cu Discord: turneele se pot edita pe pagina lor, iar noutățile se postează pe pagina principală.",
      "Comenzile /tournament și /circuit de pe Discord fac la fel și mai mult: creare și import de turnee, loturi, roluri de staff, seed-uri și ajustări manuale.",
    ] },
  ],
};
Object.assign(TEXT.en, EXTRA.en);
Object.assign(TEXT.ro, EXTRA.ro);

// ---- additions: home news, countdown, circuit page ("forum post" style) ----
Object.assign(TEXT.en, { latest: "Latest", read_post: "Read post", manage_posts: "Manage posts", circuit_more: "About the circuit", hub_overview: "Overview", ago_today: "today", cal_h: "Calendar", mini_tag: "Mini cup", facts_h: "At a glance" });
Object.assign(TEXT.ro, { latest: "Nou", read_post: "Citește", manage_posts: "Gestionează postările", circuit_more: "Despre circuit", hub_overview: "Prezentare", ago_today: "azi", cal_h: "Calendar", mini_tag: "Mini cup", facts_h: "Pe scurt" });

const CD = {
  en: { d: "days", h: "hours", m: "minutes", s: "seconds", starts: (n) => `${n} starts in`, live: (n, t) => `Day ${n} of ${t}`, left: (n) => `${n} days left`, ended: (n) => `${n} has ended` },
  ro: { d: "zile", h: "ore", m: "minute", s: "secunde", starts: (n) => `${n} începe în`, live: (n, t) => `Ziua ${n} din ${t}`, left: (n) => `${n} zile rămase`, ended: (n) => `${n} s-a încheiat` },
};

const CIRCUIT = {
  en: {
    why: ["Why the Circuit exists", [
      "Romania used to be one of the strongest osu! scenes in Europe, and we want it to be one again. The Circuit exists to promote competitive play: more tournaments, more players trying them, and more reasons to come back for the next one.",
      "Every tournament is now part of one story. A player who joins a mini cup, a 4-digit tournament and a big event in the same season earns points from all of them and climbs the same table. The goal is a community built around tournaments, and a new generation of Romanian players who can compete abroad.",
    ]],
    how: ["How it works", [
      "Season 1 runs from 1 January to 30 June 2027. Players are split into four rank ranges by their osu! rank, and each range has its own table: 1–999, 1,000–9,999, 10,000–99,999 and 100,000+.",
      "Points are collected automatically from the Romanian tournaments the bot has stored: for playing, qualifying, going deep in the bracket, MVP performances, milestones, and for working as staff, mapper or host. Every value is in the table below.",
      "When the season ends, the top 4 of each range (16 players in total) play a single-elimination bracket stage for the prizes: two semifinals and a final. Each range has its own bracket, so you only face players of your own level. Prizes are announced by the staff before the finals.",
    ]],
    points: ["Points", "Every way to earn points, with its current value."],
    elig: ["Who can take part", [
      "Your osu! rank at the start of the season places you in a range. It stays locked for the whole season, even if your rank changes.",
      "You must not be banned from osu! tournaments, and a ban must not have been lifted recently.",
      "There is no sign-up: points are counted automatically from the tournaments the bot stores.",
      "The staff decide borderline cases.",
    ]],
    cal: ["Calendar", "Upcoming and running tournaments. The list updates by itself when a tournament is added or changes status.", "Nothing is scheduled yet. New tournaments appear here as soon as they are added."],
    mini: ["Mini cups", "Mini cups are small, quick tournaments between the big ones. They show up in the calendar with a Mini cup tag and, like every tournament, can earn Circuit points; the staff set how much they are worth."],
    facts: [["Season", (s) => s], ["Dates", (s, d) => d], ["Rank ranges", () => "4"], ["Finals", () => "Top 4 of each range (16 players)"], ["Prizes", () => "Announced before the finals"], ["Sign-up", () => "None, automatic"]],
  },
  ro: {
    why: ["De ce există Circuitul", [
      "România a fost una dintre cele mai puternice scene de osu! din Europa și vrem să fie din nou. Circuitul există ca să încurajeze jocul competitiv: mai multe turnee, mai mulți jucători care se înscriu și mai multe motive să revii la următorul.",
      "Toate turneele fac acum parte din aceeași poveste. Un jucător care participă la un mini cup, la un turneu de 4 cifre și la un eveniment mare în același sezon strânge puncte din toate și urcă în același clasament. Scopul este o comunitate construită în jurul turneelor și o nouă generație de jucători români care pot concura în afară.",
    ]],
    how: ["Cum funcționează", [
      "Sezonul 1 durează de la 1 ianuarie până la 30 iunie 2027. Jucătorii sunt împărțiți în patru intervale după rankul osu!, iar fiecare interval are propriul clasament: 1–999, 1.000–9.999, 10.000–99.999 și 100.000+.",
      "Punctele se adună automat din turneele românești salvate de bot: pentru participare, calificare, cât de departe ajungi în bracket, performanțe de MVP, borne, dar și pentru munca de staff, mapper sau gazdă. Toate valorile sunt în tabelul de mai jos.",
      "La finalul sezonului, primii 4 din fiecare interval (16 jucători în total) joacă o fază eliminatorie pentru premii: două semifinale și o finală. Fiecare interval are propriul bracket, deci joci doar cu jucători de nivelul tău. Premiile sunt anunțate de staff înainte de finale.",
    ]],
    points: ["Puncte", "Toate felurile de a câștiga puncte, cu valoarea lor actuală."],
    elig: ["Cine poate participa", [
      "Rankul tău osu! de la începutul sezonului te pune într-un interval. Rămâne blocat tot sezonul, chiar dacă rankul se schimbă.",
      "Nu trebuie să fii banat de la turnee osu!, iar un ban nu trebuie să fi fost ridicat recent.",
      "Nu există înscriere: punctele se numără automat din turneele salvate de bot.",
      "Cazurile la limită sunt decise de staff.",
    ]],
    cal: ["Calendar", "Turneele care urmează și cele în desfășurare. Lista se actualizează singură când un turneu este adăugat sau își schimbă starea.", "Nu este nimic programat încă. Turneele noi apar aici imediat ce sunt adăugate."],
    mini: ["Mini cup-uri", "Mini cup-urile sunt turnee mici și rapide între cele mari. Apar în calendar cu eticheta Mini cup și, ca orice turneu, pot aduce puncte în Circuit; staff-ul stabilește cât valorează."],
    facts: [["Sezon", (s) => s], ["Perioadă", (s, d) => d], ["Intervale de rank", () => "4"], ["Finale", () => "Primii 4 din fiecare interval (16 jucători)"], ["Premii", () => "Anunțate înainte de finale"], ["Înscriere", () => "Nu e nevoie, automat"]],
  },
};

// labels of the points table: [group, label, value] rows are built from the rules the bot sends
const PT = {
  en: {
    head: ["What", "Points"],
    g_play: "Taking part", g_place: "Placement (only the furthest round counts)", g_perf: "Performance", g_mini: "Mini Cups (extra)", mini_match: "Every match won in a Mini Cup", mini_winner: "Winning a Mini Cup", mini_per_match: "per match won", mini_per_cup: "for the cup", g_staff: "Behind the scenes",
    played: "Played a match of the main stages (qualifier lobbies alone do not count)",
    qualified: "Qualified for the main stage", qual: "(over half advance / 25–50% / under 25%; nothing if everyone advances)",
    first: "First tournament ever", format: "New format, once each: 1v1, 2v2, 3v3, 4v4+", month: "Each month with at least one tournament played", milestone: (m) => `Milestones: ${m}`, tournaments: "tournaments",
    winner: "Winner", final: "Final", semifinal: "Semifinal", quarterfinal: "Quarterfinal",
    mvp_match: (n) => `MVP of a match (at least ${n} maps, by match cost)`, mvp_stage: (n) => `MVP of a stage (at least ${n} maps)`, mvp_tournament: (n) => `MVP of the tournament (at least ${n} maps)`,
    sweep: (n) => `Clean sweep: a match won without losing a map (at least ${n} maps)`, top_score: "Top score of a stage", seed: (min) => `Qualifier seed (qualifiers of at least ${min} players)`, seed_row: (n) => `Top ${n}`,
    role: "Staff role (referee, mappooler, caster, streamer, playtester): first role in a tournament", role_more: "Each further role of the same person is worth half of the one before",
    mapper: "Mapper: a map in the pool", host: "Host",
  },
  ro: {
    head: ["Ce", "Puncte"],
    g_play: "Participare", g_place: "Clasare (contează doar cea mai îndepărtată rundă)", g_perf: "Performanță", g_mini: "Mini Cup-uri (în plus)", mini_match: "Fiecare meci câștigat într-un Mini Cup", mini_winner: "Câștigarea unui Mini Cup", mini_per_match: "per meci câștigat", mini_per_cup: "pentru cupă", g_staff: "În spatele scenei",
    played: "Ai jucat un meci din fazele principale (lobby-urile de calificare singure nu contează)",
    qualified: "Calificare în faza principală", qual: "(avansează peste jumătate / 25–50% / sub 25%; nimic dacă avansează toți)",
    first: "Primul turneu din viață", format: "Format nou, o dată fiecare: 1v1, 2v2, 3v3, 4v4+", month: "Fiecare lună cu cel puțin un turneu jucat", milestone: (m) => `Borne: ${m}`, tournaments: "turnee",
    winner: "Câștigător", final: "Finală", semifinal: "Semifinală", quarterfinal: "Sferturi",
    mvp_match: (n) => `MVP al unui meci (minimum ${n} hărți, după match cost)`, mvp_stage: (n) => `MVP al unei etape (minimum ${n} hărți)`, mvp_tournament: (n) => `MVP al turneului (minimum ${n} hărți)`,
    sweep: (n) => `Clean sweep: meci câștigat fără nicio hartă pierdută (minimum ${n} hărți)`, top_score: "Cel mai mare scor al unei etape", seed: (min) => `Seed în calificări (calificări cu cel puțin ${min} jucători)`, seed_row: (n) => `Primii ${n}`,
    role: "Rol de staff (arbitru, mappooler, comentator, streamer, playtester): primul rol într-un turneu", role_more: "Fiecare rol în plus al aceleiași persoane valorează jumătate din cel dinainte",
    mapper: "Mapper: o hartă în pool", host: "Gazdă",
  },
};

// ---- additions: owner text editing, calendar, mini cups, rules page ----
Object.assign(TEXT.en, {
  edit_texts: "Edit texts", edit_texts_on: "Editing", edit_texts_hint: "Click any text on the page to change it", edit_text: "Edit text", reset_text: "Reset to default",
  nav_calendar: "Calendar", sub_calendar: "Every tournament by date. Mini cups are marked.", nav_minicups: "Mini cups", sub_minicups: "Small, quick tournaments between the big ones.",
  upcoming: "Upcoming", past: "Past", mini_only: "Mini cups only", today: "Today", all_tournaments_cal: "All tournaments", no_mini: "No mini cups yet.", th_winner: "Winner", more_n: (n) => `+${n} more`,
  ranges_h: "Rank ranges", ranges_players: "Rank", host_one: "Want to run one?", rules_toc: "On this page",
});
Object.assign(TEXT.ro, {
  edit_texts: "Editează", edit_texts_on: "Editezi", edit_texts_hint: "Apasă pe orice text din pagină ca să îl schimbi", edit_text: "Editează textul", reset_text: "Revino la original",
  nav_calendar: "Calendar", sub_calendar: "Toate turneele pe zile. Mini cup-urile sunt marcate.", nav_minicups: "Mini cup-uri", sub_minicups: "Turnee mici și rapide între cele mari.",
  upcoming: "Urmează", past: "Încheiate", mini_only: "Doar mini cup-uri", today: "Azi", all_tournaments_cal: "Toate turneele", no_mini: "Încă nu sunt mini cup-uri.", th_winner: "Câștigător", more_n: (n) => `+${n} în plus`,
  ranges_h: "Intervale de rank", ranges_players: "Rank", host_one: "Vrei să organizezi unul?", rules_toc: "Pe această pagină",
});
Object.assign(CIRCUIT.en, {
  ranges: ["Rank ranges", "Your osu! rank at the start of the season places you in one of four ranges. It stays locked for the whole season, even if your rank changes. Each range has its own table and its own final."],
  finals: ["Finals", "The top 4 of each range (16 players in total) play a single-elimination bracket stage at the end of the season: two semifinals and a final. Prizes are announced by the staff before the finals."],
  mini_page: ["Mini cups", [
    "Mini cups are small, quick tournaments played between the big ones. They give everyone a reason to play often, and a low-pressure way to try a bracket for the first time.",
    "They are listed in the calendar with a Mini cup tag and, like every tournament, can earn Circuit points. The staff set how much a mini cup is worth; you can see it on the tournament's page.",
  ], "Want to run one?", "Talk to the staff on Discord and the mini cup will be added to the calendar."],
});
Object.assign(CIRCUIT.ro, {
  ranges: ["Intervale de rank", "Rankul tău osu! de la începutul sezonului te pune într-unul dintre cele patru intervale. Rămâne blocat tot sezonul, chiar dacă rankul se schimbă. Fiecare interval are propriul clasament și propria finală."],
  finals: ["Finala", "Primii 4 din fiecare interval (16 jucători în total) joacă la finalul sezonului o fază eliminatorie directă: două semifinale și o finală. Premiile sunt anunțate de staff înainte de finale."],
  mini_page: ["Mini cup-uri", [
    "Mini cup-urile sunt turnee mici și rapide, jucate între cele mari. Dau tuturor un motiv să joace des și o cale fără presiune de a încerca un bracket pentru prima dată.",
    "Apar în calendar cu eticheta Mini cup și, ca orice turneu, pot aduce puncte în Circuit. Staff-ul stabilește cât valorează un mini cup; vezi asta pe pagina turneului.",
  ], "Vrei să organizezi unul?", "Vorbește cu staff-ul pe Discord și mini cup-ul va fi adăugat în calendar."],
});

// ---- additions: popup, calendar of matches, mini cup page, home before the season ----
Object.assign(TEXT.en, {
  close: "Close", news_from_staff: "News from the staff",
  sub_calendar: "Every match by day. Mini Cups are highlighted.",
  n_matches: (n) => (n === 1 ? "1 match" : `${n} matches`), upcoming_matches: "Next matches", matches_on: (d) => `Matches on ${d}`,
  no_matches_day: "No matches on this day.", no_matches_soon: "No matches are scheduled yet. They appear here as soon as a tournament publishes its schedule.",
  tba: "TBA", tz_note: "Times are shown in your time zone.", watch: "Watch", result: "Result", clear_day: "Show the next matches",
  next_minicup: "Next Mini Cup", mini_about: "How Mini Cups work", mini_stages_one_day: "4 stages, one day", mini_cup_day: "Mini Cup day",
  in_days: (n) => (n <= 0 ? "today" : n === 1 ? "tomorrow" : `in ${n} days`), mini_tag_big: "Mini Cup",
  pre_h: "Get ready for the season", pre_text: "The standings open on 1 January. Until then, every tournament is a chance to warm up: here is what is coming.",
  pre_next: "Next tournaments", pre_rules: "See how points work", mini_facts_h: "At a glance",
  mini_upcoming_none: "The next Mini Cup has not been scheduled yet.",
});
Object.assign(TEXT.ro, {
  close: "Închide", news_from_staff: "Noutăți de la staff",
  sub_calendar: "Fiecare meci pe zile. Mini Cup-urile sunt evidențiate.",
  n_matches: (n) => (n === 1 ? "1 meci" : `${n} meciuri`), upcoming_matches: "Următoarele meciuri", matches_on: (d) => `Meciuri pe ${d}`,
  no_matches_day: "Nu sunt meciuri în această zi.", no_matches_soon: "Nu sunt meciuri programate încă. Apar aici imediat ce un turneu publică programul.",
  tba: "Va fi anunțat", tz_note: "Orele sunt afișate în fusul tău orar.", watch: "Urmărește", result: "Rezultat", clear_day: "Arată următoarele meciuri",
  next_minicup: "Următorul Mini Cup", mini_about: "Cum funcționează Mini Cup-urile", mini_stages_one_day: "4 etape, o singură zi", mini_cup_day: "Ziua Mini Cup-ului",
  in_days: (n) => (n <= 0 ? "azi" : n === 1 ? "mâine" : `în ${n} zile`), mini_tag_big: "Mini Cup",
  pre_h: "Pregătește-te pentru sezon", pre_text: "Clasamentul se deschide pe 1 ianuarie. Până atunci, fiecare turneu e o ocazie de încălzire: iată ce urmează.",
  pre_next: "Următoarele turnee", pre_rules: "Vezi cum se strâng punctele", mini_facts_h: "Pe scurt",
  mini_upcoming_none: "Următorul Mini Cup nu a fost programat încă.",
});
Object.assign(CIRCUIT.en, {
  cup: {
    title: "Mini Cups",
    intro: "A Mini Cup is a one-day 1v1 tournament that the community plays every month. You sign up, you get a random seed, and by the end of the evening one player has won it. Every match is against another Romanian, so there is nowhere to hide.",
    format_h: "Format",
    format: [
      "1v1 tournament.",
      "All the brackets are played in the same day.",
      "Seeds are random, so anyone can meet anyone.",
      "There is no limit to the number of players.",
      "It happens every month.",
    ],
    points_h: "Circuit points",
    points: "Mini Cups award extra points to the Circuit, on top of everything a normal tournament gives. Every match you win is worth +2 points and winning the whole cup is worth +5 more. It is more than usual because every match is a head-to-head against another Romanian.",
    stream_h: "Streams and hosting",
    stream: "Matches are streamed and hosted automatically by an osu! bot, so the lobbies start on time and you only have to show up and play.",
    help_h: "If something goes wrong",
    help: "If anything goes wrong during a match, contact the mods on Discord and they will sort it out.",
    sched_h: "Schedule",
    sched: "The set schedule for the four stages is TBA.",
    stages: ["Round of 16", "Quarterfinals", "Semifinals", "Finals"],
    facts: [["Type", "1v1"], ["Played", "One day"], ["Seeding", "Random"], ["Players", "No limit"], ["When", "Every month"], ["Circuit", "Extra points"], ["Stream", "Yes, autohosted"]],
  },
});
Object.assign(CIRCUIT.ro, {
  cup: {
    title: "Mini Cup-uri",
    intro: "Un Mini Cup este un turneu 1v1 de o singură zi, pe care comunitatea îl joacă în fiecare lună. Te înscrii, primești un seed aleatoriu, iar până seara un jucător îl câștigă. Fiecare meci este împotriva unui alt român, deci nu ai unde să te ascunzi.",
    format_h: "Format",
    format: [
      "Turneu 1v1.",
      "Toate bracketurile se joacă în aceeași zi.",
      "Seed-urile sunt aleatorii, deci oricine poate întâlni pe oricine.",
      "Nu există limită de jucători.",
      "Are loc în fiecare lună.",
    ],
    points_h: "Puncte în Circuit",
    points: "Mini Cup-urile oferă puncte în plus în Circuit, peste tot ce oferă un turneu obișnuit. Fiecare meci câștigat valorează +2 puncte, iar câștigarea întregii cupe aduce încă +5. E mai mult decât de obicei, pentru că fiecare meci este față în față cu un alt român.",
    stream_h: "Stream și găzduire",
    stream: "Meciurile sunt transmise și găzduite automat de un bot osu!, deci lobby-urile încep la timp și tu doar vii și joci.",
    help_h: "Dacă apare o problemă",
    help: "Dacă ceva nu merge în timpul unui meci, contactează moderatorii pe Discord și o rezolvă ei.",
    sched_h: "Program",
    sched: "Programul stabilit pentru cele patru etape va fi anunțat.",
    stages: ["Optimi", "Sferturi", "Semifinale", "Finala"],
    facts: [["Tip", "1v1"], ["Se joacă", "O singură zi"], ["Seed", "Aleatoriu"], ["Jucători", "Fără limită"], ["Când", "În fiecare lună"], ["Circuit", "Puncte în plus"], ["Stream", "Da, găzduit automat"]],
  },
});

Object.assign(TEXT.en, { docs_commands_h: "Commands and features", docs_commands_sub: "The full reference, the same as /help in Discord. Command names are in English everywhere." });
Object.assign(TEXT.ro, { docs_commands_h: "Comenzi și funcții", docs_commands_sub: "Referința completă, aceeași cu /help pe Discord. Numele comenzilor sunt în engleză peste tot." });

Object.assign(TEXT.en, { finished_matches: "Finished matches", no_results_yet: "No finished matches yet.", matches_of_the_day: "Matches of the day" });
Object.assign(TEXT.ro, { finished_matches: "Meciuri încheiate", no_results_yet: "Încă nu sunt meciuri încheiate.", matches_of_the_day: "Meciurile zilei" });
