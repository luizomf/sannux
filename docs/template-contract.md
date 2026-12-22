# Sannux Template Contract

This document is the canonical contract for sannux templates. It exists so a
new human or agent can compare a template against an explicit standard instead
of guessing from one example.

The contract checks structure and intent. It must not validate user-specific
values such as model names, endpoints, workspace paths, or local folder names.

## Core Concepts

- **Template**: a reusable environment definition under
  `templates/<template>/`. It defines how to run: Dockerfile, Compose service,
  tools, entrypoint, mounts, and resource limits.
- **Initial persistent config**: the first working agent home for a template. It
  usually comes from `.env` plus a setup script.
- **Run**: one concrete execution of a template with a workspace, an agent home,
  a command, logs, and an exit status.
- **Agent home**: the host directory mounted at `/home/agent` for a run. It
  stores runtime state such as auth, config, sessions, logs, cache, memory, and
  local history.
- **Persistent agent**: an agent identity that reuses the same agent home across
  runs.
- **Ephemeral run**: a run with a temporary agent home based on the template
  config. The caller may keep or delete that host folder after the command
  finishes.
- **Daemon service**: a long-lived Compose service with `up`, `logs`, `stop`,
  stable ports, and persistent state.

Use **Compose profile** when referring to Docker Compose `profiles:` so it does
not sound like a CLI config.

## Template Contract

Every template directory should remain self-contained enough to copy out of the
repo and run with plain Docker Compose.

Templates must keep these defaults unless the exception is documented:

- Use explicit `WORKSPACE_PATH` and `AGENT_HOME_PATH` values, or document a
  setup-script fallback that writes safe default paths outside the repo.
- Mount `WORKSPACE_PATH` at `/workspace`.
- Mount `AGENT_HOME_PATH` at `/home/agent`.
- Use `bind.create_host_path: false` for required host bind mounts declared in
  Compose.
- Publish ports only as `${<NAME>_BIND_ADDRESS:-127.0.0.1}:...`, with
  `<NAME>_BIND_ADDRESS=127.0.0.1` in `.env.example`.
- Mount nothing else from the host, except a read-only template file such as
  codex-ollama's model catalog. No `privileged`, added capabilities, devices,
  host namespaces or Docker socket.
- Ship an executable `setup-host.sh` that rejects unsafe host paths (the real
  home, `/`, the template or repo checkout) through `reject_unsafe_path`.
- Keep `.env.example` safe: no secrets, no real credentials, and no
  user-specific host paths.
- Keep template docs in sync with root docs when user-facing behavior changes.

## Tool Update Policy

