# Lanternkeep

A little village in which every app you host yourself is a building. Click it and the app opens. No more addresses and ports to remember.

- Lit windows and a green dot mean the app answers. A dark house and a red dot mean it doesn't.
- Add, change, move or remove apps in the browser.
- A campfire burns in front of the village. The more apps are awake, the bigger it gets.
- Day and night, with a button at the top. Until you press it, it follows your device.
- Soft sounds, if you want them: the fire, some wind, crickets and an owl at night, birds by day. They are off until you turn them on.
- One password. Works only from your home network or through Tailscale.
- Two small Python files without extra libraries. Every sound is made by your browser, so nothing is recorded or fetched from elsewhere.

## Install or update

On your Debian server:

```bash
curl -fsSL https://raw.githubusercontent.com/Azzzooiho/lanternkeep/main/install.sh | sudo bash
```

Open the link it prints and choose a password. Then bookmark the page, or make it the start page of your browser.

To update, press **Update** at the bottom of the page, or run the same command again. If a new version doesn't start, the button puts the old one back. Your apps and password stay.

## Add your apps

Press **Add an app**, then type a name and the address you normally use. For example:

| App | Address |
|---|---|
| Magpie | `YOUR-SERVER:6247` |
| Hearthkeep | `YOUR-SERVER:8420` |
| Proxmox | `YOUR-PROXMOX:8006` |

You don't need to type `http://` or `https://`: Lanternkeep finds out which one works.

## Terminal

**Terminal** at the top opens a command prompt of your server in the browser. It comes from Cockpit, which Debian itself provides, with its own login. Install it once:

```bash
sudo apt update && sudo apt install -y --no-install-recommends cockpit-ws cockpit-bridge cockpit-system && sudo systemctl enable --now cockpit.socket
```

Sign in with your Debian name and password. `root` can't sign in there. Never open port 9090 to the internet.

## Forgot your password

```bash
sudo lanternkeep-password
```

## Remove it

```bash
curl -fsSL https://raw.githubusercontent.com/Azzzooiho/lanternkeep/main/install.sh | sudo bash -s -- --remove
```

Your list of apps stays in `/var/lib/lanternkeep/hub.json`. That one file is also all you need to back up.

## For developers

```bash
python3 hub.py setup-code && python3 hub.py
```

The campfire and its crackle come from Hearthkeep, which has the same licence.

Tests: `python3 -m pytest -q`. The earlier, much larger version is in the history, as release v0.6.0.
