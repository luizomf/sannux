#!/usr/bin/env python3
"""Check the sannux template guards that past incidents and policies rely on.

Each check names the problem it prevents. It does not validate prose or
user-specific values such as model names, endpoints or real workspace paths.
"""

from __future__ import annotations

import argparse
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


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
            if text.count("type: bind") != text.count("create_host_path: false"):
                self.fail(relative, "every bind mount needs create_host_path: false")

            relative = f"templates/{template.name}/.env.example"
            text = self.read(relative)
            for key in ["WORKSPACE_PATH", "AGENT_HOME_PATH"]:
                self.require_regex(relative, text, rf"^{key}=$",
                                   f"{key} present and intentionally blank")
            # Published ports and SSH stay on loopback unless the user opts in.
            for match in re.finditer(r"^(\w*_BIND_ADDRESS)=(.*)$", text, re.MULTILINE):
                if match.group(2) != "127.0.0.1":
                    self.fail(relative, f"{match.group(1)} must default to 127.0.0.1")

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
        self.require_contains(
            "templates/pi/Dockerfile", self.read("templates/pi/Dockerfile"),
            "COPY --from=ghcr.io/astral-sh/uv:latest /uv /uvx /usr/local/bin/",
            "floating uv/uvx installed outside the mounted home")

    def check_tool_update_policy(self) -> None:
        # Owner policy (#29): only the Debian base is pinned; tools follow
        # upstream channels and refresh on uncached rebuilds. RTK stays out (#38).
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
            for line in code.splitlines():
                if "@sha256:" in line and not line.startswith("FROM debian:"):
                    self.fail(relative, "only the Debian base may be digest-pinned")
            self.require_regex(relative, text, r"^FROM debian:\S+@sha256:[a-f0-9]{64}$",
                               "digest-pinned Debian base")
            # PR #46: the digest is pinned, so only an upgrade brings Debian
            # security fixes for inherited packages into a rebuild.
            self.require_regex(relative, code,
                               r"apt-get update \\\s*&& apt-get upgrade -y\b",
                               "apt-get upgrade of inherited Debian packages")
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
        # Upstream-owned locks are not sannux pins: keep consuming them as-is.
        self.require_terms("templates/hermes/Dockerfile",
                           self.read("templates/hermes/Dockerfile"),
                           ["--locked", "npm ci --no-audit --no-fund"])

    def run(self) -> int:
        self.check_host_paths()
        self.check_copy_file_modes()
        self.check_self_update_guards()
        self.check_tool_update_policy()

        if self.errors:
            print("sannux contract check failed:", file=sys.stderr)
            for error in self.errors:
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
