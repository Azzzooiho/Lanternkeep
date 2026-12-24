# What is new

## [Unreleased]

## [0.6.0]

- **The village:** every project is a building below the lantern tower. Lit windows are fine, flickering means trouble, dark means down, and fog means unknown. A sign and the list say the same.
- **It grows without moving:** a new project gets the next free place, and the view zooms out. No building ever changes neighbours.
- **Choose a building and its colour** under Edit, or let the project ask for one.
- **Wall mode:** a full screen without buttons, for a spare tablet or monitor.
- **New look** for the whole app, by day and by night.
- **Clearer sentences:** "Magpie stopped answering 5 minutes ago" comes first, then what it affects and what to try.

## [0.5.0]

- **Homelab page:** machines, internet and power in one place, with simple charts.
- **Proxmox:** the host, its virtual machines, storage, disk health and backups. It uses a token that can only look, and refuses any other.
- **This server and other Linux machines:** processor, memory, disks, temperature and failed services. Says when a disk will be full, but only after two weeks of steady growth.
- **Internet:** records drops, delay and data loss, and tells a broken router, connection and DNS apart. Speed tests are off until you turn them on.
- **Power cuts:** estimated without a UPS, exact with one, with monthly totals and a list of what came back.
- **New checks:** port, ping, HTTPS certificate, DNS name, service, Docker container and backup age.
- **Links between projects** are suggested, so one fault gives one message.
- **Open this page on another device:** addresses to copy, under Settings.

## [0.4.0]

- **Problems:** failures that belong together become one problem, with the likely cause, a timeline and room for your own notes.
- **Alerts** through Discord and ntfy, with a test button. One message when a problem starts and one when it ends.
- **Calm by design:** minor problems come once a day, quiet hours, nothing is sent twice, and messages wait while the internet is down.
- **Maintenance** for one project or for everything, which ends by itself.
- **Outside watcher:** a service on the internet warns you when the machine, the power or the internet is off.
- A failed check now gets its second try on time, after 10 seconds.

## [0.3.0]

- **Projects that describe themselves:** give an address, look at what it says, and add it. Its checks and numbers appear by themselves.
- **Scheduled jobs can say more:** they may send the same description along with their call.
- **Contract tester** under Settings, and as `lanternkeep-test-contract`: says in plain words what is wrong with a project's status page.
- **A kit for new projects:** a text to paste into any project's plan, examples in Python, Node.js, Go and shell, and a demo project.
- **Order and "needs":** put projects and groups in your own order, and note what a project depends on.
- **Earlier settings:** every change to a project made in the browser can be put back.
- **Quick search** with Ctrl+K.

## [0.2.0]

The first version you can install as a signed release.

- **Setup code:** the installer shows a one-time code, and only someone who has it can create the account.
- **Two-step login** with recovery codes, under Settings.
- **About page:** see what is new, check for updates and update with one button. If a new version doesn't work, the old one comes back by itself.
- **Signed releases:** a version that is unsigned, changed or older is refused.
- **Activity:** see who did what and when.
- Passwords are stored in a stronger way, and secrets are encrypted.
- The setting that allowed visitors from the internet is gone.

## [0.1.0]

- Watches web pages and scheduled jobs, and explains problems in plain words.
- Install, update, backup and restore commands.