Only base images are pinned: Debian, and Hermes' official image for `hermes`,
whose installer no longer works for a non-root user (#52). Pi's uv image is
pinned too (below).
Repository-controlled installed tools follow upstream stable/latest
distribution channels; Node.js follows current LTS, not a numeric major. This
includes npm and Codex. New tool version, major, tag, commit or digest pins
require explicit owner approval, including proposed workarounds for
compatibility regressions.

Builds apply a 7-day release cooldown (#50), so a hijacked release published
just before a rebuild is usually caught and pulled before it lands in the
image. Each Dockerfile sets
`ARG NPM_CONFIG_MIN_RELEASE_AGE=7` after `FROM` and before any npm install:
npm then resolves `@latest` and ranges to the newest version at least 7 days
old, and an explicit pin younger than that fails with `ETARGET`. Locked
installs (`npm ci`) keep their locked versions. It is an ARG, not an ENV, so it
covers the build only; `--build-arg NPM_CONFIG_MIN_RELEASE_AGE=0` lifts it for
an urgent fix. An image can't apply a cooldown, so Hermes' base and
Pi's uv (`COPY --from`) are pinned by tag and multi-arch index digest to a
release at least 7 days old. `just bump` (`scripts/bump-pins`) moves both under
the same rule: a pin nobody moves misses security fixes. It refuses a tag whose
digest changed, which is how a taken-over registry account would look.
Vendor installers (NodeSource, Claude Code, Antigravity) and Debian packages are
outside the cooldown, and so would be a new pnpm, pip or pipx install: give it
its own cooldown.
`just check` requires the ARG as the first instruction after the single `FROM`,
rejects any other setting of it (Dockerfile, Compose build args, `justfile`),
and allows no `COPY --from` other than Pi's pinned uv.

`just rebuild <template>` uses `docker compose build --no-cache --pull`:
installers resolve current releases again and external image stages refresh.
Normal cached builds may reuse older tools. Rebuilds do not restart containers
or update mounted extension snapshots, application state or home-installed
binaries that override the image's PATH.
Because the image is the update channel, turn off a CLI's in-container
self-updater when it would write into the mounted home (Claude Code:
`ENV DISABLE_AUTOUPDATER=1`). Entrypoints that put `~/.local/bin` first on PATH
warn on stderr when a home binary shadows the image's.

Resolve a release once before fetching its artifact and matching upstream
checksum; fail on missing assets or checksum mismatch. Keep image-installed
executables usable by non-root users independently of the mounted home.
Copy build-context files with an explicit `COPY --chmod=...`: plain `COPY`
keeps the checkout's modes, and a restrictive umask then ships files the
non-root user cannot read or run. Check built images with
`scripts/check-image-access <image>`. A CLI whose `--version` passes on a broken
install needs a real command there too, as Hermes has.
Use simple official installers rather than a custom update framework.

Inspect real CLI/API/schema and engine dependencies before changing selectors.
Keep meaningful capability tests instead of asserting a historical version.
Upstream-owned dependency locks, engine bounds, release-aging rules and managed
runtimes (such as the Python and Node inside Hermes' image) are not sannux tool
pins: consume them as upstream ships them. Protocol/schema
versions, Dockerfile syntax, model examples and UID/port values are not tool pins.
Debian packages track the repositories of the pinned Debian distribution, not
necessarily each project's newest release. Each Dockerfile runs
`apt-get upgrade -y` right after `apt-get update`, so a rebuild also carries
Debian's security fixes for packages inherited from the pinned base.

Floating tools favor fresh rebuilds over reproducibility: upstream changes or
outages can break a build or compatibility. Report concrete failures; do not
silently restore pins or weaken security/compatibility checks. See
[tool-update-compatibility.md](tool-update-compatibility.md) for the initial audit.

## Config Contract

The initial persistent config is allowed to contain CLI config and auth state for
the normal TUI run.

For one-shot ephemeral runs, mount only the files you accept exposing to that
run. For example, mounting `.codex` reuses the tested Codex config, but may also
expose API keys, auth state, memory, or other Codex data.

## Run Modes

Template docs must state which of these modes they support:

- **Persistent TUI run**: an interactive run that uses the `.env`
  `AGENT_HOME_PATH`.
- **One-shot persistent run**: a non-interactive command that uses the same
  persistent agent home. Template docs should warn when this is not the safest
  default for unattended YOLO-style automation.
- **One-shot ephemeral run**: a non-interactive command that creates a temporary
  agent home from template config and deletes it after the run.
- **Daemon service**: a long-lived Compose service, or an explicit statement
  that the template does not provide one.

Examples may use `docker compose run -v ...` for command-scoped mounts, but they
must preflight host paths first. The short `-v host:container` syntax bypasses
the `create_host_path: false` guard and Docker may create a missing host path.

## Exceptions

If a template does not fit this contract, stop and choose one path before
editing:

- Make a new template.
- Document a narrow exception in that template README.
- Update this global contract.

Do not silently drift a template away from the contract.

## Validation

Run this before finishing template or documentation changes:

```sh
just check
```

The check is offline and structural. It guards the rules above that past
incidents or the tool update policy rely on: host path bind guards and blank
`.env.example` paths, loopback ports in Compose and `.env.example`, no other
mounts and no `privileged`, capabilities, devices, host namespaces, Docker
socket, secrets, configs or included files in `compose.yml`, `setup-host.sh`
path guards and executable bit, explicit `COPY --chmod`, self-update and
shadow-binary guards, a blank Hermes dashboard password, the tool update policy,
the npm release cooldown, and identical copies of
`browser-fetch.mjs` in every template that ships it. Each guard has a regression
test in `scripts/test-doc-contract.py` that feeds it a broken copy. It does not
check prose or user-specific values such as real paths, selected model names,
provider URLs, or local folder names.
