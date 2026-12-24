#!/usr/bin/env bash
# For scripts and scheduled jobs: tell Lanternkeep how it went. Put your own work in work().
# Usage: LANTERNKEEP_LINK="http://...:5268/push/..." ./report.sh
# Keep the link out of your script and your repository: whoever has it can report for you.
set -uo pipefail

work() {
  tar -czf /tmp/example-backup.tar.gz -C /etc hostname    # your own work goes here
}

started=$(date +%s)
if work; then status=ok summary="Finished without problems"; else status=down summary="The last run failed"; fi

# The simplest report is only the link: curl -fsS -m 10 --retry 3 -X POST "$LANTERNKEEP_LINK?status=$status"
# This one also shows a sentence and a number.
curl -fsS -m 10 --retry 3 -X POST -H 'Content-Type: application/json' --data-binary @- "${LANTERNKEEP_LINK:?Set LANTERNKEEP_LINK to the private link first}" <<JSON
{
  "contract": 1, "id": "my-job", "name": "My job", "status": "$status", "summary": "$summary",
  "generated_at": "$(date -u +%Y-%m-%dT%H:%M:%SZ)",
  "metrics": [{ "id": "took", "label": "Duration", "value": $(($(date +%s) - started)), "unit": "seconds" }]
}
JSON
[ "$status" = ok ]
