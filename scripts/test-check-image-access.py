#!/usr/bin/env python3
"""Offline tests for scripts/check-image-access, with a fake docker on PATH."""

from __future__ import annotations

import os
import re
import subprocess
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
CHECK = ROOT / "scripts" / "check-image-access"
# Runs of the image's own entrypoint print FAKE_STDERR; the script's probes, which
# pass --entrypoint, succeed. `hermes` is on PATH only when FAKE_HERMES is set.
DOCKER = """#!/bin/sh
case "$*" in
  *"command -v hermes"*) [ -n "$FAKE_HERMES" ]; exit ;;
  *--entrypoint*) cat >/dev/null; exit 0 ;;
esac
case "$*" in *"$FAKE_ON") echo "$FAKE_STDERR" >&2; exit "$FAKE_STATUS" ;; esac
echo 1.0
"""


class CheckImageAccessTests(unittest.TestCase):
    def check(self, stderr: str = "", status: int = 0, on: str = "--version",
              hermes: str = "") -> subprocess.CompletedProcess:
        with tempfile.TemporaryDirectory(prefix="sannux-access-test-") as temp:
            docker = Path(temp) / "docker"
            docker.write_text(DOCKER)
            docker.chmod(0o755)
            return subprocess.run(
                [str(CHECK), "example/image"], capture_output=True, text=True, check=False,
                env={**os.environ, "PATH": f"{temp}:{os.environ['PATH']}", "FAKE_ON": on,
                     "FAKE_STDERR": stderr, "FAKE_STATUS": str(status), "FAKE_HERMES": hermes})

    def test_a_clean_start_passes_and_harmless_messages_are_shown(self) -> None:
        self.assertEqual(self.check().returncode, 0)
        result = self.check("[config-migrate] Config schema 59 is current")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("Config schema 59", result.stderr)

    def test_a_failed_start_fails(self) -> None:
        self.assertEqual(self.check("boom", status=3).returncode, 1)

    def test_every_step_hermes_only_warns_about_fails_the_check(self) -> None:
        entrypoint = (ROOT / "templates/hermes/entrypoint.sh").read_text()
        warnings = re.findall(r'\|\| echo "([^"]+)" >&2', entrypoint)
        self.assertEqual(len(warnings), entrypoint.count("|| echo"))
        self.assertGreaterEqual(len(warnings), 3)
        for warning in warnings:
            for on in ["--version", "status"]:
                with self.subTest(warning=warning, on=on):
                    result = self.check("Traceback\n" + warning, on=on, hermes="1")
                    self.assertEqual(result.returncode, 1)
                    self.assertIn(warning, result.stderr)


if __name__ == "__main__":
    unittest.main()
