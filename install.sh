#!/usr/bin/env bash
# Installs or updates the hub on Debian or Ubuntu:
#   curl -fsSL https://raw.githubusercontent.com/Azzzooiho/lanternkeep/main/install.sh | sudo bash
# To remove it, add: -s -- --remove
set -euo pipefail
APP=lanternkeep
REPO=Azzzooiho/lanternkeep
BRANCH="${BRANCH:-main}"
FOLDER=/opt/$APP          # the program
DATA=/var/lib/$APP        # your apps and password
UNIT=/etc/systemd/system/$APP.service
DROP=$UNIT.d
WORK=""

say() { printf '%s\n' "$*"; }
stop() { printf 'Stopped: %s\n' "$*" >&2; exit 1; }
alive() { python3 -I -c 'import sys, urllib.request as r; r.build_opener(r.ProxyHandler({})).open(f"http://127.0.0.1:{sys.argv[1]}/alive", timeout=2)' "$1" 2>/dev/null; }

# Version 0.6.0 had more parts, some of them running as root. Its data folder is left alone.
remove_old_parts() {
  local part
  systemctl disable --quiet --now $APP-update.socket $APP-update-recover.service $APP-docker.timer 2>/dev/null || true
  for part in update.socket update@.service update-recover.service docker.service docker.timer; do rm -f "/etc/systemd/system/$APP-$part"; done
  for part in update backup restore stats uninstall set-password setup-code test-contract; do rm -f "/usr/local/bin/$APP-$part"; done
  rm -rf "/run/$APP-docker" "/var/lib/$APP-update"
}

pick_port() { # keep the port it already has, otherwise the first free one from 5268
  local port
  port="$(sed -n 's/^Environment=HUB_PORT=\([0-9]\{1,5\}\)$/\1/p' "$UNIT" 2>/dev/null | tail -1)"
  [ -n "$port" ] || port="$(sed -n 's/^APP_PORT=\([0-9]\{1,5\}\)$/\1/p' "$DATA/.env" 2>/dev/null | tail -1)"
  [ -n "$port" ] || port="$(python3 -I -c '
import socket
for port in range(5268, 5318):
    with socket.socket() as s:
        s.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        try: s.bind(("0.0.0.0", port))
        except OSError: continue
        print(port); break')"
  echo "${port:-5268}"
}

write_unit() {
  cat > "$UNIT" <<UNIT
[Unit]
Description=Lanternkeep, a start page for your own apps
After=network-online.target
Wants=network-online.target

[Service]
User=$APP
Environment=HUB_PORT=$1
Environment=HUB_DATA=$DATA
ExecStart=/usr/bin/python3 -Es $FOLDER/hub.py
Restart=always
RestartSec=3
UMask=0077
MemoryMax=150M
TasksMax=100
NoNewPrivileges=yes
CapabilityBoundingSet=
ProtectSystem=strict
ProtectHome=yes
ReadWritePaths=$DATA
PrivateTmp=yes
PrivateDevices=yes
ProtectKernelTunables=yes
ProtectKernelModules=yes
ProtectControlGroups=yes
RestrictAddressFamilies=AF_INET AF_INET6 AF_UNIX
RestrictNamespaces=yes
RestrictSUIDSGID=yes
LockPersonality=yes
SystemCallArchitectures=native

[Install]
WantedBy=multi-user.target
UNIT
}

# The Update button leaves a note in the data folder. This notices it and runs update.sh, and nothing else.
write_update_units() {
  cat > "/etc/systemd/system/$APP-update.path" <<PATHUNIT
[Unit]
Description=Notices when somebody presses Update in $APP

[Path]
PathExists=$DATA/update-wanted

[Install]
WantedBy=multi-user.target
PATHUNIT
  cat > "/etc/systemd/system/$APP-update.service" <<SERVICE
[Unit]
Description=Updates $APP

[Service]
Type=oneshot
ExecStart=/bin/bash $FOLDER/update.sh
RuntimeDirectory=$APP-update
RuntimeDirectoryPreserve=yes
TimeoutStartSec=15min
SERVICE
}

# The terminal page. Only the hub may open it, and it only starts Debian's own login program.
write_terminal_units() {
  cat > "/etc/systemd/system/$APP-terminal.socket" <<SOCKET
[Unit]
Description=Terminal page of $APP

[Socket]
ListenStream=/run/$APP-terminal.sock
SocketUser=$APP
SocketMode=0600
Accept=yes
MaxConnections=8

[Install]
WantedBy=sockets.target
SOCKET
  cat > "/etc/systemd/system/$APP-terminal@.service" <<SERVICE
[Unit]
Description=An open terminal in $APP
CollectMode=inactive-or-failed

[Service]
ExecStart=/usr/bin/python3 -Es $FOLDER/terminal.py
StandardInput=socket
StandardOutput=journal
StandardError=journal
SERVICE
}

# Installing restarts the hub, which closes its terminal and would stop the installer halfway.
inside_own_terminal() {
  local pid=$$
  while [ "${pid:-0}" -gt 1 ]; do
    case "$(tr '\0' ' ' 2>/dev/null < "/proc/$pid/cmdline")" in *"$FOLDER/terminal.py"*) return 0 ;; esac
    pid="$(sed -n 's/^PPid:[[:space:]]*//p' "/proc/$pid/status" 2>/dev/null)"
  done
  return 1
}

