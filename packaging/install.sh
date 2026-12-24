#!/usr/bin/env bash
# SPDX-License-Identifier: AGPL-3.0-or-later
# Installs Lanternkeep on Debian 12 or 13, or updates it. As root:
#   curl -fsSL https://raw.githubusercontent.com/Azzzooiho/lanternkeep/main/packaging/install.sh | sudo bash
#
# It refuses a release that is unsigned, changed or older. An update saves your data first and undoes itself if the
# new version doesn't work. It never asks a question. Options, after "bash -s --":
#   --test-versions   also accept test versions
#   --any-system      try on a system this was never tested on
# "Update now" in the browser runs this same script, through a small systemd service (--web).
set -euo pipefail
umask 022 # the app itself must be able to read the program, however strict this server is

APP=lanternkeep
TITLE=Lanternkeep
REPO=Azzzooiho/lanternkeep                      # also in app/config.py
API=https://api.github.com
DOWNLOADS="https://github.com/$REPO/releases/download"
PROTOCOL="=https"
# The public halves of the keys that may sign a release, separated by a space. Two only while a key is being replaced.
SIGNING_KEYS="RWQMUrSsnyDf1FZrpnCOA+nlLnIE73hjTb29MOGB+09PiH1+H66jRFZz"
HOME_DIR=/opt/$APP
STATE_DIR=/var/lib/$APP-update                  # only root writes here; the app reads state.json
MOST_BYTES=209715200

WEB="" CHANNEL=stable ANY_SYSTEM="" WORK="" STARTED="$(date +%s)" INSTALLED="" WANTED="" OLD="" BACKUP=""

say() { printf '%s\n' "$*"; }

# What the browser shows. Every value is a fixed word or a checked version number.
state() { # state PHASE [PROBLEM]
  install -d -m 755 "$STATE_DIR"
  printf '{"phase":"%s","from":"%s","to":"%s","started":%s,"at":%s,"problem":"%s"}\n' \
    "$1" "$INSTALLED" "$WANTED" "$STARTED" "$(date +%s)" "${2:-}" > "$STATE_DIR/.state"
  chmod 644 "$STATE_DIR/.state"
  mv -f "$STATE_DIR/.state" "$STATE_DIR/state.json"
}

stop_with() { # stop_with PROBLEM MESSAGE: nothing was changed
  [ -z "$INSTALLED" ] || state failed "$1"
  printf 'Stopped: %s\n' "$2" >&2
  exit 1
}

get() { curl -fsSL --proto "$PROTOCOL" --proto-redir "$PROTOCOL" --connect-timeout 15 --max-time 600 --retry 2 --max-filesize "$MOST_BYTES" -o "$2" "$1" </dev/null; }

check_system() {
  [ "$(id -u)" = 0 ] || { say "Stopped: this needs root. Put sudo before bash, or before the command." >&2; exit 1; }
  local system
  system="$(. /etc/os-release 2>/dev/null; printf '%s %s' "${ID:-unknown}" "${VERSION_ID:-}")"
  case "$system" in
    "debian 12" | "debian 13") ;;
    *) [ -n "$ANY_SYSTEM" ] || stop_with system "this is $system. $TITLE supports Debian 12 and 13. Add --any-system to try anyway." ;;
  esac
  [ "$(uname -m)" = x86_64 ] || stop_with system "this machine has a $(uname -m) processor. Only ordinary 64-bit Intel and AMD machines are supported."
  [ -d /run/systemd/system ] || stop_with system "systemd isn't running here, so $TITLE couldn't start with the machine."
}

install_needs() {
  local missing=()
  command -v curl >/dev/null || missing+=(curl)
  [ -e /etc/ssl/certs/ca-certificates.crt ] || missing+=(ca-certificates)
  command -v python3 >/dev/null || missing+=(python3)
  python3 -c 'import ensurepip, venv' 2>/dev/null || missing+=(python3-venv)
  command -v minisign >/dev/null || missing+=(minisign)
  [ "${#missing[@]}" -gt 0 ] || return 0
  say "Installing what is missing: ${missing[*]}"
  { apt-get update -qq && DEBIAN_FRONTEND=noninteractive apt-get install -y -qq --no-install-recommends "${missing[@]}"; } </dev/null >/dev/null \
    || stop_with build "Debian could not install ${missing[*]}. Check the internet connection, then try again."
}

