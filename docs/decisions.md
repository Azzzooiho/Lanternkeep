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
16. **One install script does everything:** first install, `lanternkeep-update` and **Update now**. So every way in has the
    same checks on signature, checksum and version. It is `packaging/install.sh`.
17. **The app can only ask, not choose.** The page has no rights to change the program. It sends one word, "stable" or
    "test", to a small service that runs as root. That service finds, downloads and checks the newest version by itself.
    Someone who takes over the page could at most install the newest genuine version.
18. **A release contains everything it needs**, so nothing else is downloaded while installing. Building happens on GitHub,
    and signing in a separate job that runs no build tools.
19. **Root never writes in the app's own folder.** A planted link there could make root change any file. Anything
    needed there is written by the app's own user.
20. **A power cut during an update** is undone when the machine starts again.
21. **argon2id for passwords**, with 32 MB per check so it fits the memory limit. Old passwords are converted at the next login.
22. **Secrets are encrypted with a key that is never in a backup.** This protects copies of backups, not a machine that was
    broken into, because the key is on the same disk. The cost: after moving to a new machine, two-step login is turned
    off and has to be set up again.
23. **Setting a new password on the server also turns off two-step login**, for when the phone is lost too.
24. **No way to open the app to the internet.** The old setting for it is gone, and visitors that a proxy or tunnel lets in are
    refused by the address it passes on. A proxy that hides that address can't be noticed.
25. **Installing it like an app** needs HTTPS in most browsers, so on a home network it is a shortcut. Not built.
26. **What a project reports becomes ordinary checks** below the check that read it. So status, history and later alerts
    need no second set of rules, and each check type stays one file.
27. **A wrong required field refuses the whole reply; a wrong optional field is only left out.** Half a reply could hide a problem.
28. **A token is tied to one address.** If the address changes, in the browser or in the file, the token isn't sent and has
    to be typed again. Tokens are encrypted, and don't work after a restore on another machine.
29. **Numbers from projects are kept every five minutes**, though they are read every minute. 50 numbers per project would
    otherwise fill most of the database.
30. **Limits against a project that never stops changing:** per check, 100 vanished checks, 100 vanished numbers and the newest
    5000 status changes. Older time then counts as unknown in the uptime history.
31. **"Needs" is only shown for now.** Milestone 3 uses it to find the likely cause. The browser refuses a circle. A
    file can still make one, which does no harm while it's only shown, but milestone 3 has to expect it.
32. **The order of projects is in the database**, not in the files, so moving one doesn't rewrite many files.
33. **The kit is outside the app** (`kit/`). `kit/woodpile` was written from the paste-in text alone and added in the
    browser, with no change in `app/`. It is the proof that the contract is enough.
34. **Problems are worked out from the database every time**, not from memory. A restart at any moment gives the same result.
35. **A failure joins the problem of something it needs** if that is down, or failed within the same ten minutes. A small, old
    problem there explains nothing new. If the cause is noticed last, the problems found before it become one.
36. **"Down" is urgent and the rest is minor**, unless the owner says otherwise for a project, or else the project suggests it.
    A problem can get louder, never softer.
37. **A message is written down as "sending" before it leaves.** After a crash it counts as "maybe arrived" and isn't repeated.
    Missing one message is better than a phone that keeps ringing, and the page always shows the truth.
38. **Messages wait 60 seconds**, so related failures can join and short blips stay quiet. A problem is over after two calm
    minutes, or 30 after it failed and came back three times.
39. **"Internet is down" is noticed by failing to send.** Real internet checks come in milestone 4.
40. **Unknown for half an hour is a minor problem**, except when setup isn't finished. Otherwise a check that stopped working
    could stay unnoticed.
41. **Alert addresses are secrets:** encrypted, never shown again, and tied to one place in the database. After a move to
    another machine they have to be typed again, and the home page says so.
42. **healthchecks.io as outside watcher.** It gets an empty call to a private link every minute, with "alive" as the only text.
    Any other service that watches a link works too. It answers "OK" to wrong links as well, so the text of the answer is read.
43. **Maintenance also covers what depends on the project**, because that will fail too. It never lasts longer than a day.
44. **Machines, internet and power are ordinary projects.** Alerts, maintenance, history and "needs" work for them without extra code.
    What they report uses the same path as a project's own status page, so there are no separate tables for machines or drops.
45. **A Proxmox token with any right that doesn't end in `.Audit` is refused**, and asked again every hour. The token is only sent
    after the server showed the certificate that the owner confirmed.
46. **A virtual machine that is off is only a problem if it's set to start by itself.** Nothing has to be set in the app for that.
47. **Backups in Proxmox are judged by their tasks.** Listing the files needs a right that also allows making backups.
48. **Docker through a helper:** root writes names, states and counters to a file twice a minute. The app can only read it. If Docker
    doesn't answer, the list gets old and the state becomes unknown, not "gone".
49. **`node_exporter` instead of an agent of our own** for other machines: widely used, read-only and kept up to date by Debian.
50. **A disk prediction needs two weeks of steady growth** that still goes on, and looks 90 days ahead at most. One big copy isn't a trend.
51. **The internet is down only if neither public address nor public DNS answers.** One silent address or a router that
    ignores pings is no problem by itself.
52. **Power cuts without a UPS are estimates.** They compare our last sign of life, the start of this machine and of the host, and
    whether Proxmox stopped its machines in one task, which it does at a proper shutdown.
53. **Speed tests are never added by themselves**, and the page shows the monthly data use first.
54. **Links between projects are only suggested.** A guess that is wrong would hide the real cause, so the owner confirms.
55. **Proxmox 8 gets advice, not a warning**, though it no longer gets updates. A warning that stays for months teaches people to ignore the page.
56. **Every project has a fixed place, and the view zooms out.** Rearranging would make the owner search again after each new project.
    An archived project gives its place up, and the next newcomer takes it.
57. **The server draws the village** as SVG and only sends it again when it changed. The browser needs no drawing code, and day and night
    are in the same picture.
58. **The drawing is hidden from screen readers and the Tab key,** because the list beside it has the same links and more words.
59. **The owner's choice of a building comes first, then the project's, then an automatic one** in which neighbours always differ.
60. **Two fonts are part of the app** (Figtree and Fraunces, under the Open Font License), so no page asks the internet for anything.
61. **Wall mode uses the normal login.** A link that works without one would show the names of all projects to anyone at home.
