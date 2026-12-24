#!/usr/bin/env bash
# Get the newest version. The same as running the install command again.
exec "$(dirname "$(readlink -f "$0")")/../packaging/install.sh" --any-system "$@"
