#!/usr/bin/env bash
# Wrapper for the scheduled Robinhood token keep-alive (launchd). Refreshes the
# cached OAuth tokens when less than the margin remains, so the rotating
# refresh-token chain never lapses. Pings healthchecks (if configured) so a
# silently-dead schedule is noticed.
set -euo pipefail
cd "$(dirname "$0")/.."

margin="${RH_REFRESH_MARGIN_S:-129600}"   # 36h

.venv/bin/python - "$margin" <<'PY'
import sys
from src.ops.notify import ping

margin = int(sys.argv[1])
ping("rhrefresh", "/start")
try:
    from src.execution.rh_token import main
    rc = main(["--margin", str(margin)])
except SystemExit as e:  # argparse
    rc = int(e.code or 0)
ping("rhrefresh", "" if rc == 0 else "/fail")
sys.exit(rc)
PY
