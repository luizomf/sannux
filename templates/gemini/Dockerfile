# syntax=docker/dockerfile:1
#
# templates/gemini — Google Gemini CLI in a Debian-slim sandbox.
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
        procps vim nano gh ffmpeg imagemagick pandoc \
        fontconfig fonts-dejavu-core fonts-noto-color-emoji \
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

# Gemini CLI itself. The npm package installs the `gemini` binary on PATH.
#
# Current Gemini CLI releases look for a bundled ripgrep binary under their
# package directory instead of using `rg` from PATH. The npm tarball may not
# include that vendor binary, so expose Debian's ripgrep at the path Gemini
# expects.
RUN npm install -g @google/gemini-cli \
    && gemini_bundle_dir="$(dirname "$(readlink -f "$(command -v gemini)")")" \
    && rg_platform="$(node -p 'process.platform')" \
    && rg_arch="$(node -p 'process.arch')" \
    && install -d "${gemini_bundle_dir}/vendor/ripgrep" \
    && ln -sf /usr/bin/rg \
        "${gemini_bundle_dir}/vendor/ripgrep/rg-${rg_platform}-${rg_arch}" \
    && "${gemini_bundle_dir}/vendor/ripgrep/rg-${rg_platform}-${rg_arch}" --version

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

# Image entrypoint. With ENTRYPOINT (instead of CMD), any args passed to
# `docker compose run --rm agent <args>` go straight to `gemini`. So:
#   docker compose run --rm agent             -> gemini
#   docker compose run --rm agent --version   -> gemini --version
#   docker compose run --rm agent -p "..."    -> gemini -p "..." (headless)
# For an interactive shell, override the entrypoint:
#   docker compose run --rm --entrypoint bash agent
ENTRYPOINT ["gemini"]
