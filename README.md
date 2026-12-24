# Lanternkeep

One page that answers: is everything in my homelab okay, and if not, what do I do?

It watches and explains. It never restarts, updates or changes anything it watches.

**Status:** milestone 1 of 7. It can watch web pages and scheduled jobs. See [docs/PROGRESS.md](docs/PROGRESS.md).

## Install

You need Debian 12 or 13. On the server, run:

```bash
curl -fsSL https://raw.githubusercontent.com/Azzzooiho/Watchtower/HEAD/scripts/get.sh | sudo bash
```

It prints the address to open. The usual port is 5268; if that is taken, it picks the next free one.
The first person to open the page creates the only account, so do that right away.

To install a branch that isn't merged yet, put its name in both places:

```bash
curl -fsSL https://raw.githubusercontent.com/Azzzooiho/Watchtower/BRANCH/scripts/get.sh | sudo APP_BRANCH=BRANCH bash
```

Once that branch is merged, run the first command again. It moves you to the main version and keeps your data.

## Everyday commands

| Command | What it does |
|---|---|
| `sudo lanternkeep-update` | Gets the newest version. Backs up first, and undoes itself if the new version doesn't start |
| `sudo lanternkeep-backup` | Saves everything in one file, in `/var/lib/lanternkeep/backups` |
| `sudo lanternkeep-restore FILE` | Goes back to a backup. What you have now is saved first |
| `sudo lanternkeep-stats` | Shows memory and disk use |
| `sudo lanternkeep-set-password` | Sets a new password if you forgot yours |
| `sudo lanternkeep-uninstall` | Removes the app. Your data stays unless you choose to delete it |

Backups are stored on the same machine. Copy one elsewhere now and then. They can contain private tokens.

If it doesn't start, this shows why:

```bash
sudo journalctl -u lanternkeep -n 50
```

## Who can open it

Only devices on your home network and on Tailscale get an answer. With Tailscale installed on the server, open
`http://<its Tailscale name>:5268`. Don't forward the port on your router.

## More

- [Project files](docs/project-files.md): how the files and the browser stay in agreement
- [Decisions](docs/decisions.md): why it is built this way
- [Progress](docs/PROGRESS.md): what is done and what comes next

## Working on the code

```bash
python3 -m venv .venv
```
```bash
.venv/bin/pip install -r requirements.txt pytest
```
```bash
.venv/bin/python -m pytest
```
```bash
APP_DATA_DIR=./data .venv/bin/python -m app serve
```

The name is kept in `app/config.py` for the app, and in `scripts/common.sh` and `scripts/get.sh` for the scripts.

## Licence

[AGPL-3.0-or-later](LICENSE), the same as Hearthkeep.
