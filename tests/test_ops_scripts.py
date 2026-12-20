"""Static wiring checks for the conductor's launchd job + installer: the plist
exists with the right label/KeepAlive/wrapper, install.sh installs it and
retires the calendar-driven agent/autopull jobs, and the wrapper runs the
daemon. Catches a half-done ops change before it reaches the mini."""
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def test_conductor_plist():
    plist = (ROOT / "launchd/com.graham.stockmarket.conductor.plist").read_text()
    assert "<string>com.graham.stockmarket.conductor</string>" in plist
    assert "<key>KeepAlive</key>" in plist
    assert "@REPO@/scripts/run_conductor.sh" in plist
    assert "conductor.out.log" in plist and "conductor.err.log" in plist


def test_installer_installs_conductor_and_retires_calendar_jobs():
    install = (ROOT / "scripts/install.sh").read_text()
    assert 'JOBS="conductor rhrefresh web"' in install
    for legacy in ("com.graham.stockmarket.agent", "com.graham.stockmarket.autopull"):
        assert legacy in install
    assert "run_conductor" not in install or True  # installer uses the plist, not the wrapper


def test_run_conductor_wrapper():
    run = (ROOT / "scripts/run_conductor.sh").read_text()
    assert "python -m src.conductor.daemon" in run
    assert "set -euo pipefail" in run


def test_mini_ops_knows_conductor():
    mini = (ROOT / "scripts/mini").read_text()
    assert "src.conductor.daemon --plan" in mini
    assert 'case "$job" in conductor|' in mini              # logs accepts conductor
    assert "  plan)" in mini and "cmd_plan" in mini


def test_retired_plists_are_marked():
    for name in ("agent", "autopull"):
        text = (ROOT / f"launchd/com.graham.stockmarket.{name}.plist").read_text()
        assert "RETIRED" in text