write_password_command() {
  cat > /usr/local/bin/$APP-password <<COMMAND
#!/usr/bin/env bash
# Shows a private link for choosing a new password.
set -euo pipefail
[ "\$(id -u)" = 0 ] || { echo "Type sudo in front of it." >&2; exit 1; }
port="\$(sed -n 's/^Environment=HUB_PORT=//p' $UNIT)"
code="\$(cd / && runuser -u $APP -- env HUB_DATA=$DATA python3 -Es $FOLDER/hub.py setup-code)"
ip="\$(python3 -I -c '
import socket
s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
try: s.connect(("192.0.2.1", 9)); print(s.getsockname()[0])
except OSError: print("YOUR-SERVER")')"
echo "Open this link to choose your password. It works once, for one day:"
echo
echo "    http://\$ip:\$port/setup?code=\$code"
echo
COMMAND
  chmod 755 /usr/local/bin/$APP-password
}

remove() {
  systemctl disable --quiet --now $APP.service 2>/dev/null || true
  systemctl disable --quiet --now $APP-update.path 2>/dev/null || true
  systemctl disable --quiet --now $APP-terminal.socket 2>/dev/null || true
  rm -f "/etc/systemd/system/$APP-terminal.socket" "/etc/systemd/system/$APP-terminal@.service" "/run/$APP-terminal.sock"
  remove_old_parts
  rm -rf "/etc/systemd/system/$APP-update.path" "/etc/systemd/system/$APP-update.service" "/run/$APP-update" "$UNIT" "$DROP" /usr/local/bin/$APP-password "$FOLDER"
  systemctl daemon-reload
  say "Removed. Your list of apps is still in $DATA. To delete that too: sudo rm -r $DATA"
}

main() {
  local port
  [ "$(id -u)" = 0 ] || stop "run this with sudo."
  if [ ! -d /run/systemd/system ] || ! command -v apt-get >/dev/null; then stop "this needs Debian or Ubuntu."; fi
  if inside_own_terminal; then stop "this would close the terminal you are typing in. To update, press Update at the bottom of the hub. Anything else: use the console in Proxmox."; fi
  if [ "${1:-}" = --remove ]; then remove; return; fi
  [ $# = 0 ] || stop "unknown option $1."
  if ! command -v python3 >/dev/null || ! command -v curl >/dev/null; then
    say "Installing Python and curl…"
    apt-get update -qq </dev/null && DEBIAN_FRONTEND=noninteractive apt-get install -y -qq python3 curl ca-certificates </dev/null >/dev/null
  fi
  python3 -I -c 'import sys; sys.exit(sys.version_info < (3, 11))' || stop "this needs Python 3.11 or newer. Debian 12 and 13 have it."

  say "Downloading…"
  WORK="$(mktemp -d)"
  trap 'rm -rf "$WORK"' EXIT
  if [ -n "${SOURCE:-}" ]; then cp -R "$SOURCE" "$WORK/new" # for the automatic tests
  else
    mkdir "$WORK/new"
    curl -fsSL --proto '=https' --retry 3 "https://codeload.github.com/$REPO/tar.gz/$BRANCH" | tar -xz -C "$WORK/new" --strip-components=1 --no-same-owner \
      || stop "the download failed. Check the internet connection, then try again."
  fi
  python3 -I -m py_compile "$WORK/new/hub.py" "$WORK/new/village.py" "$WORK/new/terminal.py" || stop "the download is damaged. Try again."

  say "Installing…"
  id $APP >/dev/null 2>&1 || useradd --system --home-dir "$DATA" --shell /usr/sbin/nologin $APP
  [ -d "$DATA" ] || install -d -o $APP -g $APP -m 700 "$DATA"
  systemctl stop $APP.service 2>/dev/null || true
  port="$(pick_port)"
  remove_old_parts
  rm -rf "$FOLDER"
  install -d -m 755 "$FOLDER" "$FOLDER/static"
  install -m 644 "$WORK/new/hub.py" "$WORK/new/village.py" "$WORK/new/terminal.py" "$WORK/new/update.sh" "$WORK/new/LICENSE" "$FOLDER/"
  install -m 644 "$WORK"/new/static/* "$FOLDER/static/"
  rm -rf "$DROP"
  write_unit "$port"
  write_update_units
  write_terminal_units
  write_password_command
  systemctl daemon-reload
  systemctl reset-failed $APP.service 2>/dev/null || true
  systemctl enable --quiet $APP.service
  systemctl start $APP.service
  systemctl enable --quiet --now $APP-update.path $APP-terminal.socket
  for _ in $(seq 40); do alive "$port" && break; sleep 0.5; done
  alive "$port" || stop "it was installed but doesn't start. See why with: sudo journalctl -u $APP -n 30"

  say ""
  say "Lanternkeep is running."
  if (cd / && runuser -u $APP -- env HUB_DATA="$DATA" python3 -Es "$FOLDER/hub.py" has-password); then
    say "Open it as before, on port $port. Forgot your password? Type: sudo $APP-password"
  else
    $APP-password
  fi
}
main "$@"
exit