# The newest version in GitHub's list. Prints nothing if there is none.
newest() {
  python3 -I - "$1" "$CHANNEL" <<'PY'
import json, re, sys
shape = re.compile(r"(\d{1,6})\.(\d{1,6})\.(\d{1,6})(?:-([0-9A-Za-z]{1,16}(?:\.[0-9A-Za-z]{1,16}){0,3}))?")
def order(m):
    test = tuple((0, int(p), "") if p.isdigit() else (1, 0, p) for p in m[4].split(".")) if m[4] else ()
    return (int(m[1]), int(m[2]), int(m[3]), 0 if test else 1, test)
found = []
for item in json.load(open(sys.argv[1], encoding="utf-8")):
    m = shape.fullmatch(str(item.get("tag_name", "")).removeprefix("v"))
    if m and not item.get("draft") and (sys.argv[2] == "test" or not (item.get("prerelease") or m[4])):
        found.append((order(m), m[0]))
print(max(found)[1] if found else "")
PY
}

# "~" sorts before the release it leads to, so 1.0.0-rc.1 is older than 1.0.0.
newer() { dpkg --compare-versions "${1/-/\~}" gt "${2/-/\~}"; }

# Proves that the file is version $WANTED, made by the owner of the signing key, and unchanged.
verify() {
  local key comment="" expected
  [ -n "$SIGNING_KEYS" ] || stop_with no_key "this copy of the installer has no signing key in it, so it can't trust any release."
  for key in $SIGNING_KEYS; do
    comment="$(minisign -V -Q -P "$key" -m "$WORK/checksums.txt" -x "$WORK/checksums.txt.minisig" 2>/dev/null)" && break
    comment=""
  done
  [ -n "$comment" ] || stop_with signature "version $WANTED isn't signed with the right key, so it was refused."
  # The signed comment names the version, so an old release can't be passed off as a new one.
  [ "$comment" = "$APP $WANTED" ] || stop_with signature "the signature belongs to \"$comment\", not to version $WANTED, so it was refused."
  expected="$(awk -v f="${APP}_$WANTED.tar.gz" '$2 == f { print $1 }' "$WORK/checksums.txt")"
  [ -n "$expected" ] && [ "$expected" = "$(sha256sum "$WORK/release.tar.gz" | cut -d' ' -f1)" ] \
    || stop_with changed "the download of version $WANTED doesn't match its signed checksum, so it was refused."
}

download() {
  local from="$DOWNLOADS/v$WANTED"
  say "Downloading version $WANTED…"
  if ! get "$from/${APP}_$WANTED.tar.gz" "$WORK/release.tar.gz" || ! get "$from/checksums.txt" "$WORK/checksums.txt"; then
    stop_with download "version $WANTED could not be downloaded. Check the internet connection, then try again."
  fi
  get "$from/checksums.txt.minisig" "$WORK/checksums.txt.minisig" || stop_with signature "version $WANTED isn't signed, so it was refused."
  verify
  say "The signature is right."
}

# Each version gets its own folder, so the old one stays complete until the new one works.
build() {
  RELEASE="$HOME_DIR/releases/$WANTED-$(date +%Y%m%d%H%M%S)"
  mkdir -p "$RELEASE"
  { tar -xzf "$WORK/release.tar.gz" -C "$RELEASE" --no-same-owner --no-same-permissions \
    && [ "$(cat "$RELEASE/VERSION")" = "$WANTED" ] \
    && python3 -m venv "$RELEASE/venv" \
    && "$RELEASE/venv/bin/python" -I -m pip install --quiet --no-index --no-cache-dir --disable-pip-version-check --find-links "$RELEASE/wheels" -r "$RELEASE/requirements.txt" \
    && "$RELEASE/venv/bin/python" -I -m pip install --quiet --no-index --no-cache-dir --disable-pip-version-check --no-deps "$RELEASE"/wheels/homelab_watcher-*.whl \
    && rm -rf -- "${RELEASE:?}/wheels" && chmod -R go-w "$RELEASE"; } </dev/null \
    || { rm -rf -- "${RELEASE:?}"; stop_with build "version $WANTED could not be prepared. Check the free disk space with: df -h"; }
  # From here on use the shared pieces of the version that was just checked.
  # shellcheck source=../scripts/common.sh
  . "$RELEASE/scripts/common.sh"
}

