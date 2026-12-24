#!/usr/bin/env bash
# Remove the app: sudo lanternkeep-uninstall. Your data stays unless you choose to delete it.
#   --yes          don't ask
#   --delete-data  also delete your projects, history, settings and backups
set -euo pipefail
. "$(dirname "$(readlink -f "$0")")/common.sh"

# Inside a function, because this file deletes itself along the way.
main() {
  need_root
  local yes="" wipe="" answer="" option
  for option in "$@"; do
    case "$option" in
      --yes) yes=1 ;;
      --delete-data) wipe=1 ;;
      *) stop "unknown option $option. Use --yes or --delete-data." ;;
    esac
  done
  if [ -z "$yes" ]; then
    can_ask || stop "there is nobody to ask. Add --yes to go ahead."
    ask answer "Remove the app from this server? [y/N] "
    case "$answer" in [yY]*) ;; *) say "Nothing was removed."; return ;; esac
    if [ -z "$wipe" ] && [ -d "$DATA_DIR" ]; then
      say ""
      say "Your projects, history, settings and backups are in $DATA_DIR."
      ask answer "Press Enter to keep them, or type DELETE to erase them for good: "
      [ "$answer" != DELETE ] || wipe=1
    fi
  fi

  cd /
  if has_systemd; then
    systemctl disable --quiet --now "$APP-update.socket" "$APP-update-recover.service" "$APP-docker.timer" "$SERVICE" 2>/dev/null || true
    for option in $UNITS; do rm -f -- "/etc/systemd/system/$option"; done
    systemctl daemon-reload
  fi
  for option in $COMMANDS; do rm -f -- "/usr/local/bin/$APP-$option"; done
  rm -rf -- "${HOME_DIR:?}" "${STATE_DIR:?}" "/run/${APP:?}-docker"
  if [ -n "$wipe" ]; then
    rm -rf -- "${DATA_DIR:?}"
    userdel "$APP" 2>/dev/null || true
    say "Removed, along with all its data."
  else
    # The account stays too: it owns the data.
    say "Removed. Your data is still in $DATA_DIR, and installing again picks it up."
  fi
}
main "$@"
exit
