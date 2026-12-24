# Lanternkeep

One page that answers: is everything in my homelab okay, and if not, what do I do?

It watches and explains. It never restarts, updates or changes anything it watches.

**Status:** milestone 5 of 7. It watches projects that describe themselves, web pages, scheduled jobs, Proxmox, machines, the internet connection and power cuts, and sends alerts through Discord and ntfy. The part about the homelab was only tested against stand-ins so far: see [Watching your homelab](docs/homelab.md). See [docs/PROGRESS.md](docs/PROGRESS.md).

## Install

You need Debian 12 or 13 on an ordinary 64-bit machine. Never done this before? Follow
[Getting started](docs/getting-started.md). Otherwise, run this on the server:

```bash
curl -fsSL https://raw.githubusercontent.com/Azzzooiho/lanternkeep/main/packaging/install.sh | sudo bash
```

It prints the address to open and a one-time setup code. Running it again updates an existing install and keeps your data.

**This works after the first release is published.** Until then there is nothing to install.

## Everyday commands

| Command | What it does |
|---|---|
| `sudo lanternkeep-update` | Gets the newest version, the same as **Update now** on the About page. Backs up first, and undoes itself if the new version doesn't start |
| `sudo lanternkeep-setup-code` | Shows the setup code again, as long as there is no account |
| `sudo lanternkeep-backup` | Saves everything in one file, in `/var/lib/lanternkeep/backups` |
| `sudo lanternkeep-restore FILE` | Goes back to a backup. What you have now is saved first |
| `sudo lanternkeep-test-contract ADDRESS` | Says what is wrong with a project's status page |
| `sudo lanternkeep-stats` | Shows memory and disk use |
| `sudo lanternkeep-set-password` | Sets a new password if you forgot yours, and turns off two-step login |
| `sudo lanternkeep-uninstall` | Removes the app. Your data stays unless you choose to delete it |

Backups are stored on the same machine, so copy one elsewhere now and then. The key that opens saved secrets is not in
them. After a restore on a new machine, turn on two-step login again, and type the
tokens of your projects, the address for alerts and the link of the outside watcher again.

If it doesn't start, this shows why:

```bash
sudo journalctl -u lanternkeep -n 50
```

## Who can open it

Only devices on your home network and on Tailscale get an answer. Visitors from the internet are always refused, also
behind a proxy, and there is no setting to change that. With Tailscale installed on the server, open
`http://<its Tailscale name>:5268`. Don't forward the port on your router.

## More

- [Getting started](docs/getting-started.md): every step, for a complete beginner
- [Add this to your project](docs/ADD-TO-YOUR-PROJECT.md): paste this into the plan of a new project, so it can be added in a minute
- [The project contract](docs/contract.md): how a project describes itself
- [Alerts](docs/alerts.md): what you hear, when, and how to add another way of sending
- [Project files](docs/project-files.md): how the files and the browser stay in agreement
- [Decisions](docs/decisions.md): why it is built this way
- [Signing key](docs/signing-key.md): how releases are signed, for the owner of this project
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

The name is kept in `app/config.py` for the app, and in `scripts/common.sh` and
`packaging/install.sh` for the scripts. A test checks that they agree.

## Licence

[AGPL-3.0-or-later](LICENSE), the same as Hearthkeep.
