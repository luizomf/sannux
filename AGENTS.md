# sannux

> **Public repository.** Code, commits, issues and PRs here are public: keep
> secrets, credentials, private IPs or paths, and personal context out of them.

`sannux` (Sandbox Linux) holds Docker templates that run AI coding agents in
isolated containers. People copy one template, often to a VPS, fill in the
required variables and run an agent with approvals bypassed, so the defaults
must be safe for someone who barely reads the docs. Keep Dockerfiles, Compose
files and shell scripts plain enough to audit by reading.

## Layout

- `templates/<template>/`: one self-contained template (Dockerfile,
  `compose.yml`, `.env.example`, `setup-host.sh`, entrypoint, `README.md` and
  `README-PT-BR.md`). Each works with plain `docker compose` once copied out of
  the repo; the root `justfile` is convenience only.
- `docs/template-contract.md`: the contract every template follows (concepts,
  mounts, run modes, tool update policy). Read it before changing a template.
- `scripts/`: `check-doc-contract.py` and its regression tests,
  `check-image-access` for built images, `bump-pins` for the pinned images.

## Checking a change

- `just check` runs offline in seconds: the contract checker plus its tests.
  Run it after any change to templates, scripts, the `justfile` or the
  contract. Each error names the file and what to fix.
- `just config <template>` renders a template's Compose config.
- After an image change, build a candidate tag first:
  `docker build --pull --no-cache -t sannux/<template>:candidate templates/<template>`
  (add the `USER_UID`/`USER_GID` build args your `.env` uses), then
  `scripts/check-image-access sannux/<template>:candidate` (starts it as the
  non-root user, no network, empty home; for Hermes it also runs a real command
  and opens the dashboard). `just rebuild <template>` overwrites
  `sannux/<template>:latest`, which scheduled runs may be using, so run it only
  once the candidate passes.

## Host paths fail fast

Templates take `WORKSPACE_PATH` and `AGENT_HOME_PATH` from `.env`: blank in
`.env.example`, never defaulting to folders inside this checkout, and mounted
with `bind.create_host_path: false`. A missing path must stop the run; otherwise
Docker creates an empty folder and agent credentials can end up in a repo-local
home. `just` recipes check the paths before running Compose.

## Tool update policy

Only base images are pinned, by digest: Debian, and Hermes' official image for
`hermes` (#52), plus Pi's uv image (#50, see below). Installed tools follow upstream stable/latest channels (Node: current
LTS) and resolve again on `just rebuild` (`--no-cache --pull`); every
Dockerfile runs
`apt-get upgrade` so rebuilds pick up Debian security fixes. This trades
reproducibility for fresh tools and is the owner's decision (#29): adding a
tool version, major, tag, commit or digest pin needs owner approval, even to
work around a compatibility regression. Report the breakage in an issue
instead. Upstream-owned locks are not sannux pins; keep consuming them as they
are.

Builds apply a 7-day release cooldown (#50): every Dockerfile sets
`ARG NPM_CONFIG_MIN_RELEASE_AGE=7` after `FROM`, before any npm install, so
`@latest` resolves to the newest release at least 7 days old. It is build time
only (ARG, not ENV), and a release younger than that pinned explicitly fails
with `ETARGET`. An image can't take a cooldown, so Hermes' base and Pi's
`COPY --from` uv are pinned by tag and index digest to a release at least 7 days
old. `just bump` (`scripts/bump-pins`) moves both to the newest such release and
says when they are already there (`just bump pi` moves one). It refuses a new
digest for the same tag; find out why before moving that pin by hand. After a
bump, build and check a candidate, then open a PR. No template resolves Python
packages at build, so none sets `UV_EXCLUDE_NEWER`.

## Container security

The agent runs with approvals bypassed, so everything mounted into the
container is within its reach.

- Mount only the workspace and the agent home (codex-ollama adds its model
  catalog, read-only). Host home directories, SSH keys, cloud credentials,
  package manager tokens and global Git/GitHub config stay out of agent
  containers.
- Keep agent workspaces and persisted homes outside the sannux checkout.
- A template that needs a credential gets only that one, and its README states
  the blast radius.
- Agents run as non-root. Copy build-context files with `COPY --chmod`: a
  checkout made with umask 077 once shipped an entrypoint the agent user could
  not run (#42).
- The image is the update channel: self-updaters stay off and entrypoints warn
  when a `~/.local/bin` binary shadows the image's (#44).
- Published ports and SSH bind to `127.0.0.1` by default.
- `.env.example` holds only fake values; real `.env` files, tokens, agent homes
  and logs are never committed.

`just check` enforces: the two host-path mounts and their guards; Compose ports
on `${<NAME>_BIND_ADDRESS:-127.0.0.1}` with a matching loopback line in
`.env.example`; no other mounts or short-syntax volumes in `compose.yml`, and no
`privileged`, added capabilities, devices, `security_opt`, host namespaces,
Docker socket, `secrets`/`configs` or `include`/`extends`; executable
`setup-host.sh` scripts that call `reject_unsafe_path`; `COPY --chmod`; the
self-update guards; the pin policy; a blank Hermes dashboard password; the npm release cooldown; and identical `browser-fetch.mjs` copies
(each template is its own build context, so a shared helper is copied, #18).
Each check has a test that feeds it a
broken copy of the repo, so keep one per check.

## Docs and delivery

User-facing changes update the English and PT-BR READMEs together, root and
template. Deliver through a branch, conventional commits
(`type(scope): summary`), a PR, and a squash merge once `just check` passes;
merge your own verified PRs and delete the branch. Doc fixes and other changes
follow the same path without waiting for anyone; only new tool pins need the
owner.
