#!/usr/bin/env bash
# Say what is wrong with a project's status page: sudo lanternkeep-test-contract http://127.0.0.1:8090
# Also reads a file:  sudo lanternkeep-test-contract - < reply.json      With a token: add --ask-token
set -euo pipefail
. "$(dirname "$(readlink -f "$0")")/common.sh"
need_root
[ $# -gt 0 ] || stop "which address? For example: sudo $APP-test-contract http://127.0.0.1:8090"
as_app test-contract "$@"
