#!/usr/bin/env bash
# Installs, updates, breaks, restores and removes the app on a clean Debian with systemd.
# Usage: tests/install/run.sh 12|13. Needs Docker and the internet.
set -euo pipefail
cd "$(dirname "$0")/../.."
name="app-install-test-$1"
trap 'docker rm -f "$name" >/dev/null 2>&1 || true' EXIT
printf 'FROM debian:%s\nRUN apt-get update -qq && apt-get install -y -qq systemd systemd-sysv git curl ca-certificates sqlite3 procps >/dev/null\nCMD ["/sbin/init"]\n' "$1" \
  | docker build -q -t "$name" - >/dev/null
docker run -d --name "$name" --privileged --cgroupns=host -v /sys/fs/cgroup:/sys/fs/cgroup:rw --tmpfs /run --tmpfs /run/lock \
  -v "$PWD:/src:ro" "$name" >/dev/null
for _ in $(seq 30); do
  case "$(docker exec "$name" systemctl is-system-running 2>/dev/null || true)" in running | degraded) break ;; esac
  sleep 1
done
docker exec "$name" bash /src/tests/install/inside.sh
docker restart "$name" >/dev/null
sleep 10
docker exec "$name" bash -c 'systemctl is-active lanternkeep && curl -fsS http://127.0.0.1:5268/alive && echo " after a reboot"'
docker exec "$name" bash -c 'lanternkeep-uninstall --yes && test -s /var/lib/lanternkeep/app.db && test ! -e /opt/lanternkeep && echo "removed, data kept"'
