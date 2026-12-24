# Project files

Every project has one small text file in `/var/lib/lanternkeep/projects`, for example `magpie.toml`:

```toml
name = "Magpie"
group = "Games"
link = "http://192.168.1.20:6247/"

[[checks]]
id = "web-page"
type = "web"
label = "Web page"
every = "1m"
url = "http://127.0.0.1:6247/alive"
affects = "New deals won't arrive."
```

**The file decides what is watched. The database remembers what happened.**

- Changes in the browser are written to the file. Your own comments in it stay.
- Changes to the file are picked up within 30 seconds, without a restart.
- A mistake in the file changes nothing: the last good version keeps running, and the project's page says what to fix.
- If a file changes while you have its form open, your form isn't saved over it. You are told, and can look first.
- Deleting a file archives the project. Its history stays.
- A file that names a new address waits until you approve that address in the browser. This way, someone who can only
  change a file can't make the app contact other machines.

Files belong to the app's own user, so edit them with `sudo`.

## Settings for each check

| Field | For | Meaning |
|---|---|---|
| `id`, `type`, `label` | all | A short fixed name, `contract`, `web` or `heartbeat`, and the title you see |
| `affects` | all | What stops working when this fails, in your own words |
| `every` | `contract`, `web` | How often to check, such as `30s`, `1m` or `1h` |
| `url` | `contract` | The address of the project, or of its status page |
| `expect_id` | `contract` | The `id` the project must have, so another project at the same address is noticed |
| `any_certificate` | `contract` | `true` accepts any https certificate |
| `url`, `text` | `web` | The address, and text the page must contain |
| `codes`, `slow_ms`, `timeout` | `web` | Accepted answers (`200-399`), when it counts as slow, and seconds to wait |
| `period`, `grace` | `heartbeat` | How often the job runs, and how much later it may report |

At the top of the file, `depends_on = ["router"]` names the files (without `.toml`) of the projects it needs.

`alerts = "minor"` decides how loud this project is: `urgent` (right away), `minor` (once a day) or `off`. Without it, "down" is
urgent and the rest is minor, unless the project suggests something else.

Checks and numbers that a project reports by itself are not in its file. They come and go with what it says.

Private links and tokens are never in these files. They are entered or made in the browser.

## Going back

Each change made in the browser keeps what the file said before. You find it on the project's page under **Earlier settings**.
Changes made by hand in the file are not kept there.
