# Woodpile

A tiny real project: it watches how full the disks are. It was written from
[ADD-TO-YOUR-PROJECT.md](../../docs/ADD-TO-YOUR-PROJECT.md) alone, to prove that a new project needs no change in Lanternkeep.

```bash
python3 woodpile.py / /home
```

Then add `http://127.0.0.1:8091` in Lanternkeep under **Add a project → A project that describes itself**.

- Status page: `/.well-known/homelab-status.json`
- Settings: `PORT` (8091) and `HOMELAB_STATUS_TOKEN` (optional)
