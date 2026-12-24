# shellcheck shell=bash
# Shared by the other scripts and the installer. APP is the only place these scripts keep the product name.
APP=lanternkeep
HOME_DIR=/opt/$APP          # program files, owned by root
DATA_DIR=/var/lib/$APP      # your data and settings, readable only by the app
# shellcheck disable=SC2034
STATE_DIR=/var/lib/$APP-update  # how the last update went, written only by root
SERVICE=$APP.service
DEFAULT_PORT=5268            # also in app/config.py
COMMANDS="update backup restore stats uninstall set-password setup-code test-contract"

say() { printf '%s\n' "$*"; }
need_root() { [ "$(id -u)" = 0 ] || stop "run this with sudo."; }
stop() { printf 'Stopped: %s\n' "$*" >&2; exit 1; }
has_systemd() { [ -d /run/systemd/system ]; }
as_app() {
  # -P: use the installed program, never files that happen to be in the current folder.
  (cd / && exec runuser -u "$APP" -- env APP_ENV_FILE="$DATA_DIR/.env" APP_DATA_DIR="$DATA_DIR" \
    "$HOME_DIR/current/venv/bin/python" -P -m app "$@")
}
port() { sed -n 's/^APP_PORT=\([0-9][0-9]*\).*/\1/p' "$DATA_DIR/.env" 2>/dev/null | tail -1 | grep . || echo "$DEFAULT_PORT"; }

# Questions go to the keyboard, even when the script itself arrives through a pipe.
can_ask() { { : </dev/tty; } 2>/dev/null; }
ask() { printf '%s' "$2" >/dev/tty; IFS= read -r "$1" </dev/tty || true; }

link_commands() {
  local command
  for command in $COMMANDS; do
    ln -sfn "$HOME_DIR/current/scripts/$command.sh" "/usr/local/bin/$APP-$command"
  done
}

# The app itself, the door its page may knock on, the update behind that door, the repair after a power cut,
# and the list of Docker containers with its clock.
UNITS="$APP.service $APP-update.socket $APP-update@.service $APP-update-recover.service $APP-docker.service $APP-docker.timer"
unit_source() { case "$2" in "$APP.service") echo "$1/scripts/app.service" ;; *) echo "$1/packaging/systemd/${2/$APP/app}" ;; esac; }
install_units() { # install_units RELEASE_FOLDER
  local unit from
  for unit in $UNITS; do
    from="$(unit_source "$1" "$unit")"
    if [ -f "$from" ]; then
      sed "s/@APP@/$APP/g" "$from" > "/etc/systemd/system/.$unit.new"
      chmod 644 "/etc/systemd/system/.$unit.new"
      mv -f "/etc/systemd/system/.$unit.new" "/etc/systemd/system/$unit"
    fi
  done
  systemctl daemon-reload
  systemctl enable --quiet "$SERVICE"
  if [ -f "$1/packaging/systemd/app-update.socket" ]; then
    systemctl enable --quiet "$APP-update-recover.service"
    systemctl enable --quiet "$APP-update.socket"
    systemctl start --no-block "$APP-update.socket"
  fi
  if [ -f "$1/packaging/systemd/app-docker.timer" ]; then
    systemctl enable --quiet "$APP-docker.timer"
    systemctl restart --no-block "$APP-docker.timer"
  fi
}

is_alive() {
  "$HOME_DIR/current/venv/bin/python" -I - "$(port)" <<'PY' 2>/dev/null
import sys, urllib.request
opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
opener.open(f"http://127.0.0.1:{sys.argv[1]}/alive", timeout=2)
PY
}
wait_until_alive() {
  for _ in $(seq 60); do is_alive && return 0; sleep 0.5; done
  return 1
}
