# syntax=docker/dockerfile:1
#
# templates/hermes — Hermes Agent (NousResearch) in a non-root sandbox.
#
# Why upstream's official image instead of our own Debian base (#52):
#   Hermes' installer now downloads its own Python, Node and Chromium into the
#   installing user's home, which a non-root agent user cannot use from a shared
#   image. The official image (Debian 13, amd64 and arm64) already has all of it
#   under /opt/hermes, root-owned and readable by everyone.
#
# Why it is pinned by tag and digest:
#   An image has no release cooldown, so the pin names a release at least 7 days
#   old. A pin that nobody moves goes stale: `scripts/bump-pins` (or `just bump`)
#   in the sannux repo moves this line to the newest release that old.
#
# Why a non-root user with build-arg UID/GID:
#   Files written to bind-mounted volumes inherit the in-container user's
#   UID. Aligning it to the host user keeps those files editable without
#   sudo. On macOS this is largely cosmetic (Docker Desktop translates),
#   on Linux it matters. Upstream's image starts as root and drops to its own
#   user; this one never runs as root.

FROM nousresearch/hermes-agent:v1.0.4@sha256:d4d5a7ccb8970eb225a094b96e310c3ab72f7ce271d79e9c54e91b5e7bf2bd7b

# Release cooldown: npm installs resolve only versions published at least 7
# days ago, so a hijacked release is usually pulled before a rebuild picks it
# up. Nothing below uses npm yet; this covers the CLIs you add. Build time only
# (ARG, not ENV): the agent's own npm runs are unchanged. An explicit pin
# younger than 7 days fails with ETARGET. `--build-arg NPM_CONFIG_MIN_RELEASE_AGE=0` lifts it.
ARG NPM_CONFIG_MIN_RELEASE_AGE=7

ENV DEBIAN_FRONTEND=noninteractive \
    LANG=C.UTF-8 \
    LC_ALL=C.UTF-8

# Upgrade inherited base packages too: each rebuild carries Debian's security
# fixes within the pinned distribution, not only the packages named below.
# Python, Node, npm, ripgrep, ffmpeg and Chromium come from the Hermes image.
RUN apt-get update \
    && apt-get upgrade -y --no-install-recommends \
    && apt-get install -y --no-install-recommends \
        ca-certificates curl wget gnupg tmux \
        build-essential git git-lfs openssh-client \
        fd-find jq fzf bat tree less tar gzip \
        inetutils-traceroute iputils-ping iproute2 \
        zip unzip xz-utils zstd file lsof make psmisc \
        python3 python3-pip python3-dev python3-venv pipx \
        pkg-config cmake ninja-build \
        procps vim nano gh imagemagick pandoc \
        fontconfig fonts-dejavu-core fonts-noto-color-emoji \
        bubblewrap rsync socat bc \
    && ln -sf "$(which fdfind)" /usr/local/bin/fd \
    && ln -sf "$(which batcat)" /usr/local/bin/bat \
    && ln -s "$(cat /etc/hermes/chromium-executable-path)" /usr/local/bin/chromium \
    && git lfs install --system \
    && rm -rf /var/lib/apt/lists/*

# Optional local extension point:
# Add delegate CLIs that Hermes should call from inside the container here
# (Codex, Claude Code, Gemini, Pi, opencode, or private tools). Keep installs
# in the image, follow upstream stable/latest channels, and verify each CLI with a
# `--version` or smoke-test command during the build instead of relying on
# interactive runtime installs. The Hermes image keeps npm's global folder off
# PATH, so npm CLIs need `npm install --global --prefix /usr/local <package>`.

# Non-root user. UID/GID come as build args and default to 1000:1000. Some
# host GIDs, such as macOS `20`, already exist in Debian, so reuse existing
# groups instead of failing the build.
ARG USER_UID=1000
ARG USER_GID=1000
RUN set -eux; \
    if getent group "${USER_GID}" >/dev/null; then \
        AGENT_GROUP="$(getent group "${USER_GID}" | cut -d: -f1)"; \
    else \
        groupadd --gid "${USER_GID}" agent; \
        AGENT_GROUP=agent; \
    fi; \
    useradd --uid "${USER_UID}" --gid "${AGENT_GROUP}" \
        --create-home --shell /bin/bash agent

# HERMES_HOME (auth, config, sessions, logs) goes into the agent's home, so it
# lands inside the AGENT_HOME_PATH bind mount. Upstream's /opt/data stays unused.
# HERMES_WRITE_SAFE_ROOT is upstream's "write only under /opt/data" rule, which
# would stop Hermes' file tools from editing /workspace; the container is the
# boundary here, so it is empty.
ENV HERMES_HOME=/home/agent/.hermes \
    HERMES_WRITE_SAFE_ROOT= \
    XDG_RUNTIME_DIR=/tmp

COPY --chmod=0755 entrypoint.sh /entrypoint.sh

USER agent
WORKDIR /workspace

# Image entrypoint. With ENTRYPOINT (instead of CMD), any args passed to
# `docker compose run --rm agent <args>` go straight to `hermes`. So:
#   docker compose run --rm agent             -> hermes
#   docker compose run --rm agent --version   -> hermes --version
#   docker compose run --rm agent setup       -> hermes setup (first-run wizard)
# For an interactive shell, override the entrypoint:
#   docker compose run --rm --entrypoint bash agent
ENTRYPOINT ["/entrypoint.sh"]
