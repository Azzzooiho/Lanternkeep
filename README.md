# Lanternkeep

A little village in which every app you host yourself is a building. Click it and the app opens. No more addresses and ports to remember.

- Lit windows and a green dot mean the app answers. A dark house and a red dot mean it doesn't.
- Add, change, move or remove apps in the browser.
- One password. Works only from your home network or through Tailscale.
- Two small Python files without extra libraries.

## Install or update

On your Debian server:

```bash
curl -fsSL https://raw.githubusercontent.com/Azzzooiho/lanternkeep/main/install.sh | sudo bash
```

Open the link it prints and choose a password. Then bookmark the page, or make it the start page of your browser.

To update, run the same command again. Your apps and password stay.

## Add your apps

Press **Add an app**, then type a name and the address you normally use. For example:

| App | Address |
|---|---|
| Magpie | `YOUR-SERVER:6247` |
| Hearthkeep | `YOUR-SERVER:8420` |
| Proxmox | `YOUR-PROXMOX:8006` |

You don't need to type `http://` or `https://`: Lanternkeep finds out which one works.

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

Tests: `python3 -m pytest -q`. The earlier, much larger version is in the history, as release v0.6.0.
