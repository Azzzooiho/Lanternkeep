# House style: how I want my projects built

This is part of your brief. The project itself is described separately. Apply everything below that fits it.

- **[CORE]** sections apply to every project. Plan for them from the start, because they are expensive to add later.
- **[IF IT FITS]** sections apply only when the project needs them. A small website does not need port forwarding.
- In your plan, list which sections you will apply, which you will skip, and why, in one line each.
- If the project's own brief contradicts this file, the brief wins.

## 1. Working with me [CORE]

- I have no knowledge of servers, Linux or programming. Use simple words and short, numbered steps. Give me commands I can copy, and say where to type them.
- Plan first and wait for my approval. Then build in milestones, with small commits.
- Make routine choices yourself. Record the important ones, with the reason, in `docs/decisions.md`.
- Ask me before anything that could delete data, weaken security, cost money, or be hard to change later. Ask which games, services or devices I really use before building for them.
- Check ports, versions, file formats and addresses against current sources. If you cannot verify something, mark it `UNVERIFIED` in the code and tell me. Never guess silently.
- Report honestly: what works, what is not tested, what failed.
- Show me a picture of important screens before finishing them.
- Stay in scope. Suggest extras in one sentence and carry on.
- Agree on the final project name before the first release, because install and update addresses contain it.

## 2. One-command install [CORE for anything self-hosted]

One line installs everything:

```bash
curl -fsSL https://raw.githubusercontent.com/OWNER/REPO/main/packaging/install.sh | sudo bash
```

The script must:
- check the system first, and say plainly when it is not supported
- install missing dependencies from their official sources
- download the latest release and refuse it unless its signature and checksum are valid
- set the program up as a service that starts with the machine
- end by printing the address to open and a one-time setup code
- update an existing install when run again, keeping all settings and data
- never stop to ask a question

Also provide commands to uninstall (keeping data unless told otherwise) and to reset a lost password. A fresh Debian may lack `curl` and `sudo`, so the guide starts with installing them. Test the script automatically on clean machines.

## 3. "Update now" button [CORE for anything self-hosted]

- An **About** page shows the version, what is new, **Check for updates** and **Update now**.
- Show a small badge when a new version exists.
- Show a waiting screen during the update, then reconnect by itself.
- If the new version does not start, go back automatically to the old version and its database.
- Automatic nightly updates and test versions are options, off by default.
- Sign every release. Refuse one that is unsigned, changed, or older than what is installed.
- I create the signing key and keep the secret half. Never ask me to paste it into a chat or show it in a screenshot, and never put it in the repository. Support two trusted keys at once, so a key can be replaced without reinstalling.

## 4. Easy networking [IF IT FITS]

- Show the address to share in one place, with copy buttons: at home, over the internet, over Tailscale.
- Give join instructions per device, to copy as text or share as a link that can be turned off.
- Offer **Open this port on my router automatically** (PCP, NAT-PMP, UPnP), off by default. Close the port again when it is turned off.
- If the router refuses, show the exact port, protocol and target address, with steps to do it by hand.
- Build in DuckDNS, for a free name that follows a changing home address.
- Get HTTPS certificates automatically from Let's Encrypt.
- Let me install and connect Tailscale from the panel, for private access without open ports.
- Add a **Check connection** button. It tests in order: program running, home network, firewall, internet provider (CGNAT), access from outside. It stops at the first problem and gives the fix. When it cannot tell, it says so.
- Never expose the admin panel to the internet. Refuse this in the code, not only on the page.
- Anything public is a separate small site with no login and no route to the admin panel. It is off by default.

## 5. Security [CORE]

- Protect the first account with a one-time setup code.
- Hash passwords with argon2id, slow down repeated failed logins, use server-side sessions and CSRF protection.
- Offer two-step login with recovery codes.
- Use roles and per-item permissions. People see only what they may use. Every new action gets a permission, checked on the server.
- Invite people with single-use links.
- Encrypt stored secrets, never show them again in full, and never log them.
- The web part never runs as root. A small separate helper does a fixed list of privileged jobs and never runs a command it is given.
- Keep a log of who did what and when.
- Review security before each release, and tell me about every risk you see.

