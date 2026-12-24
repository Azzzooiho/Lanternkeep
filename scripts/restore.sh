#!/usr/bin/env bash
# Go back to a backup: sudo lanternkeep-restore FILE. What you have now is saved first.
set -euo pipefail
. "$(dirname "$(readlink -f "$0")")/common.sh"
need_root
if [ $# -ne 1 ]; then
  say "Which backup? For example: sudo $APP-restore $DATA_DIR/backups/NAME.tar.gz"
  ls -1t "$DATA_DIR/backups" 2>/dev/null || say "There are no backups yet."
  exit 1
fi
[ -f "$1" ] || stop "there is no file at $1"
# The copy is made by the app's own user. Root never writes in the app's folder, where a planted link could mislead it.
COPY="$DATA_DIR/restore.$$"
as_user() { (cd / && runuser -u "$APP" -- "$@"); }
trap 'as_user rm -f -- "${COPY:?}"' EXIT
as_user bash -c 'umask 077; set -C; cat > "$1"' _ "$COPY" < "$1"
has_systemd && systemctl stop "$SERVICE"
RESULT=0
as_app restore "$COPY" || RESULT=$?
has_systemd && systemctl start "$SERVICE"
[ "$RESULT" = 0 ] || stop "nothing was restored. Your data is as it was."
if has_systemd; then wait_until_alive || stop "the data is back, but the app did not start. See why with: journalctl -u $SERVICE -n 50"; fi
