# agy

[Antigravity CLI (agy)](https://antigravity.google/product/antigravity-cli) running in a
Debian-slim Docker container.

This template is intentionally simple: configure one persistent workspace and
one persistent agent home, authenticate Antigravity once, then choose whether each
run is interactive, persistent one-shot, or ephemeral one-shot.

## Example Vídeo (PT-BR 🇧🇷)

Example using `codex-ollama` (in Brazilian Portuguese).

[![Agentes de IA Seguros no Docker](https://i3.ytimg.com/vi/wqe0VU5L5aU/maxresdefault.jpg)](https://youtu.be/wqe0VU5L5aU)

- [youtu.be/wqe0VU5L5aU](https://youtu.be/wqe0VU5L5aU)

## What this template gives you

- `Dockerfile`: Antigravity CLI plus common Linux development tools.
- `compose.yml`: mounts your project at `/workspace` and the agent home at
  `/home/agent`.
- `setup-host.sh`: creates the host folders, writes safe `.env` defaults, and
  prepares `${AGENT_HOME_PATH}/.gemini/antigravity-cli`.

The image installs Antigravity CLI into `/usr/local/bin` during the build using
the official https://antigravity.google/cli/install.sh installer with
`--dir /usr/local/bin`. The installer verifies the current release's SHA512
checksum. Fresh homes need no runtime download; a deliberate `~/.local/bin/agy`
installation can still override the image binary. The entrypoint warns on
stderr when it does, because rebuilds never replace that copy. The image binary
cannot self-update (`/usr/local/bin` is read-only for `agent`); a home copy
usually comes from older template versions that installed agy into the home on
first run. Remove it to go back to the image binary.

## Setup

Copy the environment file:

```bash
install -m 0600 .env.example .env
```

Ideally, edit these values so the workspace and agent home are explicit:

```env
WORKSPACE_PATH=/path/to/workspaces/my-project
AGENT_HOME_PATH=/path/to/agent-homes/agy
```

If `WORKSPACE_PATH` and `AGENT_HOME_PATH` stay empty, `setup-host.sh` uses this
fallback:

```txt
~/sannux-data/workspaces/agy
~/sannux-data/agent-homes/agy
```

Create the host folders and fill missing `.env` values:

```bash
./setup-host.sh
```

Start and test the TUI once:

```bash
docker compose run --rm agent
```

From the repo root, the same flow is:

```bash
just setup agy
just run agy
```

## Scenarios

### 1. Template

The template is the harness-specific environment: `agy` means Antigravity CLI
running with its own workspace and isolated agent home.

Other templates follow the same idea for other harnesses, such as Codex, Claude,
Hermes, Pi, or opencode.

### 2. Initial persistent config

`.env` plus `setup-host.sh` creates the first working agent home.

Authenticate Antigravity with one of these options:

- `GEMINI_API_KEY` in `.env`;
- Google OAuth in the Antigravity TUI;
- Vertex AI values such as `GOOGLE_API_KEY`, `GOOGLE_GENAI_USE_VERTEXAI=true`,
  and `GOOGLE_CLOUD_PROJECT`.

Antigravity stores CLI settings under
`/home/agent/.gemini/antigravity-cli/settings.json` and may use other files
under `/home/agent/.gemini/`. That can include OAuth credentials, settings,
trusted folders, the project registry, sessions, history, MCP OAuth tokens,
policies, extensions, skills, cache, and other runtime state. Treat it as
private.

### 3. Persistent TUI run

Use this for normal interactive work:

```bash
docker compose run --rm agent
```

From the repo root:

```bash
just run agy
```

This run stays active until you leave the TUI. It uses the persistent workspace
and persistent agent home from `.env`.

### 4. Persistent daemon run

This template does not provide an Antigravity daemon service.

Antigravity CLI is run as an interactive TUI or as a one-shot command. If a future
Antigravity CLI release adds a stable daemon/server mode, add it as an explicit
Compose profile service and document its ports, logs, and shutdown flow here.

### 5. One-shot run with persistent home

Use this when sharing the same agent home is acceptable:

```bash
docker compose run --rm agent -p "summarize the mounted project"
```

From the repo root:

```bash
just run agy -p "summarize the mounted project"
```

Antigravity CLI reports `-p` / `--print` as non-interactive headless mode.

Important: stdin is appended to the `-p` prompt. Use one prompt source for
normal automation. Combine stdin and `-p` only when you intentionally want both
pieces of text in the same request.

For example, this read-only prompt runs without a TTY:

```bash
docker compose run --rm -T agent \
  -p "Summarize the mounted project."
```

For write tasks, make the approval mode explicit. In non-interactive one-shot
runs, do not ask Antigravity to edit files without
`--dangerously-skip-permissions`; it can spend a long time trying the edit and
then report that it had no approval to continue.

```bash
docker compose run --rm -T agent \
  --dangerously-skip-permissions \
  -p "Create /workspace/iso_date.txt with the current date in ISO 8601 format."
```

And this intentionally sends extra context through stdin:

```bash
printf '%s\n' "You are running inside a Docker container." | \
  docker compose run --rm -T agent \
    --dangerously-skip-permissions \
    -p "Report the OS and create /workspace/iso_date.txt with the current date."
```

This is simple, but the run can read and write the full persistent
`AGENT_HOME_PATH`: auth, settings, trusted folders, sessions, cache, logs,
history, MCP config, policies, extensions, skills, and runtime state.

Use `-p` / `--print` for read-only one-shot checks:

```bash
docker compose run --rm -T agent \
  -p "summarize the mounted project"
```

Use `--dangerously-skip-permissions` only for runs where you accept automatic
edits and shell commands inside the mounted workspace.

### 6. One-shot run with ephemeral home

Use this when you want a fresh `/home/agent` for one command.

With an API key in `.env`, an empty temporary home is enough:

```bash
template_dir=/path/to/sannux/templates/agy
tmp_workspace=/path/to/tmp/workspace-1
tmp_home="$(mktemp -d)"
trap 'rm -rf "$tmp_home"' EXIT

mkdir -p "$tmp_workspace"

docker compose --project-directory "$template_dir" run \
  -v "$tmp_workspace:/workspace" \
  -v "$tmp_home:/home/agent" \
  --rm -T agent \
  --dangerously-skip-permissions \
  -p "Create /workspace/test.txt with the current date in ISO 8601 format."
```

If you rely on OAuth login, MCP servers, extensions, skills, or other Antigravity
state from the persistent home, copy only the state you accept exposing to the
run:

```bash
persistent_home=/path/to/agent-homes/agy
test -d "$persistent_home/.gemini/antigravity-cli"
cp -R "$persistent_home/.gemini" "$tmp_home/.gemini"
```

Short warning: Docker `-v` can create missing host folders. Create and inspect
the folders yourself when the path matters.

Another warning: `.gemini` may contain real auth, trusted folders, MCP OAuth
tokens, settings, project registry, history, policies, extensions, skills,
cache, or other private state. Copy it only into runs where you accept exposing
that state.

## Preview ports

The regular `agent` service does not publish fixed host ports by default. If
Antigravity starts an app inside a run, publish only the port you need on that
command:

```bash
docker compose run --rm -p 127.0.0.1:3001:3000 agent
```

That maps host port `3001` to container port `3000` for that one session. Make
the app inside the container listen on `0.0.0.0`. On a VPS, expose
`0.0.0.0:HOST_PORT:CONTAINER_PORT` only when you really want public access.

## What's inside

- Debian trixie-slim base pinned by digest.
- Current Node.js LTS for project workflows.
- Current Antigravity CLI installed at image build by the official installer.
- Python 3 + pip + venv, so the agent can spin up Python tasks.
- `build-essential` for projects with native deps.
- CLI helpers: `git`, `rg`, `fd`, `jq`, `fzf`, `bat`, `tree`, `less`, `tmux`.
- Non-root user `agent`, UID/GID matched to your host via build args.

## What not to mount

Do not casually mount:

- your real home directory;
- SSH keys;
- cloud credentials;
- package manager tokens;
- global Git or GitHub config;
- the Docker socket.

Mount the project folder Antigravity should edit, and mount only the Antigravity data you
are willing to expose to that run.

## Customize

Edit `Dockerfile` and `compose.yml` directly. Add tools you reach for, flip on
stricter security flags (`read_only: true`, `cap_drop: [ALL]`, custom
`seccomp`), or swap the base image. After changing `Dockerfile`, run:

```bash
docker compose build --no-cache --pull
```

## Tool updates

Only the Debian base is pinned. Tools follow upstream stable/latest channels;
Node.js follows current LTS and npm follows latest.
Use `just rebuild agy` at the repo root or
`docker compose build --no-cache --pull` in this folder. Ordinary cached builds
may reuse older tools. Upstream-owned locks and compatibility bounds stay intact.
Floating tools favor freshness, not reproducibility: upstream changes or outages
can break builds or compatibility. Do not restore pins without explicit owner
approval. Rebuilds do not restart containers or refresh mounted extensions or
home-installed binaries that shadow the image's PATH.
