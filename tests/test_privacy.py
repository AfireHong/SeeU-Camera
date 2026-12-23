"""Check the release guard with generated values and isolated local commits."""

import os
import shutil
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from scripts import check_privacy as guard


class PrivacyTests(unittest.TestCase):
    def test_examples_and_template_fields(self):
        for text in (
            "http://127.0.0.1:8890",
            "0.0.0.0",
            "camera.local",
            "XXXXX-XXXXX",
            "Authorization: Bearer <token>",
            "Authorization: Bearer " + "$" + "{token}",
            "demo@example.org",
            "contributors@seeu.invalid",
            "1+demo@users.noreply.github.com",
            "lucide-static@1.94.0",
        ):
            self.assertEqual(guard.findings(text), [], text)

    def test_identifiers_and_credentials(self):
        for value, reason in [
            ("http://" + ".".join(["192", "168", "1", "123"]), "private IPv4"),
            (".".join(["172", "31", "1", "2"]), "private IPv4"),
            (".".join(["10", "1", "2", "3"]), "private IPv4"),
            ("/" + "Users" + "/sample/config", "home directory"),
            ("C:" + "\\Users\\" + "demo", "home directory"),
            ("demo" + "@" + "private.test", "email"),
            ("A" * 5 + "-" + "B" * 5, "pairing code"),
            ("seeu_session=" + "x" * 43, "credential"),
            ("Bearer " + "x" * 43, "credential"),
            ("-----BEGIN " + "PRIVATE KEY-----", "credential"),
        ]:
            self.assertIn(reason, guard.findings(value))

    def test_binary_review(self):
        path = "seeu/sample.jpg"
        self.assertEqual(guard.check_file(path, (guard.ROOT / path).read_bytes()), [])
        self.assertEqual(guard.check_file(path, b"modified"), ["review changed asset"])
        self.assertEqual(guard.check_file("frame.dat", b"\0"), ["unreviewed binary"])
        self.assertEqual(guard.check_file("frame.dat", b"\xff"), ["unreviewed binary"])

    @unittest.skipUnless(shutil.which("git"), "requires Git")
    def test_index_catches_hidden_and_forced_additions(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            shutil.copyfile(guard.ROOT / ".gitignore", root / ".gitignore")
            with patch.object(guard, "ROOT", root):
                guard.git("init", "-q")
                guard.git("add", ".gitignore")
                for name in (
                    "SeeU-42.jpg",
                    "SeeU-42.mp4",
                    "SeeU-day.csv",
                    "SeeU-pairing.pdf",
                    "activity.sqlite-wal",
                    "names.json",
                    ".env.local",
                    "secrets.yaml",
                ):
                    with self.subTest(name=name):
                        self.assertEqual(guard.git("check-ignore", name).decode().strip(), name)
                secret = "seeu_session=" + "x" * 43
                (root / "note.md").write_text(secret)
                (root / "events.csv").write_text("synthetic")
                guard.git("add", "-f", "events.csv", "note.md")
                (root / "note.md").write_text("working tree is now clean")
                count, issues = guard.scan()
                self.assertEqual(count, 3)
                self.assertIn("note.md — credential", issues)
                self.assertIn("events.csv — matches .gitignore", issues)
                self.assertNotIn(secret, str(issues))
                private = "demo" + "@" + "private.test"
                with patch.dict(
                    os.environ,
                    {
                        "GIT_AUTHOR_NAME": "Demo",
                        "GIT_AUTHOR_EMAIL": private,
                        "GIT_COMMITTER_NAME": "Demo",
                        "GIT_COMMITTER_EMAIL": private,
                    },
                ):
                    _, issues = guard.scan(identity=True)
                    self.assertIn("GIT_AUTHOR_IDENT — check the commit email", issues)
                    self.assertIn("GIT_COMMITTER_IDENT — check the commit email", issues)
                    self.assertNotIn(private, str(issues))
