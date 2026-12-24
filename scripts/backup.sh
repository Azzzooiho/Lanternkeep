#!/usr/bin/env bash
# Save everything in one file: database, project files and project tokens. Safe while the app is running.
set -euo pipefail
. "$(dirname "$(readlink -f "$0")")/common.sh"
need_root
say "Backup saved: $(as_app backup)"
say "It can contain private links and tokens, so keep copies somewhere safe."
