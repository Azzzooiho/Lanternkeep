#!/usr/bin/env bash
# Runs as root when somebody presses Update in the hub. It takes nothing from the page: it only fetches and runs the normal installer.
# If the new version doesn't start, the old one comes back.
set -uo pipefail
APP=lanternkeep FOLDER=/opt/lanternkeep UNIT=/etc/systemd/system/lanternkeep.service
STATE=/run/$APP-update/state

alive() { curl -fs --noproxy '*' -m 2 -o /dev/null "http://127.0.0.1:$(sed -n 's/^Environment=HUB_PORT=//p' "$UNIT")/alive"; }

main() {
  local work
  echo busy > "$STATE"
  rm -f "/var/lib/$APP/update-wanted"
  work="$(mktemp -d)"
  if ! { cp -a "$FOLDER" "$work/folder" && cp -a "$UNIT" "$work/unit"; }; then echo failed > "$STATE"; exit 1; fi
  if [ -n "${SOURCE:-}" ]; then cp "$SOURCE/install.sh" "$work/install.sh" # for the automatic tests
  else curl -fsSL --proto '=https' --retry 3 -o "$work/install.sh" https://raw.githubusercontent.com/Azzzooiho/lanternkeep/main/install.sh; fi \
    && bash "$work/install.sh" && echo "done" > "$STATE" && { rm -rf "$work"; exit 0; }
  if ! alive; then
    echo "Putting the old version back."
    systemctl stop $APP.service
    rm -rf "$FOLDER" && cp -a "$work/folder" "$FOLDER" && cp -a "$work/unit" "$UNIT"
    systemctl daemon-reload
    systemctl reset-failed $APP.service
    systemctl start $APP.service
  fi
  rm -rf "$work"
  echo failed > "$STATE"
  exit 1
}
main # everything is read by now, so the installer may replace this file
