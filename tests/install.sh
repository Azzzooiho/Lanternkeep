#!/usr/bin/env bash
# Installs, updates and removes the hub on a clean system: tests/install.sh IMAGE. Needs Docker.
# OLD=1 first installs the published version 0.6.0, which the hub has to replace. BASE: a ready image with systemd.
set -euo pipefail
cd "$(dirname "$0")/.."
name="hub-test-${1//[^a-z0-9]/-}"
trap 'docker rm -f "$name" >/dev/null 2>&1 || true' EXIT
if [ -z "${BASE:-}" ]; then
  BASE="$name"
  printf 'FROM %s\nRUN apt-get update -qq && apt-get install -y -qq systemd systemd-sysv curl ca-certificates >/dev/null\nCMD ["/sbin/init"]\n' "$1" | docker build -q -t "$BASE" - >/dev/null
fi
docker run -d --name "$name" --privileged --cgroupns=host -v /sys/fs/cgroup:/sys/fs/cgroup:rw --tmpfs /run --tmpfs /run/lock -v "$PWD:/hub:ro" "$BASE" >/dev/null
for _ in $(seq 40); do case "$(docker exec "$name" systemctl is-system-running 2>/dev/null || true)" in running | degraded) break ;; esac; sleep 1; done
if [ -n "${OLD:-}" ]; then
  curl -fsSL https://raw.githubusercontent.com/Azzzooiho/lanternkeep/v0.6.0/packaging/install.sh | docker exec -i "$name" bash
  docker exec "$name" systemctl is-active lanternkeep.service lanternkeep-update.socket lanternkeep-docker.timer
fi
docker exec -i -e OLD="${OLD:-}" -e COCKPIT="${COCKPIT:-}" "$name" bash -s <<'INSIDE'
set -euo pipefail
fail() { echo "FAILED: $*"; journalctl -u lanternkeep -n 20 --no-pager; exit 1; }
U=http://127.0.0.1:5268 D=/var/lib/lanternkeep
if [ -n "$OLD" ]; then before="$(cd $D && find . -name '*.db' -o -name '*.toml' -o -name .env | sort)"; [ -n "$before" ] || fail "no old data"; fi
SOURCE=/hub bash /hub/install.sh | tee /tmp/out
link="$(grep -o '/setup?code=[A-Za-z0-9_-]*' /tmp/out)" || fail "no link"
curl -fsS "$U$link" | grep -q "Choose a password" || fail "the link doesn't open"
curl -fsS -o /dev/null -c /tmp/c --data-urlencode "code=${link#*=}" -d "password=lamp oil 42&again=lamp oil 42" $U/setup
curl -fsS -o /dev/null -b /tmp/c -d "name=Magpie&url=http://magpie.lan" $U/app
curl -fsS -b /tmp/c $U/ | grep -q magpie.lan || fail "the app isn't on the page"
[ "$(stat -c '%a %U' $D/hub.json)" = "600 lanternkeep" ] || fail "others can read the file"
[ "$(ps -o user= -p "$(systemctl show -p MainPID --value lanternkeep)" 2>/dev/null || stat -c %U "/proc/$(systemctl show -p MainPID --value lanternkeep)")" != root ] || fail "it runs as root"
if [ -n "$OLD" ]; then
  [ "$(cd $D && find . -name '*.db' -o -name '*.toml' -o -name .env | sort)" = "$before" ] || fail "old data is gone"
fi
left="$(ls /etc/systemd/system /usr/local/bin | grep '^lanternkeep' | sort | xargs)"
[ "$left" = "lanternkeep-password lanternkeep-update.path lanternkeep-update.service lanternkeep.service" ] || fail "left behind: $left"
echo "== update"
SOURCE=/hub bash /hub/install.sh | tee /tmp/out
grep -q "as before, on port 5268" /tmp/out || fail "the update asks for a password again"
curl -fsS -b /tmp/c $U/ | grep -q magpie.lan || fail "the update lost the app or the login"
echo "== update button"
state() { for _ in $(seq 120); do s="$(curl -fs -b /tmp/c $U/updating/state || true)"; [ -z "$s" ] || [ "$s" = busy ] || break; sleep 0.5; done; echo "$s"; }
press() { sleep 1; page="$(curl -fsS -o /dev/null -w '%{redirect_url}' -b /tmp/c -X POST $U/update)"; [ "$(state)" = "$1" ] || { journalctl -u lanternkeep-update -n 30 --no-pager; fail "the button says $(state), not $1"; }; curl -fsS -b /tmp/c "$page" | grep -q "$2" || fail "no '$2' after pressing"; }
cp -R /hub /tmp/new
mkdir /etc/systemd/system/lanternkeep-update.service.d
printf '[Service]\nEnvironment=SOURCE=/tmp/new\n' > /etc/systemd/system/lanternkeep-update.service.d/test.conf
systemctl daemon-reload
press "done" "already had the newest"
echo "/* newer */" >> /tmp/new/static/hub.css
press "done" "new version is running"
grep -q newer /opt/lanternkeep/static/hub.css || fail "the button didn't install the new version"
echo "raise SystemExit('broken on purpose')" >> /tmp/new/village.py
press failed "didn't work"
curl -fsS -b /tmp/c $U/ | grep -q magpie.lan || fail "the old version didn't come back"
rm -r /etc/systemd/system/lanternkeep-update.service.d
if [ -n "$COCKPIT" ]; then
  echo "== terminal"
  curl -fsS -b /tmp/c $U/terminal | grep -q "isn't on this server yet" || fail "no steps for the terminal"
  command="$(cd /opt/lanternkeep && python3 -c 'import hub; print(hub.COCKPIT_INSTALL.replace("sudo ", ""))')"
  DEBIAN_FRONTEND=noninteractive bash -c "$command" </dev/null >/tmp/apt 2>&1 || { tail -5 /tmp/apt; fail "Cockpit doesn't install"; }
  curl -fsS -b /tmp/c $U/terminal | grep -q "https://127.0.0.1:9090/system/terminal" || fail "the hub doesn't find Cockpit"
fi
echo "== crash"
systemctl kill -s KILL lanternkeep; sleep 5
curl -fsS $U/alive | grep -qx ok || fail "it doesn't come back"
systemctl is-enabled --quiet lanternkeep || fail "it won't start with the machine"
echo "memory: $(( $(systemctl show -p MemoryCurrent --value lanternkeep) / 1048576 )) MB"
echo "== forgotten password"
lanternkeep-password | grep -q "/setup?code=" || fail "no new link"
echo "== remove"
bash /hub/install.sh --remove
! curl -fs $U/alive || fail "still running"
[ -z "$(ls -d /opt/lanternkeep /etc/systemd/system/lanternkeep* /usr/local/bin/lanternkeep* 2>/dev/null)" ] || fail "parts are left"
[ -f $D/hub.json ] || fail "the list of apps is gone"
echo "ALL FINE"
INSIDE
