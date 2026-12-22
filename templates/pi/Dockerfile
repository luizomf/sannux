# syntax=docker/dockerfile:1
#
# templates/pi — Pi Coding Agent in a Debian-slim sandbox.
#
# Why debian:trixie-slim pinned by digest:
#   glibc compatibility for every prebuilt binary the agent might pull in
#   (Node native addons, Python wheels, Bun, Rust binaries). Alpine + musl
#   would be smaller but breaks too many native deps for an "it just works"
#   template.
#
# Why a non-root user with build-arg UID/GID:
#   Files written to bind-mounted volumes inherit the in-container user's
#   UID. Aligning it to the host user keeps those files editable without
#   sudo. On macOS this is largely cosmetic (Docker Desktop translates),
#   on Linux it matters.

FROM debian:trixie-slim@sha256:62bd423aeee912639ca8ee681c2b762cb3e25137e0a92b20be455898a9f034ad

# Release cooldown: npm installs resolve only versions published at least 7
# days ago, so a hijacked release is usually pulled before a rebuild picks it
# up. Build time only (ARG, not ENV): the agent's own npm runs are unchanged.
# Locked installs keep their versions; an explicit pin younger than 7 days
# fails with ETARGET. `--build-arg NPM_CONFIG_MIN_RELEASE_AGE=0` lifts it.
ARG NPM_CONFIG_MIN_RELEASE_AGE=7

ENV DEBIAN_FRONTEND=noninteractive \
    LANG=C.UTF-8 \
    LC_ALL=C.UTF-8 \
    PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1

# fonts-urw-base35 backs ImageMagick's default font (Helvetica), so text
# rendering such as `magick montage -label` works without `-font`.
# Upgrade inherited base packages too: each rebuild carries Debian's security
# fixes within the pinned distribution, not only the packages named below.
RUN apt-get update \
    && apt-get upgrade -y --no-install-recommends \
    && apt-get install -y --no-install-recommends \
        ca-certificates curl wget gnupg tmux gnupg \
        build-essential git git-lfs openssh-client \
        ripgrep fd-find jq fzf bat tree less tar gzip \
        inetutils-traceroute inetutils-ping iproute2 \
        zip unzip xz-utils zstd file lsof make psmisc \
        python3 python3-pip python3-dev python3-venv pipx \
        build-essential pkg-config cmake ninja-build \
        procps vim nano gh ffmpeg imagemagick pandoc poppler-utils \
        fontconfig fonts-dejavu-core fonts-noto-color-emoji \
        fonts-urw-base35 \
        chromium bubblewrap rsync socat bc \
    && ln -sf "$(which fdfind)" /usr/local/bin/fd \
    && ln -sf "$(which batcat)" /usr/local/bin/bat \
    && git lfs install --system \
    && rm -rf /var/lib/apt/lists/*

# Follow NodeSource's current LTS channel and npm's latest release.
# Fail rather than silently install npm on an unsupported Node engine.
RUN curl -fsSL https://deb.nodesource.com/setup_lts.x -o /tmp/nodesource.sh \
    && bash /tmp/nodesource.sh \
    && rm /tmp/nodesource.sh \
    && apt-get install -y --no-install-recommends nodejs \
    && npm install --global --engine-strict npm@latest \
    && node --version && npm --version \
    && npm cache clean --force \
    && rm -rf /var/lib/apt/lists/*

# Small browser-backed fetcher for local models. It uses the Debian Chromium
# package already installed above and keeps a fresh browser profile per run.
RUN mkdir -p /opt/sannux/browser-fetch \
    && npm install --prefix /opt/sannux/browser-fetch --omit=dev --ignore-scripts playwright-core \
    && npm cache clean --force

COPY --chmod=0755 browser-fetch/browser-fetch.mjs /opt/sannux/browser-fetch/browser-fetch.mjs

RUN ln -sf /opt/sannux/browser-fetch/browser-fetch.mjs /usr/local/bin/browser-fetch

# Pi Coding Agent. The npm package installs the `pi` binary on PATH.
RUN npm install -g @earendil-works/pi-coding-agent

# Codex is available for Pi extensions and nested agent calls.
RUN npm install -g @openai/codex@latest \
    && codex --version \
    && codex exec --help >/dev/null \
    && codex app-server --help >/dev/null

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

USER agent
WORKDIR /workspace

# Keep uv/uvx outside the mounted agent home, available to every fresh run.
# An image stage has no release cooldown, so uv is pinned (#50) to a release
# at least 7 days old, by tag and multi-arch index digest.
# To update: pick a release 7+ days old, then take its index digest from
# `docker buildx imagetools inspect ghcr.io/astral-sh/uv:<version>`.
COPY --from=ghcr.io/astral-sh/uv:0.13.15@sha256:9e1afff0fa28872489c48436636abdb8b81f1a7cb4ad2052e73cb28b834f0027 /uv /uvx /usr/local/bin/

# Image entrypoint. With ENTRYPOINT (instead of CMD), any args passed to
# `docker compose run --rm agent <args>` go straight to `pi`. So:
#   docker compose run --rm agent             -> pi
#   docker compose run --rm agent --version   -> pi --version
#   docker compose run --rm agent -p "..."    -> pi -p "..." (print mode)
# For an interactive shell, override the entrypoint:
#   docker compose run --rm --entrypoint bash agent
ENTRYPOINT ["pi"]
