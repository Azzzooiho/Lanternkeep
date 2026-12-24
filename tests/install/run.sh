#!/usr/bin/env bash
# Installs, updates, breaks, restores and removes the app on a clean system with systemd.
# Usage: tests/install/run.sh IMAGE RELEASES, with an image such as debian:13 and the folder made by build.sh.
# Needs Docker and the internet. BASE names a ready image with systemd, to skip making one.
set -euo pipefail
cd "$(dirname "$0")/../.."
releases="$(cd "$2" && pwd)" name="app-install-test-${1//[^a-z0-9]/-}"
trap '[ -n "${KEEP:-}" ] || docker rm -f "$name" >/dev/null 2>&1 || true' EXIT
if [ -z "${BASE:-}" ]; then
  BASE="$name"
  # Only what the test itself needs. The installer has to bring the rest.
  printf 'FROM %s\nRUN apt-get update -qq && apt-get install -y -qq systemd systemd-sysv curl ca-certificates iproute2 procps python3 >/dev/null\nCMD ["/sbin/init"]\n' "$1" \
    | docker build -q -t "$BASE" - >/dev/null
fi
# shellcheck disable=SC2086
docker run -d --name "$name" --privileged --cgroupns=host -v /sys/fs/cgroup:/sys/fs/cgroup:rw --tmpfs /run --tmpfs /run/lock \
  ${DOCKER_OPTIONS:-} -v "$PWD/tests/install:/test:ro" -v "$releases:/releases:ro" "$BASE" >/dev/null
inside() { docker exec -e OPTIONS="${OPTIONS:-}" "$name" bash /test/inside.sh "$@"; }
booted() {
  for _ in $(seq 40); do
    case "$(docker exec "$name" systemctl is-system-running 2>/dev/null || true)" in running | degraded) return 0 ;; esac
    sleep 1
  done
}
booted
inside install
inside update
inside refuse
inside cut_off
docker kill "$name" >/dev/null && docker start "$name" >/dev/null # the power goes out
booted
inside after_power_cut
inside restore
inside remove
echo "Everything passed on $1."
