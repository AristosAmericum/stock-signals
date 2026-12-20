#!/usr/bin/env bash
# Install project git hooks. Run once after cloning.
set -euo pipefail

REPO_ROOT="$(git rev-parse --show-toplevel)"
HOOKS_SRC="$REPO_ROOT/scripts/hooks"
HOOKS_DEST="$REPO_ROOT/.git/hooks"

install_hook() {
    local name="$1"
    cp "$HOOKS_SRC/$name" "$HOOKS_DEST/$name"
    chmod +x "$HOOKS_DEST/$name"
    echo "Installed: .git/hooks/$name"
}

install_hook pre-push

echo "Done. Git hooks installed."
