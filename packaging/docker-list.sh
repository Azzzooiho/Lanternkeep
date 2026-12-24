#!/usr/bin/env bash
# Writes down how the Docker containers are, for the app to read. Runs as root through a systemd timer, because whoever
# can talk to Docker controls the machine. Takes no input, and writes names, states and counters only.
set -euo pipefail
umask 027
cd "${RUNTIME_DIRECTORY:?}"
command -v docker >/dev/null || { rm -f containers.json; exit 0; }
# When Docker doesn't answer, this stops here. The old list then gets too old, and the app says "unknown".
found="$(timeout 10 docker ps --all --quiet --no-trunc)"
ids=()
[ -z "$found" ] || mapfile -t ids <<< "$found"
{
  printf '{"at":%s,"containers":[' "$(date +%s)"
  if [ "${#ids[@]}" -gt 0 ]; then
    # A container that disappears in between is left out.
    timeout 15 docker inspect --type container --format \
      '{"name":{{json .Name}},"state":{{json .State.Status}},"health":{{if .State.Health}}{{json .State.Health.Status}}{{else}}""{{end}},"restarts":{{.RestartCount}},"exit":{{.State.ExitCode}}}' \
      "${ids[@]}" 2>/dev/null | paste -sd, - || true
  fi
  printf ']}\n'
} > .new
mv -f .new containers.json
