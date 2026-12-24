#!/usr/bin/env bash
# Choose a new password if you forgot yours. Signs every device out.
set -euo pipefail
. "$(dirname "$(readlink -f "$0")")/common.sh"
need_root
as_app set-password
