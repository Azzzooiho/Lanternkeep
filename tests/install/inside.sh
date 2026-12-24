#!/usr/bin/env bash
# Runs inside the test machine, as root: inside.sh STEP
set -Eeuo pipefail
DATA=/var/lib/lanternkeep STATE=/var/lib/lanternkeep-update/state.json URL=http://127.0.0.1:5268 SITE=/root/site
step() { printf '\n== %s\n' "$*"; }
fail() { echo "FAILED: $*"; cat "$STATE" || true; journalctl --no-pager -n 40 || true; exit 1; }
trap 'fail "line $LINENO"' ERR
sql() { python3 -c 'import sqlite3, sys; print(sqlite3.connect(sys.argv[1]).execute(sys.argv[2]).fetchone()[0])' "$DATA/app.db" "$1"; }
page() { curl -fsS --noproxy '*' -b /root/jar -c /root/jar -H "Origin: $URL" "$@"; }
version() { cat /opt/lanternkeep/current/VERSION; }
is() { [ "$1" = "$2" ] || fail "expected \"$2\", got \"$1\""; }
publish() { # publish VERSION...: what "GitHub" lists
  mkdir -p "$SITE/repos/Azzzooiho/lanternkeep"
  ln -sfn /releases/download "$SITE/download"
  python3 - "$@" > "$SITE/repos/Azzzooiho/lanternkeep/releases" <<'PY'
import json, sys
print(json.dumps([{"tag_name": f"v{v}", "draft": False, "prerelease": "-" in v, "body": f"- Notes of {v}"} for v in sys.argv[1:]]))
PY
  curl -fs --noproxy '*' -o /dev/null http://127.0.0.1:8099/ || systemd-run -q --unit fake-github-$RANDOM python3 -m http.server 8099 -b 127.0.0.1 -d "$SITE"
  for _ in $(seq 20); do curl -fs --noproxy '*' -o /dev/null http://127.0.0.1:8099/ && break; sleep 0.3; done
}
press_update() { # the way the browser does it. Sets RESULT to the last phase
  page -o /dev/null -X POST -d '' "$URL/about/check"
  grep -q "Notes of $1" <<< "$(page "$URL/about")" || fail "version $1 isn't offered"
  page -o /dev/null -X POST -d '' "$URL/about/update"
  sleep 2
  for _ in $(seq 120); do
    RESULT="$(sed 's/.*"phase":"\([a-z]*\)".*/\1/' "$STATE")"
    case "$RESULT" in checking | installing | undoing) sleep 0.5 ;; *) break ;; esac
  done
  sleep 1
}
healthy() { systemctl is-active --quiet lanternkeep && page "$URL/alive" >/dev/null && is "$(sql 'SELECT count(*) FROM projects')" "${PROJECTS:-2}"; }

