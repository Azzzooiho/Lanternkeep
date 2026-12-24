# shellcheck shell=bash
# Shared by the other scripts. APP is the only place the scripts keep the product name.
APP=lanternkeep
HOME_DIR=/opt/$APP          # program files, owned by root
DATA_DIR=/var/lib/$APP      # your data and settings, readable only by the app
SERVICE=$APP.service
DEFAULT_PORT=5268            # also in app/config.py
COMMANDS="update backup restore stats uninstall set-password"

say() { printf '%s\n' "$*"; }
stop_with() { printf 'Stopped: %s\n' "$*" >&2; exit 1; }
need_root() { [ "$(id -u)" = 0 ] || stop_with "run this with sudo."; }
has_systemd() { [ -d /run/systemd/system ]; }
as_app() {
  # -P: use the installed program, never files that happen to be in the current folder.
  (cd / && exec runuser -u "$APP" -- env APP_ENV_FILE="$DATA_DIR/.env" APP_DATA_DIR="$DATA_DIR" \
    "$HOME_DIR/current/venv/bin/python" -P -m app "$@")
}
port() { sed -n 's/^APP_PORT=\([0-9][0-9]*\).*/\1/p' "$DATA_DIR/.env" 2>/dev/null | tail -1 | grep . || echo "$DEFAULT_PORT"; }

# Questions go to the keyboard, even when the script itself arrives through "curl | bash".
can_ask() { { : </dev/tty; } 2>/dev/null; }
ask() { printf '%s' "$2" >/dev/tty; IFS= read -r "$1" </dev/tty || true; }

link_commands() {
  local command
  for command in $COMMANDS; do
    ln -sfn "$HOME_DIR/current/scripts/$command.sh" "/usr/local/bin/$APP-$command"
  done
}

install_service() {
  sed "s/@APP@/$APP/g" "$HOME_DIR/current/scripts/app.service" > "/etc/systemd/system/$SERVICE"
  chmod 644 "/etc/systemd/system/$SERVICE"
  systemctl daemon-reload
}

# Put one version of the program in its own folder, so the old one stays until the new one works.
build_release() { # build_release SOURCE_FOLDER -> sets RELEASE
  RELEASE="$HOME_DIR/releases/$(date +%Y%m%d-%H%M%S)"
  mkdir -p "$RELEASE"
  tar -C "$1" --exclude=./.git --exclude=./.env --exclude=./data --exclude=./.venv -cf - . | tar -C "$RELEASE" --no-same-owner -xf -
  python3 -m venv "$RELEASE/venv"
  "$RELEASE/venv/bin/pip" install --quiet --no-cache-dir --disable-pip-version-check -r "$RELEASE/requirements.txt"
  "$RELEASE/venv/bin/pip" install --quiet --no-cache-dir --disable-pip-version-check --no-deps "$RELEASE"
  chmod -R go-w "$RELEASE"
}

wait_until_alive() {
  for _ in $(seq 40); do
    "$HOME_DIR/current/venv/bin/python" - "$(port)" <<'PY' 2>/dev/null && return 0
import sys, urllib.request
opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
opener.open(f"http://127.0.0.1:{sys.argv[1]}/alive", timeout=2)
PY
    sleep 0.5
  done
  return 1
}
