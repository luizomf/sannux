#!/usr/bin/env python3
"""Check the sannux template guards that past incidents and policies rely on.

Each check names the problem it prevents. It does not validate prose or
user-specific values such as model names, endpoints or real workspace paths.
"""

from __future__ import annotations

import argparse
import os
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]

# Compose parsing without a YAML library: `ports:`/`volumes:` keys at any depth,
# whose value is an indented block list or a *alias to an anchored one.
LIST_KEY = re.compile(r"^\s*(ports|volumes):\s*(.*?)\s*$")
ANCHOR = re.compile(r"^\s*[\w.-]+:\s*&([\w-]+)\s*$")
LOOPBACK_PORT = re.compile(r"""^['"]?\$\{(\w+_BIND_ADDRESS):-127\.0\.0\.1\}:""")
# #50, #52: the tool pins. An image has no release cooldown, so uv and Hermes'
# base are pinned to a release at least 7 days old; scripts/bump-pins moves both.
HERMES_FROM = r"FROM nousresearch/hermes-agent:v\d+\.\d+\.\d+@sha256:[a-f0-9]{64}"
DEBIAN_FROM = r"FROM debian:\S+@sha256:[a-f0-9]{64}"
UV_COPY = (r"COPY --from=ghcr\.io/astral-sh/uv:\d+\.\d+\.\d+@sha256:[a-f0-9]{64} "
           r"/uv /uvx /usr/local/bin/")
NPM_COOLDOWN = "ARG NPM_CONFIG_MIN_RELEASE_AGE=7"
HOST_DIR_SOURCE = re.compile(r"^\$\{(?:WORKSPACE_PATH|AGENT_HOME_PATH):\?[^}]*\}$")
# Narrow exception: codex-ollama mounts a model catalog file, read-only, that
# defaults to the template's own copy. No other template mounts anything else.
READ_ONLY_EXTRA_SOURCES = {
    "codex-ollama": "${CODEX_MODEL_CATALOG_HOST_PATH:-./model_catalog.json}",
}
# Each of these hands the agent the host (or root on it), or brings in host
# files or Compose config this checker does not see: an approvals-bypassed agent
# must never get them by default.
FORBIDDEN_COMPOSE = [
    (r"^\s*(privileged|cap_add|devices|security_opt|volumes_from"
     r"|secrets|configs|include|extends):",
     "is not allowed in agent containers"),
    (r"^\s*(network_mode|pid|ipc|userns_mode|uts):\s*['\"]?host\b",
     "host namespace is not allowed in agent containers"),
    (r"(docker\.sock)", "must not be reachable from agent containers"),
]


def code_lines(text: str) -> list[str]:
    return [line for line in text.splitlines()
            if line.strip() and not line.lstrip().startswith("#")]


def indent(line: str) -> int:
    return len(line) - len(line.lstrip())


def nested_block(lines: list[str], start: int) -> list[str]:
    """Lines under the key at lines[start]; a list may sit at the key's indent."""
    body = []
    for line in lines[start + 1:]:
        if indent(line) < indent(lines[start]) or (
                indent(line) == indent(lines[start]) and not line.lstrip().startswith("- ")):
            break
        body.append(line)
    return body


def list_items(body: list[str]) -> list[list[str]] | None:
    """Split a block list into items (stripped lines), or None if it is not one."""
    if not body or not body[0].lstrip().startswith("- "):
        return None
    items: list[list[str]] = []
    for line in body:
        if indent(line) == indent(body[0]) and line.lstrip().startswith("- "):
            items.append([line.lstrip()[2:].strip()])
        elif indent(line) > indent(body[0]):
            items[-1].append(line.strip())
        else:
            return None
    return items


