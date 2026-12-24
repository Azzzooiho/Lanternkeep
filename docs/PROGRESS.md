# Progress

| # | Milestone | Status |
|---|---|---|
| 1 | Foundations: database, login, web page and heartbeat checks, plain list, install, update, backup, restore | Approved |
| 1b | Safe installing and updating: setup code, two-step login, encrypted secrets, signed releases, "Update now", automatic checks | **Built, waiting for the owner's review and the steps under Next** |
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

## What was tested

- **Automated tests** on Python 3.11 and 3.13: slow, broken, hostile and unreachable pages, restarts, gaps, wrong
  clocks, setup code, two-step login, encryption, and finding and starting updates.
- **On clean Debian 12 and 13 with systemd** (GitHub's machines), with releases signed by a throwaway key: install, install
  again, four hard kills, **Update now** through the page, a version that deletes data and doesn't start, a changed, an unsigned,
  a wrongly signed and a renamed old release, a planted link in the app's folder, a power cut in the middle of an
  update, backup, restore, and uninstall.
- **In a real browser:** phone and desktop widths, light and dark, and the page that waits while an update runs.
- **Not tested:** the owner's own VM, and a real published release, because the signing key doesn't exist yet.

## Measured in milestone 1

| | 3 projects | 30 projects |
|---|---|---|
| Memory | 65 MB | 81 MB (highest: 84) |
| CPU, checks every minute | 0.2% of one core | 0.7% of one core |
| Database with two years of history | about 1 MB | about 11 MB |

With milestone 1b, memory is 77 MB with 3 projects and 86 MB with 30 (highest: 100, just after a login). CPU stayed about
the same. The encryption and password libraries are the difference.

## Known limits

- No alerts yet: problems are only visible on the page (milestone 3).
- If the VM stops, nothing tells the owner (outside watcher, milestone 3).
- Hearthkeep and Magpie can only be watched from the outside until they support the contract (milestone 2).
- Backups stay on the same machine.
- Whoever controls the owner's GitHub account can publish a signed release. Two-step login there matters.

## Next

1. The owner merges the pull request, renames the GitHub project to `lanternkeep`, and makes the signing key
   ([signing-key.md](signing-key.md)).
2. The public half of the key goes into `packaging/install.sh`. Then the owner presses **Release** for 0.2.0.
3. Milestone 2. Still useful to know: the Proxmox version, and any other VM or app to watch.