prepare_data() {
  local free
  id "$APP" >/dev/null 2>&1 || useradd --system --home-dir "$DATA_DIR" --shell /usr/sbin/nologin "$APP"
  [ -d "$DATA_DIR" ] || install -d -o "$APP" -g "$APP" -m 700 "$DATA_DIR"
  free="$(free_port)"
  # Inside that folder only the app's own user writes, never root: if the app were ever taken over, a planted link
  # could otherwise make root change any file on this machine.
  # Always write the port down, so a later change of the default never moves this server.
  (cd / && runuser -u "$APP" -- bash -c 'umask 077; cd "$1" && mkdir -p projects && { [ -e .env ] || cat > .env; } \
    && { grep -q "^APP_PORT=[0-9]" .env || printf "\nAPP_PORT=%s\n" "$2" >> .env; }' _ "$DATA_DIR" "$free") < "$RELEASE/.env.example" \
    || stop_with build "the settings file $DATA_DIR/.env could not be written."
}

free_port() {
  python3 -I - "${APP_PORT:-$DEFAULT_PORT}" <<'PY'
import socket, sys
first = int(sys.argv[1])
for port in range(first, first + 50):
    with socket.socket() as s:
        s.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        try:
            s.bind(("0.0.0.0", port))
        except OSError:
            continue
        print(port)
        break
else:
    print(first)
PY
}

switch_to() { ln -sfn "$1" "$HOME_DIR/.next" && mv -fT "$HOME_DIR/.next" "$HOME_DIR/current"; }

# Healthy means: it answers, and still does a few seconds later.
healthy() {
  local tries
  for tries in $(seq 90); do
    is_alive && break
    # Crashing again and again won't get better by waiting.
    [ "$tries" -lt 90 ] && [ "$(systemctl show -p NRestarts --value "$SERVICE")" -lt 3 ] || return 1
    sleep 0.5
  done
  for _ in 1 2 3 4 5; do sleep 1; is_alive || return 1; done
}

# Put the previous version and its data back. `pending` is on disk while an update is under way, so this also works
# after a power cut, at the next start of the machine.
go_back() { # go_back PROBLEM [starting-up]
  state undoing "$1"
  say "The new version didn't work. Going back to the previous one…"
  # While the machine starts, the app isn't running yet, and stopping it would cancel its automatic start.
  [ "${2:-}" = starting-up ] || systemctl stop "$SERVICE" 2>/dev/null || true
  switch_to "$OLD"
  if ! as_app restore "$BACKUP" </dev/null >/dev/null; then
    say "Stopped: going back failed too. Your data is safe in $BACKUP. Free some disk space, then type: sudo $APP-update" >&2
    state failed undo
    exit 1
  fi
  install_units "$OLD"
  rm -f "$STATE_DIR/pending"
  if [ "${2:-}" = starting-up ]; then
    systemctl start --no-block "$SERVICE" # it waits for this script to finish
  else
    systemctl start "$SERVICE" || true
    wait_until_alive || say "The previous version didn't start either. See why with: sudo journalctl -u $SERVICE -n 50" >&2
  fi
  state undone "$1"
}

unfinished() { # after a power cut in the middle of an update
  [ -s "$STATE_DIR/pending" ] || return 1
  { IFS= read -r OLD; IFS= read -r BACKUP; IFS= read -r INSTALLED; IFS= read -r WANTED; } < "$STATE_DIR/pending"
}

update() {
  OLD="$(readlink -f "$HOME_DIR/current")"
  state installing
  systemctl stop "$SERVICE" 2>/dev/null || true
  if ! BACKUP="$(as_app backup --label before-update </dev/null)"; then
    systemctl start "$SERVICE" || true
    rm -rf -- "${RELEASE:?}"
    stop_with backup "your data could not be saved first, so nothing was updated. Check the free disk space with: df -h"
  fi
  [[ "$BACKUP" =~ ^$DATA_DIR/backups/[A-Za-z0-9.-]+$ ]] || BACKUP="" # exactly one ordinary path
  [ -n "$BACKUP" ] || { systemctl start "$SERVICE" || true; stop_with backup "your data could not be saved first, so nothing was updated."; }
  say "Your data was saved in $BACKUP"
  printf '%s\n%s\n%s\n%s\n' "$OLD" "$BACKUP" "$INSTALLED" "$WANTED" > "$STATE_DIR/.pending"
  sync "$STATE_DIR/.pending"
  mv -f "$STATE_DIR/.pending" "$STATE_DIR/pending"
  switch_to "$RELEASE"
  if as_app migrate </dev/null >/dev/null && install_units "$RELEASE" && systemctl start "$SERVICE" && healthy; then
    rm -f "$STATE_DIR/pending"
  else
    go_back start
    say "Stopped: the update was undone. You still have version $INSTALLED, and your data is as it was." >&2
    exit 1
  fi
}

