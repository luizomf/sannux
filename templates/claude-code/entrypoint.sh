#!/usr/bin/env bash

set -e
set -Eou pipefail

export PATH="$HOME/.local/bin:$PATH"

# The image supplies claude; explicit home-installed overrides remain supported.
# Rebuilds do not replace a home copy, so say which binary runs (stderr only:
# one-shot callers parse stdout).
if [[ -x "$HOME/.local/bin/claude" ]]; then
    echo "sannux: running $HOME/.local/bin/claude, not the image's /usr/local/bin/claude;" \
        "remove it to use the rebuilt image." >&2
fi

exec claude "$@"
