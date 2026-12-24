# Add this to your project

Paste everything below the line into the brief of any project. It is complete by itself.

---

## Status page for my homelab monitor

My homelab monitor (Lanternkeep) reads one JSON page from every project. Build that page into this project.

**Address:** `GET /.well-known/homelab-status.json`, on the project's normal web server and port, without a login.

**Reply:** HTTP 200 with `Content-Type: application/json`, also when the project is in trouble. Example with every useful field:

```json
{
  "contract": 1,
  "id": "magpie",
  "name": "Magpie",
  "description": "Watches game prices",
  "version": "1.2.0",
  "status": "degraded",
  "summary": "Prices are 9 hours old",
  "generated_at": "2026-12-24T16:05:00Z",
  "links": [{ "label": "Open Magpie", "url": "http://192.168.1.20:6247/" }],
  "checks": [
    {
      "id": "price-sync",
      "label": "Price updates",
      "status": "degraded",
      "message": "The price service is not responding",
      "affects": "New deals may be missed",
      "try": "Wait an hour, then check the API key in Settings",
      "checked_at": "2026-12-24T16:00:00Z",
      "valid_for": 7200,
      "level": "minor"
    }
  ],
  "metrics": [{ "id": "disk", "label": "Disk used", "value": 40, "max": 100, "unit": "GB" }],
  "look": { "building": "tower", "colour": "#d9822b" }
}
```

**Fields**

- Required: `contract` (always the number 1), `id`, `name`, `status`. In a check: `id`, `label`, `status`. In a metric: `id`,
  `label`, `value` (a number, not text). Leave out any other field you have nothing for.
- `status` is `ok`, `degraded` (works, but not fully), `down` or `unknown`. Nothing else.
- Every `id` is short, unique in its list and never changes. At most 50 checks, 50 metrics and 10 links.
- Times are ISO 8601 with a time zone. `checked_at` is when the result was really found, not when the page was made.
- `valid_for` is in seconds: about twice the time between two runs of that check, so a check that silently stopped is noticed.
- At most 60 characters for `name`, 80 for a `label`, 20 for a `unit`, 300 for other texts.

**Rules**

1. Choose checks that matter to me as the user: does the main job still run, is the data fresh, did the last backup work,
   do the services it needs answer. Three to six is plenty.
2. Every check that isn't `ok` says in simple words what happened (`message`), what it affects and what I can try. No error codes.
3. Report what the project already knows. Never call another service or do slow work to answer this page. Answer within a
   second; it is asked every minute.
4. Say `unknown` when something was never checked. Never `ok` as a default, and never `ok` when the check itself crashed.
5. One failing check must not break the page: catch its error and report that check as `unknown`.
6. Never include secrets, tokens, personal data, private links, file paths or error traces.
7. No redirect to a login page. Optional protection: if the setting `HOMELAB_STATUS_TOKEN` is filled in, answer HTTP 401
   unless the request has the header `Authorization: Bearer <that token>`. Compare it in constant time.

**No web server?** A script or scheduled job sends the same JSON with `POST` to a private link when it finishes, also when it
fails. The link comes from a setting, never from the code: `curl -fsS -m 10 --retry 3 -X POST --data-binary @status.json "$LANTERNKEEP_LINK"`

**Tests to write:** the normal reply; one check failing; one check crashing (the page still answers, with `unknown`); the token
missing, wrong and right; no secrets in the reply.

**Done when** the project's README names the address and the optional token, and my monitor's tester accepts the page:
`sudo lanternkeep-test-contract http://127.0.0.1:PORT`, or **Settings → Contract tester**.