## 6. Simple interface [CORE]

**Structure**
- At most 6 menu items. Things that are set up once go under one **Settings** page, each with a line saying what it is for.
- At most 6 tabs on a page, grouped by topic.
- Each thing lives in one place and has the same name everywhere.
- Show the 5 or 6 settings people really change first. Fold the rest under **More settings**.

**Comfort**
- Creating something asks for the minimum. Pick good defaults and show why.
- Every setting has a plain explanation and a recommended value.
- Quick search with Ctrl+K over pages, settings and items.
- Light and dark themes that follow the device.
- Works on phones and by keyboard, and can be installed like an app.
- Drag and drop for files.
- A first-run tour that checks each step for real.

**Safety net**
- Settings history: who changed what, with one-click undo.
- Before deleting, say exactly what disappears and what stays, and ask for the item's name.
- Anything heavy is off by default and shows its cost in memory, disk space or time first.
- A maintenance mode.

## 7. Words [CORE]

- Keep all text in translation files from day one. A test fails when text is written straight into the code.
- Write like a calm friend who knows computers. Clear beats cute.
- Buttons say what they do: "Delete forever", not "OK".
- Every error says what happened, what it affects and what to do next. Technical details are one click away.
  - Bad: `dial tcp: connection refused`
  - Good: "The website could not be reached. Check that this machine is connected to the internet, then try again."
- Error pages explain themselves too. A bare "404" looks like a broken program.
- Never use colour or an icon alone to show a state.

## 8. Notifications [IF IT FITS]

- Send messages to Discord through a webhook, without a bot, with a switch for each kind of message.
- Never put addresses, private links or secrets in a message.
- Add an activity feed in plain words: "Tom restarted the server, 5 minutes ago". People see only what they are allowed to know.

## 9. Running programs or servers for the user [IF IT FITS]

- Isolate each program in its own container: not root, no extra rights, no access to Docker itself.
- Restart after a crash with growing delays, and stop after repeated failures.
- Explain known crashes in plain words, with a fix.
- Check free memory before starting something.
- Stop when nobody is using it, and wake up when someone arrives.
- Scheduled tasks, with a warning before a restart.
- Simple charts for processor and memory.

## 10. Quality and releases [CORE]

- One pull request per milestone. Merge only when every check is green.
- Checks cover tests, a clean install, an update, a rollback and known vulnerabilities. Never skip a test to get green.
- Test with the real thing where possible, not only with stand-ins. Look at pages in a real browser, at phone and desktop size, in both themes.
- Publishing is one button (**Run workflow** on GitHub). You prepare the release, and I press the button. Then check the published files before I update.
- Keep these current: `CHANGELOG.md` (what is new, in plain words), `docs/decisions.md` (why), `docs/PROGRESS.md` (where things stand, so another session can continue) and a getting-started guide for a complete beginner.

## 11. Reference code

My project Hearthkeep already does most of this: <https://github.com/Azzzooiho/hearthkeep>. Look there before writing something new, and adapt it instead of copying it blindly.

| Topic | Where |
|---|---|
| One-command install | `packaging/install.sh` |
| Signed releases, checks | `.github/workflows/release.yml`, `.github/workflows/ci.yml` |
| Update and rollback | `internal/helper`, `internal/controller/updates` |
| Router ports | `internal/portmap` |
| Connection check, DuckDNS | `internal/controller/network` |
| Discord messages | `internal/controller/discord` |
| Plain-word errors | `internal/trouble`, `internal/say` |
| Menu, tabs, quick search | `web/src/lib/nav.ts`, `web/src/components/QuickSearch.tsx` |
| Writing style | `docs/voice.md` |
| Reasons behind choices | `docs/decisions.md` |

It uses Go, React with TypeScript, SQLite, Docker, and a Debian package with systemd. Reuse these for a similar project. For another kind of project, suggest what suits it and explain why in simple words.

Hearthkeep is licensed under AGPL-3.0. If code is reused in a project with another licence, tell me first.

## Start here

1. Read the project description and this file.
2. Ask me only the questions whose answers change the plan.
3. Give me a short plan in simple words, including which sections above you will apply or skip.
4. Wait for my approval before building.
