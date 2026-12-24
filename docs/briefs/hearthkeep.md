# Brief for Hearthkeep: a status page for the homelab monitor

Give this to Claude Code in the Hearthkeep repository, together with the text of
[ADD-TO-YOUR-PROJECT.md](../ADD-TO-YOUR-PROJECT.md). Based on reading Hearthkeep's code on 24 December 2026. Check it against
the current code first. `kit/examples/status_page.go` of Lanternkeep shows the shape in Go.

**Goal:** `GET /.well-known/homelab-status.json` tells how the panel, Docker, the game servers and the backups are doing.

**Where:** next to `/readyz` in `internal/app/app.go`, before the route that serves the web page for every other address. Otherwise
the monitor gets that page instead of JSON. Keep `/healthz` and `/readyz` as they are.

| Check | From | Notes |
|---|---|---|
| `database`, "Database" | the same test as `/readyz` | `down` if it fails |
| `agent`, "Server control" | the same test as `/readyz` | `down`: servers can't be started or stopped |
| `docker`, "Docker" | the same test as `/readyz` | `down` when unreachable. `/readyz` still answers 200 then, so this is new information |
| `servers`, "Game servers" | the state of each instance | `degraded` if one crashed or keeps crashing. A server that was stopped on purpose, or sleeps, is fine. Say how many, not which |
| `backups`, "Backups" | the backup store | `degraded` when the newest backup of a scheduled server failed or is too old. Leave it out if no backups are scheduled |

- **Status:** the worst of `database`, `agent` and `docker`. Otherwise `degraded` if anything is. `summary` such as "3 servers are running".
- **Metrics:** servers running, players online if already known, disk used by servers.
- **Speed:** the tests of `/readyz` may take 3 seconds. Keep one result for 15 seconds, so many requests cost nothing, and use its
  time as `checked_at`.
- **Privacy:** no server names, player names, addresses or crash messages. The panel can be reachable from the internet
  through its https setup, so **require the token there**: without `HOMELAB_STATUS_TOKEN`, answer only on the home network and
  Tailscale, and 404 elsewhere.
- **Wording:** in Hearthkeep's translation files.
- `look`: `{ "building": "forge" }`.
- Hearthkeep already sends its own crash and backup messages to Discord. Give `servers` and `backups` the level `minor`, so you
  don't hear everything twice.

**Afterwards in Lanternkeep:** add it as "A project that describes itself" with `http://127.0.0.1:8420` and the token, then archive
the simple "Hearthkeep" project. Or open the simple project and add a **Status page** check, to keep one card.
