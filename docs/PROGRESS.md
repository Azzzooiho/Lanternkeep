# Progress

| # | Milestone | Status |
|---|---|---|
| 1 | Foundations: database, login, web page and heartbeat checks, plain list, install, update, backup, restore | Approved |
| 1b | Safe installing and updating: setup code, two-step login, encrypted secrets, signed releases, "Update now", automatic checks | In progress |
| 2 | Project contract, adding projects, kit, tester, briefs for both apps, visual directions | Not started |
| 3 | Incidents, "depends on", Discord, ntfy, quiet hours, maintenance, outside watcher | Not started |
| 4 | Proxmox, this VM, services, Docker, internet, power, remaining checks | Not started |
| 5 | The settlement, wording, wall mode | Not started |
| 6 | Uptime, disk prediction, weekly report, friends' page | Not started |
| 7 | Guided setup, read-only API, Tailscale and proxy guides, final docs | Not started |

## Approvals

- 2026-12-24: the overall plan, and with it the project contract.
- 2026-12-24: name Lanternkeep; runs on the same Debian VM as Hearthkeep and Magpie. No UPS and no second device.
- 2026-12-24: milestone 1, and the updated plan based on [the house style](house-style.md): milestone 1b, a rename of the
  GitHub project to `lanternkeep` before the first release (done by the owner), the AGPL-3.0 licence, a separate signing
  key (made by the owner), a small root helper for updates, and one pull request per milestone.
- Still needed: the visual direction (in milestone 2), and any change to Hearthkeep, Magpie or Proxmox.

## What was tested in milestone 1

- Automated tests on Python 3.11 in Debian 12 and 3.13 in Debian 13: slow, broken, hostile and unreachable pages,
  restarts, gaps and wrong clocks.
- The real app in a browser: phone and desktop widths, keyboard start, and a server that disappears.
- On Ubuntu 24.04 **with systemd**: install, start after a reboot, four hard kills, an update, a broken update that also
  deleted data (undone by itself), restore, a junk backup file, uninstall, and installing again with the data kept.
- On Debian 12 and 13 images **without systemd**: the installer and the running app. The step that installs Debian
  packages was skipped there, because Debian's package server can't be reached from the build environment.
- **Not tested on the owner's VM.**

## Measured

| | 3 projects | 30 projects |
|---|---|---|
| Memory | 65 MB | 81 MB (highest: 84) |
| CPU, checks every minute | 0.2% of one core | 0.7% of one core |
| Database with two years of history | about 1 MB | about 11 MB |

The program itself takes 39 MB per version, and the newest two are kept.

## Known limits

- No alerts yet: problems are only visible on the page (milestone 3).
- If the VM stops, nothing tells the owner (outside watcher, milestone 3).
- Hearthkeep and Magpie can only be watched from the outside until they support the contract (milestone 2).
- Backups stay on the same machine.

## Milestone 1b so far

- Written: setup code, argon2id passwords, two-step login, encrypted secrets, activity log, About page. They still need
  their own tests and a look in the browser.
- Not started: signed releases, the new installer, the update helper behind "Update now", and the beginner's guide.
  Until then "Update now" says the helper didn't answer.

## Next

Milestone 1b, then 2. Still useful to know: the Proxmox version, and any other VM or app to watch.