install() {
  step "a clean install"
  publish 0.9.0
  # shellcheck disable=SC2086
  bash -s -- $OPTIONS < /releases/install.sh | tee /root/out
  is "$(version)" 0.9.0
  is "$(stat -c '%U %a' "$DATA")" "lanternkeep 700"
  code="$(cat "$DATA/setup-code")"
  grep -q "$code" /root/out
  grep -Eq "http://[0-9.]+:5268" /root/out
  is "$(lanternkeep-setup-code)" "$code"
  step "an account needs the setup code"
  is "$(page -o /dev/null -w '%{http_code}' -d 'code=AAAA-AAAA&name=sam&password=long enough pw&again=long enough pw' "$URL/start" 2>/dev/null || true)" 400
  page -o /dev/null -d "code=$code&name=sam&password=long enough pw&again=long enough pw" "$URL/start"
  test ! -e "$DATA/setup-code"
  page -o /dev/null --data-urlencode "url=$URL/alive" -d 'type=web&name=Itself&text=&affects=&every=30s&slow_ms=3000&timeout=10&codes=200-399' "$URL/projects/new"
  PROJECTS=1 healthy
  step "a project made with the kit, and the contract tester"
  systemd-run -q --unit woodpile python3 "$(find /opt/lanternkeep -path '*kit/woodpile/woodpile.py' | head -1)" /
  sleep 2
  lanternkeep-test-contract http://127.0.0.1:8091 | tee /root/tester
  grep -q Woodpile /root/tester
  if echo '{"contract": 1}' | lanternkeep-test-contract -; then fail "the tester accepted a wrong page"; fi
  step "the install command again"
  # shellcheck disable=SC2086
  bash -s -- $OPTIONS < /releases/install.sh | grep "newest version"
  step "the list of Docker containers, for the app and nobody else"
  systemctl is-active --quiet lanternkeep-docker.timer
  test ! -e /run/lanternkeep-docker/containers.json
  python3 -c 'import socket; socket.socket(socket.AF_UNIX).bind("/run/docker.sock")'
  cat > /usr/local/bin/docker <<'SH'
#!/bin/sh
[ "$1" = ps ] && echo abc || echo '{"name":"/demo","state":"running","health":"","restarts":0,"exit":0}'
SH
  chmod 755 /usr/local/bin/docker
  systemctl start lanternkeep-docker.service
  runuser -u lanternkeep -- cat /run/lanternkeep-docker/containers.json | python3 -c 'import json, sys; assert json.load(sys.stdin)["containers"][0]["name"] == "/demo"'
  is "$(stat -c '%U %G %a' /run/lanternkeep-docker)" "root lanternkeep 750"
  if runuser -u nobody -- cat /run/lanternkeep-docker/containers.json 2>/dev/null; then fail "anyone can read the list"; fi
  step "this server and its services"
  echo "groups that may ping: $(cat /proc/sys/net/ipv4/ping_group_range)"
  page -o /dev/null -d 'what=machine' "$URL/homelab/watch"
  page -o /dev/null -d 'type=service&unit=lanternkeep&label=&affects=&every=20s' "$URL/projects/this-server/checks/new"
  for _ in $(seq 40); do [ "$(sql "SELECT count(*) FROM check_state WHERE message IN ('service.ok', 'machine.up')")" = 2 ] && break; sleep 0.5; done
  is "$(sql "SELECT count(*) FROM check_state WHERE message IN ('service.ok', 'machine.up')")" 2
  step "killed four times"
  for _ in 1 2 3 4; do systemctl kill -s KILL lanternkeep; sleep 7; done
  healthy
  is "$(sql 'PRAGMA integrity_check')" ok
}
update() {
  step "Update now, in the browser"
  publish 0.9.0 0.9.1
  press_update 0.9.1
  is "$RESULT $(version)" "done 0.9.1"
  healthy
  publish 0.9.1 0.9.2
  step "a planted link can't make root change another file"
  echo untouched > /root/victim
  chmod 600 /root/victim
  mv "$DATA/.env" /root/env.saved
  ln -s /root/victim "$DATA/.env"
  ln -s /root "$DATA/restore.1"
  if lanternkeep-update; then fail "it went on with a planted link"; fi
  is "$(cat /root/victim) $(stat -c %U /root/victim)" "untouched root"
  rm "$DATA/.env" "$DATA/restore.1"
  mv /root/env.saved "$DATA/.env"
  step "Update now, to a version that deletes data and doesn't start"
  press_update 0.9.2
  is "$RESULT $(version)" "undone 0.9.1"
  healthy
  grep -q "with your data as it was" <<< "$(page "$URL/about")"
}
refuse() {
  before="$(systemctl show -p MainPID --value lanternkeep)"
  for bad in "0.9.3 changed" "0.9.4 signature" "0.9.5 signature" "0.9.6 signature"; do
    step "refuses ${bad}"
    publish 0.9.1 "${bad% *}"
    if lanternkeep-update; then fail "a bad release was accepted"; fi
    grep -q "\"phase\":\"failed\".*\"problem\":\"${bad#* }\"" "$STATE"
  done
  step "never goes to an older version"
  publish 0.9.0
  lanternkeep-update
  is "$(version)" 0.9.1
  is "$(systemctl show -p MainPID --value lanternkeep)" "$before" # it kept running all the time
  healthy
  step "only one word is taken from the app, and only from the app"
  is "$(stat -c '%U %G %a' /run/lanternkeep-update.sock)" "root lanternkeep 660"
  if runuser -u nobody -- python3 -c 'import socket; socket.socket(socket.AF_UNIX).connect("/run/lanternkeep-update.sock")' 2>/dev/null; then fail "anyone can knock"; fi
}
cut_off() {
  step "an update that is cut off halfway"
  publish 0.9.1 0.9.7
  systemd-run -q --unit cut-off lanternkeep-update
  for _ in $(seq 120); do [ "$(version)" != 0.9.7 ] || break; sleep 0.5; done
  is "$(version)" 0.9.7
  for _ in $(seq 40); do [ "$(sql 'SELECT count(*) FROM projects')" != 0 ] || break; sleep 0.5; done
  is "$(sql 'SELECT count(*) FROM projects')" 0
  sync
}
after_power_cut() {
  step "after the power came back"
  for _ in $(seq 40); do page "$URL/alive" >/dev/null 2>&1 && break; sleep 0.5; done
  is "$(version)" 0.9.1
  healthy
  grep -q '"phase":"undone".*"problem":"power"' "$STATE"
  test ! -e /var/lib/lanternkeep-update/pending
}
restore() {
  step "backup and restore"
  lanternkeep-backup
  rm "$DATA"/projects/*.toml
  lanternkeep-restore "$DATA"/backups/*manual*
  is "$(cd "$DATA/projects" && echo *)" "itself.toml this-server.toml"
  echo junk > /root/junk.tar.gz
  if lanternkeep-restore /root/junk.tar.gz; then fail "a junk backup was accepted"; fi
  sleep 3
  healthy
}
remove() {
  step "uninstall, install again, uninstall for good"
  lanternkeep-uninstall --yes
  test -s "$DATA/app.db"
  test ! -e /opt/lanternkeep
  is "$(find /etc/systemd /usr/local/bin -name '*lanternkeep*' | wc -l)" 0
  publish 0.9.1
  # shellcheck disable=SC2086
  bash -s -- $OPTIONS < /releases/install.sh
  healthy
  lanternkeep-uninstall --yes --delete-data
  test ! -e "$DATA"
}
"$1"
