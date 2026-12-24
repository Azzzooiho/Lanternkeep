# Brief for Magpie: a status page for the homelab monitor

Give this to Claude Code in the Magpie repository, together with the text of
[ADD-TO-YOUR-PROJECT.md](../ADD-TO-YOUR-PROJECT.md). Based on reading Magpie's code on 24 December 2026. Check it against the
current code first.

**Goal:** `GET /.well-known/homelab-status.json` tells what the Health page already knows, without a login.

**Where:** a new route next to `/alive` in `magpie/web/app.py`. Reuse `magpie/core/health.py` (`jobs`, `sources`, `last_backup`,
`database_mb`). Don't write a second set of rules for what counts as a problem.

| Check | From | Notes |
|---|---|---|
| `worker`, "Background work" | `worker.alive` | `down` if it stopped. Then no price is updated |
| One per job, such as "Price updates" | `health.jobs` | `fine` and `running` are `ok`; `late` and `trouble` are `degraded`; `waiting` is `unknown`. `checked_at` is `last_at` |
| One per price source in use | `health.sources` | `trouble` is `degraded`. `resting` is `ok` with a message, because the source asked for a pause. Leave `unused` out |
| `backup`, "Last backup" | `health.last_backup` | `degraded` when older than two days, `unknown` when there is none |

- **Status:** `down` if the worker stopped, otherwise the worst check. `summary`: one sentence about the worst one, or "Prices are up to date".
- **Metrics:** games watched, database size in MB.
- **Leave out alert channels.** They belong to a user account, and a page without a login must not reveal them. Also never
  include `detail`, account names, or which games are watched.
- **Wording:** use Magpie's own locale file.
- Keep the local-network rule that already applies to every page. Add the optional `HOMELAB_STATUS_TOKEN`.
- `look`: `{ "building": "tower" }`.

**Afterwards in Lanternkeep:** add it as "A project that describes itself" with `http://127.0.0.1:6247`, then archive the simple
"Magpie" project. Or open the simple project, choose **Add a check** and then **Status page**, to keep everything on one card.
