// The frame around every page: header with navigation, login, language and theme, and the footer.

const CFG = Object.assign({ discord: "", youtube: "", github: "", links: [] }, window.OSURO_CONFIG || {});
const AUTH = { enabled: false, logged_in: false, can_edit: false, name: "", avatar: null };
const authReady = fetch(`${API}/auth/me`, { credentials: "same-origin" })
  .then((r) => (r.ok ? r.json() : null)).then((d) => { if (d) Object.assign(AUTH, d); }).catch(() => {});

// which menu entry is lit on which page
const ACTIVE = {
  home: "home", news: "news", circuit: "circuit", standings: "circuit", rules: "circuit",
  leaderboard: "leaderboard", player: "leaderboard", tournaments: "tournaments", tournament: "tournaments",
  mappools: "mappools", mappool: "mappools", stats: "stats", docs: "more", about: "more",
};

function icon(path) {
  const ns = "http://www.w3.org/2000/svg";
  const svg = document.createElementNS(ns, "svg");
  svg.setAttribute("viewBox", "0 0 24 24"); svg.setAttribute("aria-hidden", "true");
  const p = document.createElementNS(ns, "path");
  p.setAttribute("d", path); p.setAttribute("fill", "none"); p.setAttribute("stroke", "currentColor");
  p.setAttribute("stroke-width", "2"); p.setAttribute("stroke-linecap", "round"); p.setAttribute("stroke-linejoin", "round");
  svg.append(p);
  return svg;
}
const HOME_ICON = "M3 11.5 12 4l9 7.5M5 10v10h5v-6h4v6h5V10";

function buildHeader() {
  const slot = $("#site-header");
  if (!slot) return;
  const here = ACTIVE[page] || "";
  const link = (key, href, text, cls) => h("a", { href, class: cls, "aria-current": here === key ? "page" : null }, text);
  const nav = h("nav", {},
    link("home", "index.html", [icon(HOME_ICON), T.nav_home], "big"),
    link("circuit", "circuit.html", T.nav_circuit, "big"),
    link("news", "news.html", T.nav_news, "big"),
    h("span", { class: "sep", "aria-hidden": "true" }),
    link("leaderboard", "leaderboard.html", T.nav_leaderboard),
    link("tournaments", "tournaments.html", T.nav_tournaments),
    link("mappools", "mappools.html", T.nav_mappools),
    link("stats", "stats.html", T.nav_stats));

  const more = h("div", { class: "moremenu" });
  const btn = h("button", { type: "button", class: "morebtn", "aria-expanded": "false", "aria-current": here === "more" ? "page" : null }, T.nav_more, h("span", { class: "caret", "aria-hidden": "true", text: "▾" }));
  const menu = h("div", { class: "menu" },
    h("a", { href: "docs.html", text: T.nav_docs }),
    h("a", { href: "about.html", text: T.nav_about }),
    CFG.github ? h("a", { href: CFG.github, target: "_blank", rel: "noopener" }, T.nav_github, external()) : null);
  btn.onclick = (e) => { e.stopPropagation(); const open = !more.classList.contains("open"); more.classList.toggle("open", open); btn.setAttribute("aria-expanded", String(open)); };
  document.addEventListener("click", () => { more.classList.remove("open"); btn.setAttribute("aria-expanded", "false"); });
  document.addEventListener("keydown", (e) => { if (e.key === "Escape") more.classList.remove("open"); });
  more.append(btn, menu);
  nav.append(more);

  const dark = () => (document.documentElement.dataset.theme ? document.documentElement.dataset.theme === "dark" : matchMedia("(prefers-color-scheme: dark)").matches);
  const theme = h("button", { class: "theme", type: "button", "aria-label": LANG === "ro" ? "Comută între modul întunecat și luminos" : "Switch between dark and light" });
  const paintTheme = () => { theme.textContent = dark() ? "☀" : "☾"; };
  theme.onclick = () => {
    const next = dark() ? "light" : "dark";
    document.documentElement.dataset.theme = next;
    try { localStorage.setItem("osuro-theme", next); } catch {}
    paintTheme();
  };
  paintTheme();
  const lang = h("button", { class: "theme lang", type: "button", text: LANG === "ro" ? "EN" : "RO", "aria-label": LANG === "ro" ? "Switch to English" : "Treci pe română", title: LANG === "ro" ? "Switch to English" : "Treci pe română" });
  lang.onclick = () => { try { localStorage.setItem("osuro-lang", LANG === "ro" ? "en" : "ro"); } catch {} location.reload(); };
  const account = h("div", { class: "account", id: "account" });

  slot.replaceChildren(h("div", { class: "wrap" },
    h("a", { class: "brand", href: "index.html", "aria-label": "osu!Romania" }, h("img", { src: "assets/logo.png", alt: "", width: 32, height: 32 }), h("span", { text: "osu!Romania" })),
    nav, h("div", { class: "right" }, account, lang, theme)));

  authReady.then(() => paintAccount(account));
}

function paintAccount(box) {
  if (!AUTH.enabled) return;
  if (!AUTH.logged_in) {
    const next = location.pathname.replace(/^\/+/, "/") + location.search;
    box.replaceChildren(h("a", { class: "btn small", href: `${API}/auth/login?next=${encodeURIComponent(next || "/")}`, title: T.login_title, text: T.login }));
    return;
  }
  const out = h("button", { class: "btn small", type: "button", text: T.logout });
  out.onclick = async () => { try { await send("POST", "/auth/logout"); } catch {} location.reload(); };
  paint(box,
    AUTH.avatar ? h("img", { class: "me", src: AUTH.avatar, alt: "", width: 28, height: 28 }) : null,
    h("span", { class: "who-name", text: AUTH.name }),
    AUTH.can_edit ? h("span", { class: "tag editor", text: T.editor }) : null,
    out);
}

function buildFooter() {
  const slot = $("#site-footer");
  if (!slot) return;
  slot.replaceChildren(h("div", { class: "wrap" },
    h("span", { text: T.footer }),
    h("span", { class: "flinks" },
      h("a", { href: "docs.html", text: T.nav_docs }), h("a", { href: "about.html", text: T.nav_about }),
      CFG.github ? h("a", { href: CFG.github, target: "_blank", rel: "noopener", text: "GitHub" }) : null),
    h("span", { id: "stamp" })));
}

// Smooth reveal of sections as they scroll into view (not when the visitor prefers less motion).
function reveal(root = document) {
  const els = [...root.querySelectorAll(".reveal:not(.in)")];
  if (!("IntersectionObserver" in window) || matchMedia("(prefers-reduced-motion: reduce)").matches) {
    els.forEach((e) => e.classList.add("in"));
    return;
  }
  const io = new IntersectionObserver((entries) => entries.forEach((en) => {
    if (en.isIntersecting) { en.target.classList.add("in"); io.unobserve(en.target); }
  }), { threshold: 0.12, rootMargin: "0px 0px -6% 0px" });
  els.forEach((e) => io.observe(e));
}

// A short message at the bottom of the screen.
function toast(text, bad) {
  let box = $("#toasts");
  if (!box) { box = h("div", { id: "toasts", role: "status", "aria-live": "polite" }); document.body.append(box); }
  const item = h("div", { class: "toast" + (bad ? " bad" : ""), text });
  box.append(item);
  setTimeout(() => item.remove(), bad ? 6000 : 3000);
}

buildHeader();
buildFooter();
applyI18n();
document.title = `${T["nav_" + page] || (page === "tournament" ? T.nav_tournaments : page === "mappool" ? T.nav_mappools : page === "standings" ? T.nav_standings : "")} · osu!Romania`.replace(/^ · /, "");