first_install() {
  switch_to "$RELEASE"
  as_app migrate </dev/null >/dev/null
  install_units "$RELEASE"
  systemctl start "$SERVICE"
  healthy || stop_with start "it was installed but did not start. See why with: sudo journalctl -u $SERVICE -n 50"
}

clean_up() { # keep this version and the previous one
  local folder keep
  keep="$(readlink -f "$HOME_DIR/current")"
  for folder in "${HOME_DIR:?}"/releases/*/; do
    folder="${folder%/}"
    [ "$folder" = "$keep" ] || [ "$folder" = "$OLD" ] || rm -rf -- "${folder:?}"
  done
  rm -rf -- "${HOME_DIR:?}/code" "${HOME_DIR:?}/source"  # from version 0.1
}

summary() {
  local address code
  say ""
  say "$TITLE $WANTED is running. Open one of these addresses in your browser:"
  # Without the private networks that Docker and virtual machines make for themselves.
  for address in $(if command -v ip >/dev/null; then
    ip -4 -o addr show scope global | awk '$2 !~ /^(docker|br-|veth|virbr)/ { sub("/.*", "", $4); print $4 }'
  else hostname -I | tr ' ' '\n' | grep -v '^172[.]17[.]'; fi 2>/dev/null); do
    case "$address" in *:*) ;; *) say "    http://$address:$(port)" ;; esac
  done
  code="$(as_app setup-code </dev/null)"
  if [ -n "$code" ]; then
    say ""
    say "Your setup code, for creating your account:"
    say "    $code"
    say "To see it again: sudo $APP-setup-code"
  fi
}

main() {
  local recover="" word=""
  while [ $# -gt 0 ]; do
    case "$1" in
      --web) WEB=1 ;;
      --recover) recover=1 ;;
      --test-versions) CHANNEL="test" ;;
      --any-system) ANY_SYSTEM=1 ;;
      *) say "Stopped: unknown option $1. Use --test-versions or --any-system." >&2; exit 1 ;;
    esac
    shift
  done
  if [ -n "$WEB" ]; then
    IFS= read -r -t 5 -n 10 word || true
    [ "$word" != test ] || CHANNEL="test"
    exec </dev/null
    ANY_SYSTEM=1  # it is already running here
  fi
  [ -z "$recover" ] || ANY_SYSTEM=1
  check_system

  install -d -m 755 "$STATE_DIR" "$HOME_DIR" "$HOME_DIR/releases"
  exec 9> "$STATE_DIR/lock"
  flock -n 9 || { say "Stopped: another update is running. Wait a minute, then try again." >&2; exit 1; }

  if unfinished; then
    # shellcheck source=../scripts/common.sh
    . "$HOME_DIR/current/scripts/common.sh"
    say "The last update was cut off."
    go_back power ${recover:+starting-up}
  fi
  [ -z "$recover" ] || exit 0

  if [ -e "$HOME_DIR/current" ]; then
    INSTALLED="$(cat "$HOME_DIR/current/VERSION" 2>/dev/null || echo 0.1.0)"
    WANTED="$INSTALLED"
    state checking
  fi
  WORK="$(mktemp -d)"
  trap 'rm -rf -- "${WORK:?}"' EXIT
  [ -n "$WEB" ] || install_needs
  get "$API/repos/$REPO/releases?per_page=20" "$WORK/list.json" \
    || stop_with download "GitHub could not be reached. Check that this machine is connected to the internet, then try again."
  WANTED="$(newest "$WORK/list.json")" || stop_with download "GitHub gave an answer that makes no sense. Try again later."
  [ -n "$WANTED" ] || stop_with download "no version has been published yet."

  if [ -n "$INSTALLED" ] && ! newer "$WANTED" "$INSTALLED"; then
    # shellcheck source=../scripts/common.sh
    . "$HOME_DIR/current/scripts/common.sh"
    if [ "$WANTED" != "$INSTALLED" ] || is_alive; then
      WANTED="$INSTALLED"
      state current
      say "You already have the newest version, $INSTALLED."
      [ -n "$WEB" ] || summary
      exit 0
    fi
    say "Version $INSTALLED is installed but doesn't answer, so it is installed again."
  fi

  download
  say "Installing…"
  build
  prepare_data
  if [ -n "$INSTALLED" ]; then update; else first_install; fi
  link_commands
  clean_up
  state "done"
  [ -n "$WEB" ] || summary
}
main "$@"
exit
