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

## Settings in the bot's `.env` (all optional)

- `WEB_CACHE_SECONDS` (default 60): how long results are reused.
- `WEB_ALLOW_ORIGIN` (default `*`): the CORS header, only needed if the site
  is ever served from another domain than the API.

## Files

- `index.html`: home (numbers, top players, latest tournaments, season).
- `leaderboard.html`: skill-rating leaderboard (search, tier filter, sortable).
- `player.html?id=<osu id>`: profile: rating, best scores, tournaments, circuit points and ledger.
- `tournaments.html` and `tournament.html?id=<id>`: all tournaments; one tournament with lineup, matches and links.
- `circuit.html`, `rules.html`: circuit standings and rules.
- `stats.html`: scene statistics.
API routes added for these: `/api/v1/leaderboard`, `/player/{id}`, `/tournaments/{id}`, `/stats`.
- `dev_server.py`: the local preview (not deployed).
- `assets/app.js`: all the logic. Values from the API are inserted as text,
  never as HTML.

## Design notes

- Neutral, quiet interface (dark and light). The Romanian identity is only the club logo and a thin tricolour stripe above the header.
- Font: Fira Sans, self-hosted as subset WOFF files in `assets/fonts/` (SIL OFL, licence text next to them), so the site loads nothing from third parties.
- Language: Romanian for Romanian browsers, English otherwise; the RO/EN button remembers the choice. Every string lives in `TEXT` in `assets/app.js`; the per-event sentences the bot sends in English are translated by `detail()` in the same file, so if you change a `detail=` text in `utils/circuit.py`, update `detail()` too.
