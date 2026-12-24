#!/usr/bin/env bash
# Show the one-time code for creating the first account.
set -euo pipefail
. "$(dirname "$(readlink -f "$0")")/common.sh"
need_root
CODE="$(as_app setup-code)"
if [ -n "$CODE" ]; then say "$CODE"; else say "There is already an account, so no setup code is needed. Forgot your password? Type: sudo $APP-set-password"; fi
