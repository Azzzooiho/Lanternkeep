# Getting started

For someone who has never used a server. It takes about ten minutes. You need the Debian machine that Lanternkeep will
run on, and a phone or computer on the same home network.

## 1. Open the server's command line

In Proxmox, click your Debian machine on the left, then **Console**. Sign in with the name and password you chose when you
installed Debian. The password stays invisible while you type.

You type each command below in that window, then press Enter.

## 2. Get two small tools

A fresh Debian may not have them. First become the administrator, with the password of `root`:

```bash
su -
```

Then install the tools:

```bash
apt update && apt install -y curl sudo
```

Did `su -` refuse your password? Then `sudo` is probably already there. Use this instead:

```bash
sudo apt update && sudo apt install -y curl
```

## 3. Install Lanternkeep

```bash
curl -fsSL https://raw.githubusercontent.com/Azzzooiho/lanternkeep/main/packaging/install.sh | sudo bash
```

After about a minute it shows an address, such as `http://192.168.1.50:5268`, and a setup code, such as `K7PM-3XQA`.

## 4. Create your account

1. Open that address in the browser of your phone or computer.
2. Type the setup code, a name and a password.
3. Under **Settings**, turn on two-step login if you like. Save the recovery codes it shows.

Lost the setup code? Show it again:

```bash
sudo lanternkeep-setup-code
```

## 5. Add your first projects

Click **Add a project** and choose **An ordinary app or website**. For apps on the same machine:

| Name | Address | Text it must contain |
|---|---|---|
| Hearthkeep | `http://127.0.0.1:8420/readyz` | `"docker":"ok"` |
| Magpie | `http://127.0.0.1:6247/alive` | `ok` |

Use other numbers after the `:` if you changed the ports. `127.0.0.1` always means "this same machine".

## 6. Get a message when something breaks

1. Open **Settings**, then **Alert settings**.
2. Choose **Discord** or **ntfy** and follow the steps on the page. ntfy is the quickest: a free phone app, without an account.
3. Press **Send a test** and check that it arrives.

## 7. Get warned when the server itself stops

Lanternkeep can't send anything when its own machine, the power or your internet is off. A free service outside your home can.

1. Open **Settings**, then **Outside watcher**, and follow the steps there. You make a free account at healthchecks.io.
2. Press **Save and test**.
3. Press **Test the real alarm** once. Within about 6 minutes the service should warn you.

## 8. Watch your server, Proxmox and internet

1. Open **Homelab** and press **Watch this server** and **Watch my internet**.
2. Press **Connect Proxmox** and follow the steps. It takes about five minutes.
3. If the page asks **Do these belong together?**, check the list and press **Save my choice**.

More about this: [Watching your homelab](homelab.md).

## 9. Put it on a wall (optional)

1. On the spare tablet or monitor, open Lanternkeep and sign in.
2. On the home page, press **Wall mode**, then tap the screen once for full screen.
3. In the settings of the tablet, turn off the automatic screen lock. A web page without https can't do that for you.

You have to sign in again after 60 days. If the page loses contact, it turns grey and says so.

## Later

- **Updating:** when **New version** appears at the top, open **About** and press **Update now**.
- **After upgrading Debian itself to a new main version**, run the command of step 3 again.

## If something doesn't work

| What you see | What to do |
|---|---|
| The page doesn't open | Check that your phone or computer is on the home network, not on mobile data |
| "This page is only available on the home network" | You came in through the internet. Use your home network or Tailscale |
| No messages arrive | Open **Settings**, then **Alert settings**. It says what is wrong. Then press **Send a test** |
| Forgot your password, or lost your phone | `sudo lanternkeep-set-password` |
| "Stopped: ..." while installing | Nothing was changed. The message says what to do |
| It stopped working | `sudo journalctl -u lanternkeep -n 50` shows its last messages |
