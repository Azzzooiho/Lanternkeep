# Decisions

Newest last. Each one says what was chosen and why.

1. **Name: Lanternkeep.** Chosen by the owner, because "Watchtower" is a known Docker update tool. The code folder is
   called `app`, so another rename stays small.
2. **Runs on the same Debian VM as the apps it watches.** Owner's choice. The cost: when the VM stops, so does this.
   An outside "I'm alive" service (milestone 3) covers that.
3. **Not built on Uptime Kuma, Gatus or Beszel.** Each brings its own database, login and alerts, and none lets an app
   describe itself. Login, updates and backups follow Magpie's proven approach instead.
4. **Installer, update, backup and restore came first**, not last. Otherwise nothing could be tried on the real VM, and
   "updates keep my data" couldn't be tested.
5. **Files decide what is watched, the database remembers what happened.** See [project-files.md](project-files.md).
6. **A failure needs a second try after 10 seconds**, and so does a recovery. Going from unknown to working doesn't.
7. **An old result turns into "Unknown"** after twice the check's interval plus a minute, with the time it was last fine.
8. **Time when the app was off is stored as a gap.** After a normal stop it is exact; after a crash or power cut it is
   noticed from 90 seconds. A late job is "Unknown" rather than "Down" only if a gap fell around the time it was due.
9. **Approved addresses.** An address typed in the browser is approved by that. One that arrives through a file waits.
   Addresses that cloud machines use for secrets are always refused, and redirects are never followed.
10. **Private links are stored scrambled.** They are shown once and can be replaced, not looked up.
11. **Port 5268.** Hearthkeep uses 8420, 2022 and 8443, and Magpie normally 6247.
12. **Limits:** 250 MB of memory, half a CPU core, 8 checks at the same time. If the VM runs out of memory, Linux is told
    to stop this app late, because it's needed most at that moment.
13. **Measurements are kept** in detail for 2 days, per hour for 90 days and per day for 2 years.
14. **House style** ([house-style.md](house-style.md)) applies, except where the project's brief says otherwise. Skipped:
    roles and invites (one account), router ports, DuckDNS, public certificates and installing Tailscale (home network
    only), and running programs (it only watches).
15. **AGPL-3.0**, the same as Hearthkeep, so its installer, signing and update ideas can be reused.
