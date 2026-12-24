# The project contract

A project tells Lanternkeep about itself with one small JSON page. Lanternkeep reads that page every minute and makes the
card, the checks and the numbers from it. Nothing in Lanternkeep has to change for a new project.

**The address:** `/.well-known/homelab-status.json` on the project's own web server. There is no product name in it, so a
rename of Lanternkeep never breaks a project.

**The smallest page that works:**

```json
{ "contract": 1, "id": "magpie", "name": "Magpie", "status": "ok" }
```

To build one, see [Add this to your project](ADD-TO-YOUR-PROJECT.md). To check one, open **Settings → Contract tester**, or
type this on the server:

```bash
sudo lanternkeep-test-contract http://127.0.0.1:8090
```

## Rules

1. **Always answer with HTTP 200**, also when the status is `down`. "I run, but I'm broken" is something else than "I don't
   answer".
2. **Answer within 5 seconds, with 64 KB at most.** Report what the project already knows. Don't start slow work for it.
3. **No secrets or personal data.** Everything on this page can be shown on a screen.
4. **No redirects and no login page.** They are not followed. To protect the page, use a token.
5. **An unsure project says `unknown`.** Never `ok` because nothing was checked.

## All fields

Only the fields in **bold** are required. Lanternkeep ignores fields it doesn't know.

| Field | Meaning |
|---|---|
| **`contract`** | Always `1` |
| **`id`** | A short name that never changes, 64 characters at most |
| **`name`** | The name on the card, 60 characters at most |
| **`status`** | `ok`, `degraded` (works, but not fully), `down` or `unknown` |
| `summary` | One sentence for a person, such as "Prices are 9 hours old" |
| `description`, `version` | What the project is, and its own version |
| `generated_at` | When this page was made. Reveals a frozen page, and corrects a wrong clock |
| `links` | At most 10, each with `label` and `url`. The first one becomes the **Open** button |
| `checks` | At most 50, see below |
| `metrics` | At most 50 numbers: **`id`**, **`label`**, **`value`**, and optionally `unit` and `max` |
| `look` | `building` (a style name) and `colour` (such as `#d9822b`) for the village on the home page. Buildings: `cottage`, `tower`, `barn`, `mill`, `inn`, `forge`, `library`, `house`, `hall`. Any other name gets an automatic one, and the owner can always choose something else |

Each item in `checks`:

| Field | Meaning |
|---|---|
| **`id`**, **`label`**, **`status`** | As above. An `id` is used once per list and never changes |
| `message` | What happened: "The last backup failed" |
| `affects` | What doesn't work because of it: "Today's changes aren't saved elsewhere" |
| `try` | What the owner can do: "Free some space, then press Back up now" |
| `checked_at` | When this was really checked |
| `valid_for` | Seconds after `checked_at` that the result is worth something. After that it shows as Unknown |
| `level` | `urgent` or `minor`, a suggestion for alerts |

Times need a time zone, such as `2026-12-24T16:00:00Z`. Texts are 300 characters at most; labels and names are shorter.
The exact rules are in the [JSON Schema](../app/contract/v1.schema.json).

## What Lanternkeep makes of it

| What happens | What you see |
|---|---|
| A check is worse than the project's own `status` | The worst one counts |
| No answer, twice in a row | Down, and all its parts Unknown |
| An answer that isn't a correct page | Unknown, with what is wrong |
| A required field is wrong | The whole page is refused, because a half-understood page could hide a problem |
| An optional field is wrong | Only that field is left out. The tester tells you |
| `generated_at` is more than 10 minutes old | Unknown: the page is frozen |
| A check or number appears or disappears | It appears or disappears on the card, which says so for a week |
| Another `id` answers at the address | Unknown, and you are asked about it |

## Token

A project may ask for a token. Lanternkeep sends it as `Authorization: Bearer <token>`. It is stored encrypted, sent only to
the address it was made for, and never written in a project file. The project answers HTTP 401 if the token is missing or
wrong.

## Sending instead of answering

A script or scheduled job has no web server. It can send the same JSON to its private link when it finishes. See
`kit/examples/report.sh`. What it said stays true until its next call is late.

## Versions

- New optional fields can be added to version 1 at any time. Old projects keep working, and old copies of Lanternkeep ignore them.
- Only a change that would break projects makes a version 2. Lanternkeep then reads both, for good. Saved replies of every
  version are tested with each change, in `tests/contract/`.
- A page with a newer version than Lanternkeep knows shows "Update Lanternkeep".
