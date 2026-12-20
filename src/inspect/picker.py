"""Interactive fuzzy picker for the read-only inspection CLI.

Why this exists: many `chk` commands resolve a fuzzy query to MANY candidate
rows (e.g. several members matching "warren"); the human needs to narrow and
choose exactly one. We prefer the `fzf` binary — it gives incremental fuzzy
search for free — but a tool that ONLY worked with fzf would hang or crash in
the two environments we actually care about:

  * a terminal without fzf installed -> fall back to a numbered stderr menu;
  * a pipe / non-tty (CI, `chk ... | cat`, scripts) -> there is no human to ask,
    so we must NOT block on stdin. We raise `PickerUnavailable` carrying the
    candidate lines so the caller can print them and exit non-zero instead.

Stdlib only (sys, shutil, subprocess); no third-party deps.
"""
from __future__ import annotations

import shutil
import subprocess
import sys


class PickerUnavailable(RuntimeError):
    """Raised when there is no way to interact (not a tty and no fzf).

    Carries the candidate display lines so the caller can print them and exit
    non-zero rather than hang waiting on a stdin that no human is attached to.
    """

    def __init__(self, candidates: list[str]):
        super().__init__("no interactive terminal available to pick from")
        self.candidates = candidates


def pick(items: list[tuple[str, object]], *, prompt: str = "select> ") -> object | None:
    """Choose one of `items`; return the chosen payload or None if cancelled.

    Each item is ``(display_line, payload)``. Short-circuits: empty -> None;
    exactly one item -> its payload with no prompting. Otherwise picks the best
    interaction available (fzf, else a numbered menu), or raises
    `PickerUnavailable` when there is no tty to drive either.
    """
    # Trivial cases never touch the terminal — safe even in pipes.
    if not items:
        return None
    if len(items) == 1:
        return items[0][1]

    # Need BOTH ends to be a tty: fzf draws to stdout and reads keys from stdin,
    # and the numbered fallback reads stdin. A half-redirected stream is not
    # interactive enough to safely prompt.
    interactive = sys.stdin.isatty() and sys.stdout.isatty()

    if shutil.which("fzf") and interactive:
        return _pick_fzf(items, prompt=prompt)
    if interactive:
        return _pick_numbered(items, prompt=prompt)

    # No human reachable: surface the candidates so the caller can print + exit.
    raise PickerUnavailable([display for display, _ in items])


def _pick_fzf(items: list[tuple[str, object]], *, prompt: str) -> object | None:
    """Delegate the narrowing to fzf, hiding a leading index column.

    We feed ``"<i>\\t<display>"`` lines so the selection is unambiguous even if
    two rows share a display string, and use ``--with-nth=2..`` so the user only
    ever sees the human-readable column. Esc / no-match -> non-zero exit -> None.
    """
    lines = "".join(f"{i}\t{display}\n" for i, (display, _) in enumerate(items))
    result = subprocess.run(
        [
            "fzf",
            "--prompt",
            prompt,
            "--delimiter=\t",
            "--with-nth=2..",
        ],
        input=lines,
        capture_output=True,
        text=True,
    )
    if result.returncode != 0:
        return None  # Esc / interrupt / no selection.
    selection = result.stdout.strip()
    if not selection:
        return None
    index_field = selection.split("\t", 1)[0]
    try:
        index = int(index_field)
    except ValueError:
        return None  # Garbled line — treat as a cancel rather than guess.
    if 0 <= index < len(items):
        return items[index][1]
    return None


def _pick_numbered(items: list[tuple[str, object]], *, prompt: str) -> object | None:
    """fzf-less fallback: a 1-based numbered menu printed to stderr.

    Menu and prompt go to stderr so the picker never pollutes stdout (which the
    inspection CLI reserves for machine-readable --json/--csv output).
    """
    for i, (display, _) in enumerate(items, start=1):
        print(f"  {i:>3}  {display}", file=sys.stderr)
    try:
        raw = input(prompt)
    except EOFError:
        return None  # Ctrl-D / closed stdin -> cancel cleanly.
    raw = raw.strip()
    if not raw:
        return None
    try:
        choice = int(raw)
    except ValueError:
        return None
    if 1 <= choice <= len(items):
        return items[choice - 1][1]
    return None
