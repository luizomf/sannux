#!/usr/bin/env python3
"""Offline regressions through the contract checker's public --root CLI.

Each test feeds the checker a broken copy of the repo and asserts the specific
error, so trimming a check makes its test fail instead of passing silently.
"""

import os
import re
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
CHECK = ROOT / "scripts/check-doc-contract.py"


class ContractCheckTests(unittest.TestCase):
    def setUp(self) -> None:
        self.temp = tempfile.TemporaryDirectory(prefix="sannux-policy-test-")
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        # Copy tracked source only, never local .env, agent state or build output.
        paths = subprocess.check_output(
            ["git", "ls-files", "-z"], cwd=ROOT, text=True
        ).split("\0")
        for relative in filter(None, paths):
            source = ROOT / relative
            if source.name.startswith(".env") and source.name != ".env.example":
                continue
            target = self.root / relative
            target.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(source, target)

    def check(self) -> subprocess.CompletedProcess[str]:
        return subprocess.run(
            [sys.executable, str(CHECK), "--root", str(self.root)],
            capture_output=True, text=True, timeout=30,
        )

    def assert_rejected(self, message: str) -> None:
        result = self.check()
        self.assertEqual(result.returncode, 1, result.stdout + result.stderr)
        self.assertIn(message, result.stderr)

    def reject_change(self, relative: str, old: str, new: str, message: str) -> None:
        path = self.root / relative
        original = path.read_text()
        self.assertIn(old, original)
        path.write_text(original.replace(old, new))
        try:
            self.assert_rejected(message)
        finally:
            path.write_text(original)

    def test_current_channels_and_compatibility_contract_pass(self) -> None:
        result = self.check()
        self.assertEqual(result.returncode, 0, result.stderr)

    def test_no_dockerfile_installs_rtk(self) -> None:
        dockerfiles = sorted((self.root / "templates").glob("*/Dockerfile"))
        self.assertEqual(len(dockerfiles), 10)
        for path in dockerfiles:
            with self.subTest(template=path.parent.name):
                self.assertNotRegex(path.read_text(), re.compile(r"\brtk\b", re.IGNORECASE))

    def test_every_template_rejects_tool_pins(self) -> None:
        for path in sorted((self.root / "templates").glob("*/Dockerfile")):
            relative = str(path.relative_to(self.root))
            for old, new, message in [
                ("ENV DEBIAN_FRONTEND", "ARG TOOL_VERSION=1.2.3\nENV DEBIAN_FRONTEND", "tool update policy"),
                ("setup_lts.x", "setup_24.x", "tool update policy"),
                ("npm@latest", "npm@12.0.2", "tool update policy"),
            ]:
                if path.parent.name == "hermes" and old != "ENV DEBIAN_FRONTEND":
                    continue  # Node and npm come from the Hermes image.
                with self.subTest(template=path.parent.name, change=new):
                    self.reject_change(relative, old, new, message)

    def test_every_template_rejects_rtk_installation(self) -> None:
        for path in sorted((self.root / "templates").glob("*/Dockerfile")):
            relative = str(path.relative_to(self.root))
            for instruction in [
                "RUN curl -fsSL https://github.com/rtk-ai/rtk/releases/latest/download/rtk.tar.gz",
                "COPY rtk /usr/local/bin/rtk",
                "RUN npm install -g rtk",
            ]:
                with self.subTest(template=path.parent.name, instruction=instruction):
                    self.reject_change(relative, "ENV DEBIAN_FRONTEND",
                                       instruction + "\nENV DEBIAN_FRONTEND",
                                       "RTK must not be installed")

    def test_build_context_copies_need_explicit_modes(self) -> None:
        for path in sorted((self.root / "templates").glob("*/Dockerfile")):
            relative = str(path.relative_to(self.root))
            with self.subTest(template=path.parent.name):
                self.reject_change(relative, "ENV DEBIAN_FRONTEND",
                                   "COPY entrypoint.sh /entrypoint.sh\nENV DEBIAN_FRONTEND",
                                   "needs an explicit --chmod")
        for template in ["agy", "claude-code", "codex-ollama", "hermes", "pi", "remote-dev"]:
            relative = f"templates/{template}/Dockerfile"
            text = (self.root / relative).read_text()
            old = next(line for line in text.splitlines()
                       if line.startswith("COPY --chmod="))
            new = "COPY " + old.split(maxsplit=2)[2]
            with self.subTest(template=template, line=old):
                self.reject_change(relative, old, new, "needs an explicit --chmod")

    def test_every_template_upgrades_debian_packages(self) -> None:
        for path in sorted((self.root / "templates").glob("*/Dockerfile")):
            relative = str(path.relative_to(self.root))
            for old, new in [("    && apt-get upgrade -y --no-install-recommends \\\n", ""),
                             ("apt-get upgrade -y", "# apt-get upgrade -y")]:
                with self.subTest(template=path.parent.name, change=new):
                    self.reject_change(relative, old, new,
                                       "apt-get upgrade of inherited Debian packages")

    def test_self_update_guards_remain(self) -> None:
        self.reject_change("templates/claude-code/Dockerfile",
                           "ENV DISABLE_AUTOUPDATER=1\n", "",
                           "Claude Code self-update disabled")
        for template, tool in [("claude-code", "claude"), ("agy", "agy")]:
            relative = f"templates/{template}/entrypoint.sh"
            for old, new in [(f'-x "$HOME/.local/bin/{tool}"', '-x "/nonexistent"'),
                             ('image." >&2', 'image."')]:
                with self.subTest(template=template, change=new):
                    self.reject_change(relative, old, new, f"~/.local/bin/{tool} shadows")

    def test_browser_fetch_copies_stay_identical(self) -> None:
        relative = "templates/codex-ollama/browser-fetch/browser-fetch.mjs"
        path = self.root / relative
        path.write_text(path.read_text() + "// drift\n")
        self.assert_rejected("differs from templates/")

    def test_codex_floats_without_losing_cli_checks(self) -> None:
        for template in ["pi", "codex", "codex-ollama", "remote-dev"]:
            relative = f"templates/{template}/Dockerfile"
            for old, new, message in [
                ("@openai/codex@latest", "@openai/codex@0.153.3", "tool update policy"),
                ("codex exec --help", "true", "codex exec --help"),
                ("codex app-server --help", "true", "codex app-server --help"),
            ]:
                with self.subTest(template=template, change=new):
                    self.reject_change(relative, old, new, message)

    def test_uv_stays_pinned_outside_home(self) -> None:
        dockerfile = "templates/pi/Dockerfile"
        line = next(line for line in (self.root / dockerfile).read_text().splitlines()
                    if line.startswith("COPY --from=ghcr.io/astral-sh/uv:"))
        tag, digest = line.split()[1].removeprefix("--from=ghcr.io/astral-sh/uv:").split("@")
        for old, new in [(f"{tag}@{digest}", "latest"),
                         (f"@{digest}", ""),
                         (f"{tag}@", "latest@"),
                         ("/uv /uvx /usr/local/bin/", "/uv /uvx /home/agent/.local/bin/")]:
            with self.subTest(change=new):
                self.reject_change(dockerfile, old, new, "uv/uvx pinned by tag and digest")

    def test_uv_digest_exception_stays_narrow(self) -> None:
        pinned = "COPY --from=ghcr.io/astral-sh/other:1.0.0@sha256:" + "a" * 64 + " /x /usr/local/bin/\n"
        for template in ["pi", "codex"]:
            with self.subTest(template=template):
                self.reject_change(f"templates/{template}/Dockerfile", "USER agent\n",
                                   pinned + "USER agent\n", "may be digest-pinned")

    def test_external_image_copies_stay_limited_to_pinned_uv(self) -> None:
        pi = "templates/pi/Dockerfile"
        uv_line = next(line for line in (self.root / pi).read_text().splitlines()
                       if line.startswith("COPY --from=ghcr.io/astral-sh/uv:"))
        self.reject_change("templates/codex/Dockerfile", "USER agent\n",
                           uv_line + "\nUSER agent\n", "only allowed COPY --from")
        self.reject_change(pi, uv_line, uv_line + "\nCOPY --from=ghcr.io/astral-sh/uv:latest "
                           "/uv /tmp/uv", "only allowed COPY --from")
        self.reject_change("templates/codex/Dockerfile", "USER agent\n",
                           "COPY --from=example/tool:1.2.3 /x /usr/local/bin/x\nUSER agent\n",
                           "only allowed COPY --from")

    def test_cooldown_overrides_outside_dockerfiles_are_rejected(self) -> None:
        self.reject_change("templates/pi/compose.yml", "USER_UID: ${USER_UID:-1000}",
                           "USER_UID: ${USER_UID:-1000}\n        NPM_CONFIG_MIN_RELEASE_AGE: 0",
                           "release cooldown is set only by")
        self.reject_change("justfile", "docker compose build --no-cache --pull",
                           "docker compose build --no-cache --pull "
                           "--build-arg NPM_CONFIG_MIN_RELEASE_AGE=0",
                           "release cooldown is set only by")

    def test_every_template_keeps_npm_release_cooldown(self) -> None:
        cooldown = "ARG NPM_CONFIG_MIN_RELEASE_AGE=7\n"
        for path in sorted((self.root / "templates").glob("*/Dockerfile")):
            relative = str(path.relative_to(self.root))
            text = path.read_text()
            moved = text.replace(cooldown, "").replace("\nUSER ", "\n" + cooldown + "USER ", 1)
            for message, change in [
                ("missing npm release cooldown", lambda t: t.replace(cooldown, "")),
                ("missing npm release cooldown", lambda t: t.replace(cooldown, cooldown.replace("7", "0"))),
                ("must be the first instruction after FROM", lambda t: moved),
                ("must be the first instruction after FROM", lambda t: t.replace(
                    cooldown, "").replace("\nFROM ", "\n" + cooldown + "FROM ", 1)),
                ("must be the first instruction after FROM", lambda t: t.replace(
                    cooldown, "RUN npx -y cowsay hi\n" + cooldown)),
                ("use exactly one FROM", lambda t: t.replace(
                    "ENV DEBIAN_FRONTEND", "FROM debian:trixie AS second\nENV DEBIAN_FRONTEND")),
                ("release cooldown is set only by", lambda t: t.replace(
                    "ENV DEBIAN_FRONTEND", "ENV NPM_CONFIG_MIN_RELEASE_AGE=0\nENV DEBIAN_FRONTEND")),
                ("release cooldown is set only by", lambda t: t.replace(
                    "\nUSER ", "\nRUN npm install --min-release-age=0 -g x\nUSER ", 1)),
            ]:
                with self.subTest(template=path.parent.name, message=message):
                    path.write_text(change(text))
                    try:
                        self.assert_rejected(message)
                    finally:
                        path.write_text(text)

    def test_rebuild_refreshes_layers_and_external_images(self) -> None:
        for flag in ["--no-cache", "--pull"]:
            with self.subTest(flag=flag):
                self.reject_change("justfile", "build --no-cache --pull",
                                   "build " + ("--pull" if flag == "--no-cache" else "--no-cache"),
                                   "uncached rebuild")

    def test_hermes_base_stays_the_pinned_official_image(self) -> None:
        path = "templates/hermes/Dockerfile"
        pin = re.search(r"^FROM (nousresearch/hermes-agent:v\S+?)(@sha256:\S+)$",
                        (self.root / path).read_text(), re.MULTILINE)
        image, digest = pin.groups()
        for new in [image, "nousresearch/hermes-agent:latest" + digest,
                    image.replace("nousresearch", "someone") + digest]:
            with self.subTest(base=new):
                self.reject_change(path, image + digest, new, "missing digest-pinned base image")
        # The exception is for Hermes only.
        text = (self.root / "templates/pi/Dockerfile").read_text()
        debian = re.search(r"^FROM (debian:\S+)$", text, re.MULTILINE).group(1)
        self.reject_change("templates/pi/Dockerfile", debian, image + digest,
                           "missing digest-pinned base image")

    def test_hermes_dashboard_password_is_never_a_default(self) -> None:
        self.reject_change("templates/hermes/.env.example",
                           "\nHERMES_DASHBOARD_BASIC_AUTH_PASSWORD=\n",
                           "\nHERMES_DASHBOARD_BASIC_AUTH_PASSWORD=admin\n",
                           "blank HERMES_DASHBOARD_BASIC_AUTH_PASSWORD")
        self.reject_change("templates/hermes/setup-host.sh", "/dev/urandom", "/dev/zero",
                           "random dashboard password")

    def test_unrelated_mount_guard_still_rejects_unsafe_change(self) -> None:
        self.reject_change("templates/pi/compose.yml", "create_host_path: false",
                           "create_host_path: true", "create_host_path: false")
        self.reject_change("templates/codex-ollama/compose.yml",
                           "read_only: true\n        bind:\n          create_host_path: false\n",
                           "read_only: true\n", "every bind mount needs create_host_path")

    def test_host_paths_stay_blank_and_ports_stay_local(self) -> None:
        self.reject_change("templates/pi/.env.example", "\nAGENT_HOME_PATH=\n",
                           "\nAGENT_HOME_PATH=./home\n", "AGENT_HOME_PATH present")
        self.reject_change("templates/remote-dev/.env.example", "\nSSH_BIND_ADDRESS=127.0.0.1",
                           "\nSSH_BIND_ADDRESS=0.0.0.0", "must default to 127.0.0.1")


    # Compose isolation: ports, mounts and host access.

    PORT_TEMPLATES = ["claude-code", "hermes", "remote-dev"]

    def test_ports_stay_on_loopback(self) -> None:
        for template in self.PORT_TEMPLATES:
            relative = f"templates/{template}/compose.yml"
            for new in ["${PORT_BIND_ADDRESS:-0.0.0.0}", "${PORT_BIND_ADDRESS}", ""]:
                with self.subTest(template=template, change=new):
                    self.reject_change(relative, "${PORT_BIND_ADDRESS:-127.0.0.1}:", new and new + ":",
                                       "port must start with ${<NAME>_BIND_ADDRESS:-127.0.0.1}:")
        self.reject_change("templates/remote-dev/compose.yml", "${SSH_BIND_ADDRESS:-127.0.0.1}",
                           "${SSH_BIND_ADDRESS:-0.0.0.0}", "port must start with")
        # A literal port inside an anchored list reached through `ports: *alias`.
        self.reject_change("templates/claude-code/compose.yml",
                           "'${PORT_BIND_ADDRESS:-127.0.0.1}:${HOST_PORT_3000:-3000}:3000'",
                           "'3000:3000'", "port must start with")

    def test_new_ports_must_be_loopback_block_lists(self) -> None:
        for ports, message in [("    ports:\n      - '3000:3000'\n", "port must start with"),
                               ("    ports: ['3000:3000']\n", "ports: must be a block list"),
                               ("    ports: *undefined\n", "ports: must be a block list")]:
            with self.subTest(ports=ports):
                self.reject_change("templates/pi/compose.yml", "    volumes:\n",
                                   ports + "    volumes:\n", message)

    def test_bind_address_defaults_stay_in_env_example(self) -> None:
        for template in self.PORT_TEMPLATES:
            relative = f"templates/{template}/.env.example"
            with self.subTest(template=template):
                self.reject_change(relative, "\nPORT_BIND_ADDRESS=127.0.0.1\n", "\n",
                                   "PORT_BIND_ADDRESS is used in compose.yml and needs")
                self.reject_change(relative, "\nPORT_BIND_ADDRESS=127.0.0.1\n",
                                   "\nPORT_BIND_ADDRESS=0.0.0.0\n", "must default to 127.0.0.1")
        # The comment above it also says SSH_BIND_ADDRESS=127.0.0.1; it must not count.
        self.reject_change("templates/remote-dev/.env.example", "\nSSH_BIND_ADDRESS=127.0.0.1\n",
                           "\n", "SSH_BIND_ADDRESS is used in compose.yml and needs")

    def test_only_guarded_long_syntax_bind_mounts(self) -> None:
        for path in sorted((self.root / "templates").glob("*/compose.yml")):
            relative = str(path.relative_to(self.root))
            text = path.read_text()
            dash = re.search(r"^( *)- type: bind\n", text, re.MULTILINE).group(0)
            pad = dash[:dash.index("-")]
            for extra, message in [
                ("- /var/run/docker.sock:/var/run/docker.sock", "mount must be long-syntax"),
                ("- ~/.ssh:/home/agent/.ssh", "mount must be long-syntax"),
                ("- type: volume\n" + pad + "  source: data\n" + pad + "  target: /data",
                 "mount must be long-syntax"),
                ("- type: bind\n" + pad + "  source: ~/.ssh\n" + pad + "  target: /home/agent/.ssh\n"
                 + pad + "  bind:\n" + pad + "    create_host_path: false",
                 "bind mount source must be"),
            ]:
                with self.subTest(template=path.parent.name, extra=extra.splitlines()[0]):
                    self.reject_change(relative, dash, pad + extra + "\n" + dash, message)
        self.reject_change("templates/pi/compose.yml", "outside this repo}\n        target: /workspace",
                           "outside this repo}/..\n        target: /workspace",
                           "bind mount source must be")

    def test_catalog_mount_stays_read_only(self) -> None:
        self.reject_change("templates/codex-ollama/compose.yml", "        read_only: true\n", "",
                           "extra mount must be read_only: true")
        # The exception is for codex-ollama's catalog only.
        self.reject_change("templates/codex-ollama/compose.yml",
                           "${CODEX_MODEL_CATALOG_HOST_PATH:-./model_catalog.json}",
                           "${CODEX_MODEL_CATALOG_HOST_PATH:-~/.codex}", "bind mount source must be")

    def test_no_host_access_in_compose(self) -> None:
        for template in ["pi", "claude-code", "hermes", "remote-dev"]:
            relative = f"templates/{template}/compose.yml"
            for line, message in [
                ("privileged: true", "privileged is not allowed"),
                ("cap_add: [SYS_ADMIN]", "cap_add is not allowed"),
                ("devices: ['/dev/kvm:/dev/kvm']", "devices is not allowed"),
                ("network_mode: host", "network_mode host namespace is not allowed"),
                ("pid: host", "pid host namespace is not allowed"),
                ("secrets: [host_key]", "secrets is not allowed"),
                ("extends: {file: ../other/compose.yml, service: agent}",
                 "extends is not allowed"),
                ("environment: {DOCKER_HOST: unix:///var/run/docker.sock}",
                 "docker.sock must not be reachable"),
            ]:
                with self.subTest(template=template, line=line):
                    self.reject_change(relative, "    stdin_open: true\n",
                                       f"    stdin_open: true\n    {line}\n", message)

    # Host setup scripts.

    def test_setup_scripts_reject_unsafe_paths(self) -> None:
        for path in sorted((self.root / "templates").glob("*/setup-host.sh")):
            relative = str(path.relative_to(self.root))
            for key in ["WORKSPACE_PATH", "AGENT_HOME_PATH"]:
                with self.subTest(template=path.parent.name, key=key):
                    self.reject_change(relative, f"\nreject_unsafe_path {key} ", "\n# ",
                                       f"must call reject_unsafe_path {key}")

    def test_setup_scripts_stay_executable(self) -> None:
        scripts = sorted((self.root / "templates").glob("*/setup-host.sh"))
        self.assertEqual(len(scripts), 10)
        for path in scripts:
            mode = path.stat().st_mode
            with self.subTest(template=path.parent.name):
                os.chmod(path, 0o644)
                try:
                    self.assert_rejected(f"templates/{path.parent.name}/setup-host.sh: "
                                         "setup script is not executable")
                finally:
                    os.chmod(path, mode)

if __name__ == "__main__":
    unittest.main()
