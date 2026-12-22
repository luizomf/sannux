# syntax=docker/dockerfile:1
#
# templates/remote-dev — generic SSH target for local apps with Remote SSH.
#
# Use this when the app stays on the host (Codex app, Antigravity, VS Code,
# etc.) but its commands and remote server should run inside a constrained
# Linux container.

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
    && apt-get install -y --no-install-recommends openssh-server \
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

# Codex CLI itself. The npm package installs the `codex` binary on PATH.
# Under the hood it's a Rust core wrapped by an npm shim.
RUN npm install -g @openai/codex@latest \
    && codex --version \
    && codex exec --help >/dev/null \
    && codex app-server --help >/dev/null

ARG REMOTE_USER=agent
ARG USER_UID=1000
ARG USER_GID=1000
RUN set -eux; \
    case "${REMOTE_USER}" in \
        ""|root|*[!a-zA-Z0-9_-]*) \
            echo "Invalid REMOTE_USER: ${REMOTE_USER}" >&2; \
            exit 1; \
            ;; \
    esac; \
    case "${REMOTE_USER}" in \
        [0-9]*|-*) \
            echo "REMOTE_USER must not start with a digit or dash: ${REMOTE_USER}" >&2; \
            exit 1; \
            ;; \
    esac; \
    if getent passwd "${REMOTE_USER}" >/dev/null; then \
        echo "REMOTE_USER already exists: ${REMOTE_USER}" >&2; \
        exit 1; \
    fi; \
    if getent group "${USER_GID}" >/dev/null; then \
        AGENT_GROUP="$(getent group "${USER_GID}" | cut -d: -f1)"; \
    else \
        groupadd --gid "${USER_GID}" "${REMOTE_USER}"; \
        AGENT_GROUP="${REMOTE_USER}"; \
    fi; \
    useradd --uid "${USER_UID}" --gid "${AGENT_GROUP}" \
        --create-home --shell /bin/bash "${REMOTE_USER}"; \
    passwd -d "${REMOTE_USER}"

COPY --chmod=0644 sshd_config /etc/ssh/sshd_config
COPY --chmod=0755 sshd-entrypoint.sh /usr/local/bin/sannux-sshd

USER ${REMOTE_USER}
WORKDIR /workspace
CMD ["bash"]
