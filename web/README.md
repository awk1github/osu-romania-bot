# osu!Romania website

Static pages (no build step) that show the circuit table, every player's
points with match links, the rules and the tournament list. The data comes
from the bot's read-only routes under `/api/v1/` (see `utils/web_api.py`).

## Look at it on your computer first

```
python web/dev_server.py                          # made-up demo data
python web/dev_server.py --api http://localhost:8085   # a bot running locally
```

Then open http://localhost:8000. It needs only Python, not the bot or a
server. Edit the files in `web/` and reload the page to see changes (the
preview never caches them). The demo data is invented (players,
tournaments and matches) and only shows how a full season looks. The
button in the top right switches between dark and light.

## Deploy (Coolify, nginx on the host)

1. **Bot:** nothing new to deploy except this update. Make sure the bot's
   web server port (`OAUTH_PORT`, 8085 in the Dockerfile) is published on
   the host only: in Coolify → the bot → *Ports Mappings* →
   `127.0.0.1:8085:8085`. If it is already published for the osu! login,
   keep it as it is and use that port below.
2. **Site:** Coolify → new resource → the same GitHub repository, branch
   `dev` (or `main` later), *Base Directory* `/web`, build pack
   *Dockerfile*, *Ports Exposes* `80`, *Ports Mappings*
   `127.0.0.1:8090:80`, no domain (the proxy in Coolify is off).
3. **nginx on the host:** copy `nginx-host.example.conf`, change the port
   numbers if yours differ, enable it, reload nginx and add HTTPS.
4. **DNS:** an `A` record for the subdomain pointing at the VPS.

Check: `https://your-subdomain/api/v1/circuit` shows JSON, and the site
shows the table.

## Testing with made-up data

An empty local database shows an empty site. `tools/seed_demo.py` fills it with invented data, so the
real code (rating fit, circuit engine, API) runs on something big:

    python tools/seed_demo.py --circuit-preview     # 120 Romanian players, ~155 tournaments, ~80,000 scores
    python tools/seed_demo.py --force               # run again: replace what it made earlier

`--circuit-preview` pretends it is mid-April 2027 so Season 1 already has points; without it the data ends
today and the Circuit stays empty until 1 January. The script refuses to touch a database that already has
tournaments unless `--force` is given. Names, ids, scores and maps are fake (avatars and map titles will
not load). Make sure `GUILD_ID` in your `.env` is the server id the script prints.

## Settings in the bot's `.env`

- `WEB_CACHE_SECONDS` (default 60): how long results are reused.
- `WEB_ALLOW_ORIGIN` (default `*`): CORS header, only if the site is served from another domain than the API.
- Editing from the site (all four are needed, otherwise the login button stays hidden):
  `DISCORD_CLIENT_ID`, `DISCORD_CLIENT_SECRET` (Discord developer portal, OAuth2; add the redirect
  `<WEB_PUBLIC_URL>/api/v1/auth/callback`), `WEB_SESSION_SECRET` (any long random text), `WEB_PUBLIC_URL`
  (e.g. `https://osuro.alphara.art`; for a local test `http://localhost:8000`).
- `WEB_EDITOR_ROLE_IDS`: comma-separated role ids that may edit besides server administrators.
- `WEB_OWNER_IDS`: extra ids (besides the server owner) who may edit the site's texts.
- `WEB_STAFF_ROLE_IDS`: roles shown on the staff list (default: the tournament staff role).

Who can edit is checked on every request against the live Discord roles; changes are limited to the
fields the forms offer.

## Editing texts (owner)

The server owner sees an **Edit texts** button in the header. With it on, a click on any text of the
site (titles, the circuit page, docs, about) opens an editor; **Save** changes it for everyone, **Reset to
default** returns the original. Changes are stored per language in the `site_text` table.
Mini cups are recognised by the words "mini cup" in a tournament's name or series.

## Community links

`assets/config.js` holds the Discord invite, the YouTube channel, the GitHub page and any extra
buttons. An empty address hides that button.

## Files

- Pages: `index.html` (home), `news.html`, `circuit.html` (circuit hub), `standings.html`, `rules.html`, `calendar.html`, `minicups.html`,
  `leaderboard.html`, `player.html?id=`, `tournaments.html`, `tournament.html?id=` (editors see an edit panel),
  `mappools.html`, `mappool.html?id=`, `stats.html` (scene and server tabs), `docs.html`, `about.html`.
- `assets/core.js`: language, texts, helpers, API calls. `assets/texts.js`: further texts and the docs (RO/EN).
  `assets/chrome.js`: header, login, footer. `assets/pages.js`: every page. Values from the API are inserted as text, never as HTML.
- `dev_server.py`: local preview with demo data and a fake login (`python web/dev_server.py`; `--api URL` forwards to the real bot).

## Design notes

- Neutral, quiet interface (dark and light). The Romanian identity is only the club logo and a thin tricolour stripe above the header.
- Font: DM Sans, self-hosted as subset WOFF files in `assets/fonts/` (SIL OFL, licence text next to them), so the site loads nothing from third parties.
- Language: Romanian for Romanian browsers, English otherwise; the RO/EN button remembers the choice. Every string lives in `TEXT` in `assets/core.js` and `assets/texts.js`; the per-event sentences the bot sends in English are translated by `detail()` in `core.js`, so if you change a `detail=` text in `utils/circuit.py`, update `detail()` too.
