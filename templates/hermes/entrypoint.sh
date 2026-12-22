#!/usr/bin/env bash
# What Hermes' own image does at boot and `hermes` alone does not, run here as
# the agent user. The state in ~/.hermes outlives the image, so after a rebuild
# with a newer Hermes it still holds the old config schema, on-demand Python
# dependencies and bundled skills. With nothing to update this takes about a
# second; renewing dependencies can take a minute or two. Messages go to stderr: one-shot callers parse stdout. A failed step
# warns and Hermes still starts, as in upstream's image.
set -euo pipefail

hermes_dir=/opt/hermes
python="${hermes_dir}/.venv/bin/python"

"${python}" "${hermes_dir}/scripts/docker_config_migrate.py" >&2 \
    || echo "sannux: Hermes config migration failed; continuing" >&2
# Each dependency set is a whole environment (over 600 MB), so the ones no longer
# selected go too: only after a day, and never one a running container still uses.
"${python}" -c '
import sys
from pathlib import Path
from hermes_cli.runtime_state import collect_generations
from pm.recovery import refresh_dependencies
root = Path(sys.argv[1])
refresh_dependencies(root)
collect_generations(root)
' "${hermes_dir}" >&2 \
    || echo "sannux: Hermes dependency refresh failed; continuing" >&2
"${python}" "${hermes_dir}/tools/skills_sync.py" >/dev/null \
    || echo "sannux: Hermes skills sync failed; continuing" >&2

exec hermes "$@"
