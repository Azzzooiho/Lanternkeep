#!/usr/bin/env bash
# Runs inside the test machine, as root.
set -euo pipefail
DATA=/var/lib/lanternkeep URL=http://127.0.0.1:5268
step() { printf '\n== %s\n' "$*"; }
count() { sqlite3 "$DATA/app.db" "SELECT count(*) FROM projects"; }
post() { curl -fsS -o /dev/null -b /tmp/jar -c /tmp/jar -H "Origin: $URL" "$@"; }

git config --global --add safe.directory '*'
git config --global user.name test
git config --global user.email test@example.invalid
git clone -q /src /srv/repo
git -C /srv/repo checkout -q -B main

step "install"
APP_REPO=/srv/repo APP_BRANCH=main bash /srv/repo/scripts/get.sh
systemctl is-active lanternkeep
test "$(stat -c '%U %a' "$DATA")" = "lanternkeep 700"

step "an account and a project"
post -d "code=$(cat "$DATA/setup-code")&name=sam&password=long enough pw&again=long enough pw" "$URL/start"
test ! -e "$DATA/setup-code"
post --data-urlencode "url=$URL/alive" -d 'type=web&name=Itself&text=&affects=&every=30s&slow_ms=3000&timeout=10&codes=200-399' "$URL/projects/new"
test "$(count)" = 1

step "killed four times"
for _ in 1 2 3 4; do systemctl kill -s KILL lanternkeep; sleep 7; done
systemctl is-active lanternkeep
test "$(sqlite3 "$DATA/app.db" 'PRAGMA integrity_check')" = ok

step "update"
git -C /srv/repo commit -q --allow-empty -m newer
lanternkeep-update
test "$(count)" = 1
before="$(readlink /opt/lanternkeep/current)"

step "an update that deletes data and doesn't start"
echo 'DELETE FROM projects;' > /srv/repo/app/db/migrations/9999_bad.sql
sed -i '1a raise SystemExit("broken on purpose")' /srv/repo/app/web/app.py
git -C /srv/repo add -A
git -C /srv/repo commit -q -m broken
if lanternkeep-update; then echo "a broken update was accepted"; exit 1; fi
systemctl is-active lanternkeep
test "$(count)" = 1
test "$(readlink /opt/lanternkeep/current)" = "$before"

step "backup and restore"
lanternkeep-backup
rm "$DATA"/projects/*.toml
lanternkeep-restore "$DATA"/backups/*manual*
test "$(ls "$DATA/projects")" = itself.toml
echo junk > /tmp/junk.tar.gz
if lanternkeep-restore /tmp/junk.tar.gz; then echo "a junk backup was accepted"; exit 1; fi
sleep 3
systemctl is-active lanternkeep
