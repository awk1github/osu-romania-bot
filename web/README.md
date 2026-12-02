# osu!Romania website

Static pages (no build step) that show the circuit table, every player's
points with match links, the rules and the tournament list. The data comes
from the bot's read-only routes under `/api/v1/` (see `utils/web_api.py`).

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

- `index.html`: circuit table with category tabs.
- `player.html?id=<osu id>`: one player's points and ledger.
- `rules.html`, `tournaments.html`.
- `assets/app.js`: all the logic. Values from the API are inserted as text,
  never as HTML.