def compose_lists(lines: list[str]):
    """Yield (key, items or None) for every ports:/volumes: list, aliases resolved."""
    anchors = {m[1]: i for i, line in enumerate(lines) if (m := ANCHOR.match(line))}
    for i, line in enumerate(lines):
        match = LIST_KEY.match(line)
        if not match:
            continue
        key, value = match.groups()
        if value.startswith("*"):
            start = anchors.get(value[1:])
            yield key, None if start is None else list_items(nested_block(lines, start))
        elif value == "" or value.startswith("&"):
            yield key, list_items(nested_block(lines, i))
        else:
            yield key, None


class ContractCheck:
    def __init__(self, root: Path) -> None:
        self.root = root
        self.errors: list[str] = []

    def read(self, relative: str) -> str:
        file_path = self.root / relative
        if not file_path.is_file():
            self.fail(relative, "file is missing")
            return ""
        return file_path.read_text(encoding="utf-8")

    def fail(self, relative: str, message: str) -> None:
        self.errors.append(f"{relative}: {message}")

    def require_contains(self, relative: str, text: str, needle: str,
                         description: str) -> None:
        if needle not in text:
            self.fail(relative, f"missing {description}: {needle!r}")

    def require_regex(self, relative: str, text: str, pattern: str,
                      description: str) -> None:
        if not re.search(pattern, text, flags=re.MULTILINE | re.DOTALL):
            self.fail(relative, f"missing {description}")

    def require_terms(self, relative: str, text: str, terms: list[str]) -> None:
        for term in terms:
            if term not in text:
                self.fail(relative, f"missing required term: {term}")

    def templates(self) -> list[Path]:
        return sorted(p.parent for p in (self.root / "templates").glob("*/Dockerfile"))

    def check_host_paths(self) -> None:
        # A missing host path must stop the run. Without create_host_path: false
        # Docker creates an empty folder and the agent starts with a blank or
        # misplaced home; a default value could land agent credentials in a
        # repo-local folder.
        for template in self.templates():
            relative = f"templates/{template.name}/compose.yml"
            text = self.read(relative)
            for key, target in [("WORKSPACE_PATH", r"/workspace"),
                                ("AGENT_HOME_PATH", r"/home/\S+")]:
                self.require_regex(
                    relative, text,
                    rf"source:\s*\n\s*\$\{{{key}:[\s\S]*?target:\s*{target}"
                    r"[\s\S]*?bind:\s*\n\s*create_host_path:\s*false",
                    f"{key} bind mount guarded by create_host_path: false")

            relative = f"templates/{template.name}/.env.example"
            text = self.read(relative)
            for key in ["WORKSPACE_PATH", "AGENT_HOME_PATH"]:
                self.require_regex(relative, text, rf"^{key}=$",
                                   f"{key} present and intentionally blank")

    def check_compose_isolation(self) -> None:
        # The agent runs with approvals bypassed: whatever Compose hands it is
        # in reach. Ports and SSH stay on loopback unless the user opts in;
        # mounts are only the two guarded host dirs (plus narrow read-only
        # exceptions); nothing grants the host itself.
        for template in self.templates():
            relative = f"templates/{template.name}/compose.yml"
            lines = code_lines(self.read(relative))
            for key, items in compose_lists(lines):
                if items is None:
                    self.fail(relative, f"{key}: must be a block list (or an alias to one)")
                    continue
                for item in items:
                    if key == "ports":
                        self.check_port(relative, item)
                    else:
                        self.check_mount(relative, template.name, item)
            for pattern, message in FORBIDDEN_COMPOSE:
                for line in lines:
                    if match := re.search(pattern, line):
                        self.fail(relative, f"{match.group(1)} {message}: {line.strip()}")

            env_relative = f"templates/{template.name}/.env.example"
            env_text = self.read(env_relative)
            for match in re.finditer(r"^(\w*_BIND_ADDRESS)=(.*)$", env_text, re.MULTILINE):
                if match.group(2) != "127.0.0.1":
                    self.fail(env_relative, f"{match.group(1)} must default to 127.0.0.1")
            for name in sorted(set(re.findall(r"\$\{(\w+_BIND_ADDRESS)", "\n".join(lines)))):
                if not re.search(rf"^{name}=127\.0\.0\.1$", env_text, re.MULTILINE):
                    self.fail(env_relative, f"{name} is used in compose.yml and needs "
                                            f"a {name}=127.0.0.1 line")

    def check_port(self, relative: str, item: list[str]) -> None:
        if len(item) != 1 or not LOOPBACK_PORT.match(item[0]):
            self.fail(relative, "port must start with ${<NAME>_BIND_ADDRESS:-127.0.0.1}: "
                                + " ".join(item))

    def check_mount(self, relative: str, template: str, item: list[str]) -> None:
        if item[0] != "type: bind":
            self.fail(relative, "mount must be long-syntax `type: bind`: " + item[0])
            return
        match = re.search(r"^source:(.*?)^target:", "\n".join(item), re.MULTILINE | re.DOTALL)
        source = " ".join(match.group(1).split()) if match else ""
        if "create_host_path: false" not in item:
            self.fail(relative, f"every bind mount needs create_host_path: false: {source}")
        if HOST_DIR_SOURCE.match(source):
            return
        if source == READ_ONLY_EXTRA_SOURCES.get(template):
            if "read_only: true" not in item:
                self.fail(relative, f"extra mount must be read_only: true: {source}")
            return
        self.fail(relative, "bind mount source must be ${WORKSPACE_PATH:?...} or "
                            f"${{AGENT_HOME_PATH:?...}}: {source or item}")

    def check_setup_scripts(self) -> None:
        # `just setup` runs setup-host.sh directly, and reject_unsafe_path keeps
        # it from pointing the agent at /, the real home or this checkout.
        for template in self.templates():
            relative = f"templates/{template.name}/setup-host.sh"
            text = self.read(relative)
            if text and not os.access(self.root / relative, os.X_OK):
                self.fail(relative, "setup script is not executable")
            for key in ["WORKSPACE_PATH", "AGENT_HOME_PATH"]:
                if not re.search(rf"^reject_unsafe_path {key} ", text, re.MULTILINE):
                    self.fail(relative, f"setup script must call reject_unsafe_path {key}")

    def check_copy_file_modes(self) -> None:
        # PR #42: plain COPY keeps the build context's modes; a 0700 checkout
        # (umask 077) shipped an entrypoint the non-root agent user could not run.
        for template in self.templates():
            relative = f"templates/{template.name}/Dockerfile"
            for line in self.read(relative).splitlines():
                words = line.split()
                if not words or words[0].upper() not in {"COPY", "ADD"}:
                    continue
                if any(word.startswith("--from=") for word in words):
                    continue
                if not any(word.startswith("--chmod=") for word in words):
                    self.fail(relative, "build-context COPY/ADD needs an explicit --chmod: "
                                        + line.strip())

    def check_self_update_guards(self) -> None:
        # PR #44: the image is the update channel. In-container self-updates or
        # first-run installs write into the mounted home, and a home binary then
        # shadows every later rebuild.
        self.require_contains("templates/claude-code/Dockerfile",
                              self.read("templates/claude-code/Dockerfile"),
                              "ENV DISABLE_AUTOUPDATER=1",
                              "Claude Code self-update disabled in the image")
        for template, tool in [("claude-code", "claude"), ("agy", "agy")]:
            relative = f"templates/{template}/entrypoint.sh"
            self.require_regex(relative, self.read(relative),
                               rf'-x "\$HOME/\.local/bin/{tool}" \]\].*?>&2\s*\nfi',
                               f"stderr warning when ~/.local/bin/{tool} shadows the image")
        if "curl " in self.read("templates/agy/entrypoint.sh"):
            self.fail("templates/agy/entrypoint.sh", "install agy at image build, not on first run")
        self.require_contains("templates/agy/Dockerfile", self.read("templates/agy/Dockerfile"),
                              "--dir /usr/local/bin", "agy installed outside the mounted home")
        # PR #27: uv/uvx must live in the image, not in the replaceable home.
        # #50: an image stage has no release cooldown, so uv is pinned by tag
        # and digest to a release at least 7 days old (the one allowed pin).
        self.require_regex(
            "templates/pi/Dockerfile", self.read("templates/pi/Dockerfile"),
            rf"^{UV_COPY}$",
            "uv/uvx pinned by tag and digest, installed outside the mounted home")

    def check_hermes_dashboard_login(self) -> None:
        # #52: the dashboard manages API keys and Hermes only starts it with a
        # login. setup-host.sh writes a random password when the value is blank,
        # so a default here would become everyone's password.
        relative = "templates/hermes/.env.example"
        self.require_regex(relative, self.read(relative),
                           r"^HERMES_DASHBOARD_BASIC_AUTH_PASSWORD=$",
                           "blank HERMES_DASHBOARD_BASIC_AUTH_PASSWORD")
        relative = "templates/hermes/setup-host.sh"
        self.require_contains(relative, self.read(relative), "/dev/urandom",
                              "random dashboard password")

    def check_tool_update_policy(self) -> None:
        # Owner policy (#29): only base images (and Pi's uv) are pinned; tools
        # follow upstream channels and refresh on uncached rebuilds. Hermes is
        # built on its official image, since its installer no longer works for a
        # non-root user (#52). RTK stays out (#38).
        for template in self.templates():
            relative = f"templates/{template.name}/Dockerfile"
            text = self.read(relative)
            code = "\n".join(line for line in text.splitlines()
                             if not line.lstrip().startswith("#"))
            forbidden = [
                r"\b\w*(?:VERSION|SHA256|_TAG|_COMMIT)\s*=\s*[\"']?(?:v?\d|[a-f0-9]{40})",
                r"setup_\d+\.x",
                r"@[~^<>=]*\d+(?:\.\d+)*",
                r"https?://\S*/(?:v?\d+\.\d+[^/\s]*|[a-f0-9]{40})/",
                r"--(?:branch|tag)\s+[\"']?(?:v?\d|[a-f0-9]{40})",
            ]
            if re.search(r"\brtk\b", code, re.IGNORECASE):
                self.fail(relative, "RTK must not be installed or invoked in Dockerfiles")
            if any(re.search(pattern, code) for pattern in forbidden):
                self.fail(relative, "tool update policy forbids fixed tool versions/checksums "
                                    "(pins need owner approval; report the incompatibility)")
            base = HERMES_FROM if template.name == "hermes" else DEBIAN_FROM
            for line in code.splitlines():
                pinned_uv = template.name == "pi" and re.fullmatch(UV_COPY, line)
                if "@sha256:" in line and not re.fullmatch(base, line) and not pinned_uv:
                    self.fail(relative, "only the base image (and Pi's uv, #50) "
                                        "may be digest-pinned")
                # #50: an image stage has no release cooldown; Pi's pinned uv
                # is the only external image a template may copy from.
                if re.match(r"(?i)(COPY|ADD)\s.*--from=", line) and not pinned_uv:
                    self.fail(relative, "the only allowed COPY --from is Pi's pinned uv "
                                        f"(#50): {line.strip()}")
            if template.name == "pi" and len(re.findall(r"(?im)^COPY --from=", code)) != 1:
                self.fail(relative, "the only allowed COPY --from is Pi's pinned uv (#50)")
            self.require_regex(relative, text, rf"^{base}$",
                               "digest-pinned base image (Hermes' official image for "
                               "hermes, Debian for the others)")
            # PR #46: the digest is pinned, so only an upgrade brings Debian
            # security fixes for inherited packages into a rebuild.
            self.require_regex(relative, code,
                               r"apt-get update \\\s*&& apt-get upgrade -y\b",
                               "apt-get upgrade of inherited Debian packages")
            if template.name == "hermes":
                continue  # Node and npm come from the Hermes image.
            self.require_terms(relative, text, [
                "https://deb.nodesource.com/setup_lts.x",
                "npm install --global --engine-strict npm@latest",
                "node --version", "npm --version",
            ])
            if template.name in {"codex", "codex-ollama", "pi", "remote-dev"}:
                self.require_contains(relative, text, "npm install -g @openai/codex@latest",
                                      "floating Codex installation")
                self.require_terms(relative, text, ["codex --version", "codex exec --help",
                                                   "codex app-server --help"])
        self.require_contains("justfile", self.read("justfile"),
                              "docker compose build --no-cache --pull",
                              "uncached rebuild with refreshed external images")

    def check_release_cooldown(self) -> None:
        # #50: floating installs resolve the newest release, so a hijacked one
        # published minutes before a rebuild would land in the image. The ARG
        # makes npm skip versions younger than 7 days for every RUN after it,
        # so it is the first instruction of the only stage. Nothing may lower
        # it: not the Dockerfile, the Compose build args or the justfile.
        override = re.compile(r"min.release.age", re.IGNORECASE)
        for template in self.templates():
            relative = f"templates/{template.name}/Dockerfile"
            lines = code_lines(self.read(relative))
            froms = [i for i, line in enumerate(lines) if line.upper().startswith("FROM ")]
            if NPM_COOLDOWN not in (line.strip() for line in lines):
                self.fail(relative, f"missing npm release cooldown: {NPM_COOLDOWN!r}")
            elif len(froms) != 1:
                self.fail(relative, f"{NPM_COOLDOWN!r} covers one stage: use exactly one FROM")
            elif froms[0] + 1 >= len(lines) or lines[froms[0] + 1] != NPM_COOLDOWN:
                self.fail(relative, f"{NPM_COOLDOWN!r} must be the first instruction "
                                    "after FROM")
            compose = f"templates/{template.name}/compose.yml"
            for path, text in [(relative, lines), (compose, code_lines(self.read(compose)))]:
                for line in text:
                    if override.search(line) and line.strip() != NPM_COOLDOWN:
                        self.fail(path, f"release cooldown is set only by "
                                        f"{NPM_COOLDOWN!r}: {line.strip()}")
        for line in code_lines(self.read("justfile")):
            if override.search(line):
                self.fail("justfile", f"release cooldown is set only by "
                                      f"{NPM_COOLDOWN!r}: {line.strip()}")

    def check_shared_file_copies(self) -> None:
        # PR #18: each template is its own build context, so a shared helper is
        # copied into every template that ships it, and the copies drifted once.
        name = "browser-fetch/browser-fetch.mjs"
        copies = sorted(t for t in self.templates() if (t / name).is_file())
        if len(copies) < 2:
            return
        reference = copies[0]
        for template in copies[1:]:
            if (template / name).read_bytes() != (reference / name).read_bytes():
                self.fail(f"templates/{template.name}/{name}",
                          f"differs from templates/{reference.name}/{name}; "
                          "edit one copy, then copy it over the others")

    def run(self) -> int:
        self.check_host_paths()
        self.check_compose_isolation()
        self.check_setup_scripts()
        self.check_copy_file_modes()
        self.check_self_update_guards()
        self.check_hermes_dashboard_login()
        self.check_tool_update_policy()
        self.check_release_cooldown()
        self.check_shared_file_copies()

        if self.errors:
            print("sannux contract check failed:", file=sys.stderr)
            for error in dict.fromkeys(self.errors):
                print(f"- {error}", file=sys.stderr)
            return 1

        print("sannux contract check passed")
        return 0


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", type=Path, default=ROOT,
                        help="Repository root to validate (defaults to this checkout).")
    return parser.parse_args()


def main() -> int:
    return ContractCheck(parse_args().root.resolve()).run()


if __name__ == "__main__":
    raise SystemExit(main())
