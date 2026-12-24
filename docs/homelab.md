# Watching your homelab

Everything here is set up on the **Homelab** page. Lanternkeep only looks: nothing on this page can start, stop or change a machine.

> **Tested so far:** only against stand-ins that answer like Proxmox 8 and 9, a UPS and `node_exporter`. Nobody has tried it on real Proxmox hardware yet. The last chapter has a short test for yours.

## 1. This server

1. Open **Homelab** and press **Watch this server**.

That's all. You get processor, memory, disks and failed services. A virtual machine normally has no temperature, so that number is missing.

Folders below `/home` and `/root` are always hidden from Lanternkeep. A separate disk for `/home` is therefore not shown.

## 2. Proxmox

You make a user and a token that can only look. This takes about five minutes.

1. Open your Proxmox page, click your host on the left, then **Shell**.
2. Paste these lines one by one:

   ```bash
   pveum user add lanternkeep@pve --comment "Lanternkeep, read only"
   ```

   ```bash
   pveum acl modify / --users lanternkeep@pve --roles PVEAuditor
   ```

   ```bash
   pveum user token add lanternkeep@pve monitor --privsep 1
   ```

   ```bash
   pveum acl modify / --tokens 'lanternkeep@pve!monitor' --roles PVEAuditor
   ```

3. The third line shows a long **value**. Keep the window open, because Proxmox shows it only once.
4. In Lanternkeep, open **Homelab → Connect Proxmox** and type the address you use for Proxmox.
5. Compare the fingerprint. The page shows the line to paste in the Proxmox shell.
6. Fill in the token: `lanternkeep@pve!monitor=` followed directly by the value.
7. If you make backups in Proxmox, fill in how old the last one may be, such as `2d` or `8d`.
8. Press **Test and connect**. Lanternkeep asks Proxmox what the token may do, and refuses it if it could change anything.

To undo everything, paste this in the Proxmox shell:

```bash
pveum user delete lanternkeep@pve
```

**Good to know**

- A machine that's off is only a problem if Proxmox should start it by itself (**Start at boot**).
- Backups are judged by how the backup jobs ended. Seeing the files themselves would need a right that also allows making backups.
- Proxmox renews its certificate now and then. Lanternkeep then stops sending the token and asks you to compare the fingerprint again. You replace it under **Edit → Advanced**.
- Temperature isn't part of what Proxmox tells. You can get it with chapter 3, installed on the Proxmox host. That is a change to your host, so decide for yourself whether it's worth it.

## 3. Another Linux machine

This uses `node_exporter`, a widely used program that only shows numbers.

1. On that machine, install it:

   ```bash
   sudo apt install --no-install-recommends prometheus-node-exporter
   ```

2. Its page has no password, so let only Lanternkeep's server reach it. With the firewall `ufw`, replace the address with the one of Lanternkeep's server:

   ```bash
   sudo ufw allow from 192.168.1.20 to any port 9100 proto tcp
   ```

   `ufw` blocks everything you didn't allow. If you turn it on for the first time, allow SSH first, or you lock yourself out.

3. In Lanternkeep, open **Homelab → Add a machine** and type its address, such as `http://192.168.1.30:9100`.

## 4. Internet

Press **Watch my internet**. Every 30 seconds Lanternkeep pings your router and two public addresses (1.1.1.1 of Cloudflare and 9.9.9.9 of Quad9), and looks up one name. That's how it tells these apart:

| What you see | What it means |
|---|---|
| Router: down | Your router doesn't answer |
| Connection: down, router fine | The fault is at the modem or your provider |
| DNS: down, connection fine | Websites seem down, but only finding them by name is broken |
| All fine, one project down | Only that website or app has a problem |

**If this server may not send pings**, connections to port 53 are used instead, and the ping check says so. To allow pings:

```bash
echo 'net.ipv4.ping_group_range = 0 2147483647' | sudo tee /etc/sysctl.d/60-ping.conf
```

```bash
sudo sysctl --system
```

**Speed tests** are off. The page shows how much data they use before you turn them on.

## 5. Power cuts

**Without a UPS** these are estimates. Lanternkeep compares three things: when it stopped, when this server and Proxmox started again, and whether they were switched off properly. A power cut and a crash of the host look exactly the same.

**With a UPS**, first install Network UPS Tools on the machine that has its USB cable. Then open **Homelab → Connect a UPS**.

## 6. Docker containers

Whoever can talk to Docker controls the whole machine. So Lanternkeep never does. A small separate helper runs twice a minute, writes down the name, state, health and restarts of each container, and stops again. Lanternkeep only reads that list.

To watch a container: open a project, press **Add a check**, and choose **Docker container on this server**.

## 7. Backup folders

The check **Backup age** looks at names, sizes and dates, never inside files. If Lanternkeep may not look into the folder, allow it to list that one folder. Replace the path with yours:

```bash
sudo apt install acl
```

```bash
sudo setfacl -m u:lanternkeep:rx /var/backups/example
```

## Test it on your own machines

1. Connect Proxmox. Do the numbers match the Proxmox page?
2. Shut down a test machine that has **Start at boot** turned on. It should show as down within about two minutes. Start it again.
3. Unplug the internet cable of your router for two minutes. Afterwards, the drop should be listed with the right times.
4. Restart the virtual machine with Lanternkeep. Under **Power** it should say "Switched off or restarted normally".
