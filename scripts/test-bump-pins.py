#!/usr/bin/env python3
"""Offline tests for scripts/bump-pins: which release it picks, and what it edits."""

from __future__ import annotations

import contextlib
import importlib.machinery
import importlib.util
import io
import tempfile
import unittest
import urllib.error
from datetime import datetime, timedelta, timezone
from pathlib import Path

SCRIPT = Path(__file__).resolve().parent / "bump-pins"
loader = importlib.machinery.SourceFileLoader("bump_pins", str(SCRIPT))
bump_pins = importlib.util.module_from_spec(importlib.util.spec_from_loader("bump_pins", loader))
loader.exec_module(bump_pins)

NOW = datetime(2030, 1, 31, tzinfo=timezone.utc)
OLD, NEW = "sha256:" + "a" * 64, "sha256:" + "b" * 64


def days_ago(days: float) -> str:
    return (NOW - timedelta(days=days)).isoformat().replace("+00:00", "Z")


class BumpPinsTests(unittest.TestCase):
    def setUp(self) -> None:
        temp = tempfile.TemporaryDirectory(prefix="sannux-bump-test-")
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.path = self.root / "Dockerfile"
        self.releases: list[dict] = []
        self.pushed: dict[str, float] = {}
        self.hub_errors: dict[str, int] = {}
        self.digest = NEW
        self.addCleanup(setattr, bump_pins, "PINS", bump_pins.PINS)
        self.addCleanup(setattr, bump_pins, "fetch", bump_pins.fetch)
        bump_pins.PINS = [("Dockerfile", "example/tool", "example/tool", "example/tool")]
        bump_pins.fetch = self.fetch

    def fetch(self, url: str):
        if url.startswith("https://api.github.com/"):
            return self.releases
        tag = url.split("/")[-1]
        if tag in self.hub_errors:
            raise urllib.error.HTTPError(url, self.hub_errors[tag], "error", None, io.BytesIO())
        return {"digest": self.digest, "tag_last_pushed": days_ago(self.pushed[tag])}

    def release(self, tag: str, age: float, pushed: float | None = None, **flags) -> None:
        self.releases.append({"tag_name": tag, "published_at": days_ago(age),
                              "draft": False, "prerelease": False, **flags})
        self.pushed[tag] = age if pushed is None else pushed

    def bump(self, tag: str, digest: str = OLD) -> tuple[str, str]:
        """Run on a Dockerfile pinned at tag@digest; return its pin and the output."""
        self.path.write_text(f"# note\nFROM example/tool:{tag}@{digest}\nUSER agent\n")
        output = io.StringIO()
        with contextlib.redirect_stdout(output):
            bump_pins.bump(self.root, NOW)
        first, pin, last = self.path.read_text().splitlines()
        self.assertEqual((first, last), ("# note", "USER agent"))
        return pin.removeprefix("FROM example/tool:"), output.getvalue()

    def test_moves_tag_and_digest_to_the_newest_release_old_enough(self) -> None:
        self.release("v1.0.10", 6.9)
        self.release("v1.0.9", 7)
        self.release("v1.0.8", 9)
        pin, output = self.bump("v1.0.8")
        self.assertEqual(pin, f"v1.0.9@{NEW}")
        self.assertIn("v1.0.8 -> v1.0.9", output)

    def test_says_so_when_already_there(self) -> None:
        self.release("v1.0.9", 8)
        pin, output = self.bump("v1.0.9", NEW)
        self.assertEqual(pin, f"v1.0.9@{NEW}")
        self.assertIn("already at v1.0.9", output)

    def test_never_moves_back(self) -> None:
        self.release("v1.0.9", 1)
        self.release("v1.0.8", 9)
        pin, output = self.bump("v1.0.9")
        self.assertEqual(pin, f"v1.0.9@{OLD}")
        self.assertIn("kept v1.0.9", output)

    def test_an_image_pushed_again_recently_is_too_new(self) -> None:
        self.release("v1.0.9", 20, pushed=1)
        self.release("v1.0.8", 30)
        self.assertEqual(self.bump("v1.0.7")[0], f"v1.0.8@{NEW}")

    def test_skips_date_tags_prereleases_and_drafts(self) -> None:
        self.release("v2029.9.24", 90)
        self.release("v3.0.0", 20, prerelease=True)
        self.release("v2.0.0", 20, draft=True)
        self.release("v1.1.0-rc.1", 20)
        self.release("v1.0.8", 9)
        self.assertEqual(self.bump("v1.0.7")[0], f"v1.0.8@{NEW}")

    def test_refuses_a_new_digest_for_the_same_tag(self) -> None:
        self.release("v1.0.9", 8)
        with self.assertRaisesRegex(ValueError, "another digest"):
            self.bump("v1.0.9", OLD)
        self.assertIn(f"v1.0.9@{OLD}", self.path.read_text())

    def test_skips_a_release_without_an_image(self) -> None:
        self.release("v1.0.9", 9)
        self.release("v1.0.8", 10)
        self.hub_errors = {"v1.0.9": 404}
        pin, output = self.bump("v1.0.7")
        self.assertEqual(pin, f"v1.0.8@{NEW}")
        self.assertIn("v1.0.9: released without an image", output)
        # Any other answer says nothing about the release: stop.
        self.hub_errors = {"v1.0.9": 500}
        with self.assertRaises(urllib.error.HTTPError):
            self.bump("v1.0.7")

    def test_one_refused_pin_leaves_every_file_alone(self) -> None:
        bump_pins.PINS = [(f"{name}/Dockerfile", f"example/{name}", name, name)
                          for name in ("good", "bad")]
        self.release("v1.0.9", 8)
        before = {"good": f"example/good:v1.0.8@{OLD}", "bad": f"example/bad:v1.0.9@{OLD}"}
        for name, pin in before.items():
            (self.root / name).mkdir()
            (self.root / name / "Dockerfile").write_text(f"FROM {pin}\n")
        with contextlib.redirect_stdout(io.StringIO()):
            with self.assertRaisesRegex(ValueError, "another digest"):
                bump_pins.bump(self.root, NOW)
            for name, pin in before.items():
                self.assertEqual((self.root / name / "Dockerfile").read_text(), f"FROM {pin}\n")
            # Asked for alone, the good pin still moves.
            bump_pins.bump(self.root, NOW, ["good"])
            with self.assertRaisesRegex(ValueError, "choose from good, bad"):
                bump_pins.bump(self.root, NOW, ["other"])
        self.assertEqual((self.root / "good/Dockerfile").read_text(),
                         f"FROM example/good:v1.0.9@{NEW}\n")

    def test_fails_without_touching_the_file(self) -> None:
        with self.assertRaisesRegex(ValueError, "no stable release"):
            self.bump("v1.0.7")
        self.release("v1.0.8", 9)
        self.digest = "latest"
        with self.assertRaisesRegex(ValueError, "unexpected digest"):
            self.bump("v1.0.7")
        self.assertIn(f"v1.0.7@{OLD}", self.path.read_text())

    def test_repo_pins_are_where_the_script_looks(self) -> None:
        bump_pins.PINS = type(self).real_pins
        for relative, image, _, _ in bump_pins.PINS:
            text = (SCRIPT.parents[1] / relative).read_text()
            with self.subTest(file=relative):
                self.assertRegex(text, rf"{image}:{bump_pins.VERSION}@sha256:[a-f0-9]{{64}}")

    real_pins = bump_pins.PINS


if __name__ == "__main__":
    unittest.main()
