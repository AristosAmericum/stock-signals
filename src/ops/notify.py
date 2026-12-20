"""Operator notifications for unattended runs.

Two channels, both optional and configured purely by env vars (in
~/.config/stockmarket/env on the mini) so the module is a silent no-op in dev
and in tests:

  alert(subject, body)   — actionable failures a human must act on (dead RH
                           refresh token, guardrail trips). Sends an ntfy.sh
                           push when NTFY_TOPIC is set, plus a best-effort
                           macOS notification in GUI sessions. Always logs.
  ping(job, suffix)      — healthchecks.io dead-man pings around scheduled
                           jobs when HEALTHCHECKS_URL_<JOB> is set. Suffix ""
                           = success, "/start" = started, "/fail" = failed.
                           A job that never pings at all trips the check's
                           missed-schedule alarm — the failure launchd hides.

Delivery is best-effort: a notification failure must never break the job it
reports on, so every network/OS call is swallowed (logged at debug).
"""
from __future__ import annotations

import logging
import os
import subprocess

import httpx

log = logging.getLogger("agent.notify")

_TIMEOUT = 10.0


def alert(subject: str, body: str = "") -> None:
    log.error("ALERT: %s%s", subject, f" — {body}" if body else "")
    topic = os.environ.get("NTFY_TOPIC", "").strip()
    if topic:
        try:
            httpx.post(f"https://ntfy.sh/{topic}",
                       content=(body or subject).encode(),
                       headers={"Title": subject, "Priority": "high",
                                "Tags": "warning,chart_with_downwards_trend"},
                       timeout=_TIMEOUT)
        except Exception as e:
            log.debug("ntfy alert failed: %s", e)
    # Best-effort local banner when a GUI session exists (mini auto-login).
    try:
        subprocess.run(
            ["osascript", "-e",
             'display notification "{}" with title "{}"'.format(
                 (body or subject).replace('"', "'")[:200],
                 subject.replace('"', "'")[:80])],
            capture_output=True, timeout=5)
    except Exception:
        pass


def ping(job: str, suffix: str = "") -> None:
    """healthchecks.io ping for `job` (env HEALTHCHECKS_URL_<JOB>, uppercased)."""
    url = os.environ.get(f"HEALTHCHECKS_URL_{job.upper()}", "").strip()
    if not url:
        return
    try:
        httpx.get(url.rstrip("/") + suffix, timeout=_TIMEOUT)
    except Exception as e:
        log.debug("healthchecks ping %s%s failed: %s", job, suffix, e)
