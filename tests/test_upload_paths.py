"""Upload path rules: secret files, credential folders and JARVIS's own folder are refused. Cross-platform."""
import json, os, sys, tempfile, unittest
from unittest.mock import patch

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
os.environ.setdefault("JARVIS_DATA", tempfile.mkdtemp())
os.environ.setdefault("JARVIS_PC_AUDIO", "0")
import safety  # noqa: E402
import server  # noqa: E402

REPO = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))


class UploadPathTests(unittest.TestCase):
    def setUp(self):
        self.work = tempfile.mkdtemp()
        self.data = os.path.join(self.work, "jarvis-data")
        os.makedirs(self.data)

    def make(self, *parts, text="x"):
        path = os.path.join(self.work, *parts)
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, "w", encoding="utf8") as handle:
            handle.write(text)
        return path

    def check(self, path):
        return safety.check_upload_path(path, REPO, self.data)

    def test_ordinary_file_is_allowed(self):
        path = self.make("Videos", "clip.mp4")
        self.assertEqual(os.path.normcase(self.check(path)), os.path.normcase(os.path.realpath(path)))

    def test_secret_file_names_are_refused(self):
        for name in (".env", ".env.local", "id_rsa", "id_ed25519", "server.pem", "deploy.key",
                     "vault.kdbx", "passwords.txt", "my-password-notes.txt"):
            with self.subTest(name=name):
                with self.assertRaisesRegex(ValueError, "secret or credential"):
                    self.check(self.make("Docs", name))

    def test_credential_folders_are_refused(self):
        for folder in (".ssh", ".aws", ".gnupg"):
            with self.subTest(folder=folder):
                with self.assertRaisesRegex(ValueError, "never uploaded"):
                    self.check(self.make(folder, "config"))

    def test_jarvis_folder_and_data_are_refused(self):
        data_file = os.path.join(self.data, "memory.json")
        with open(data_file, "w") as handle:
            handle.write("[]")
        with self.assertRaisesRegex(ValueError, "JARVIS's own folder"):
            self.check(data_file)
        with self.assertRaisesRegex(ValueError, "JARVIS's own folder"):
            safety.check_upload_path(os.path.join(REPO, "ui.html"), REPO, self.data)

    def test_symlink_cannot_hide_a_secret_file(self):
        secret = self.make("Docs", ".env", text="KEY=1")
        link = os.path.join(self.work, "innocent.mp4")
        try:
            os.symlink(secret, link)
        except (OSError, NotImplementedError):
            self.skipTest("symlinks are not available here")
        with self.assertRaises(ValueError):
            self.check(link)

    def test_missing_file_and_empty_path_fail_clearly(self):
        with self.assertRaises(FileNotFoundError):
            self.check(os.path.join(self.work, "nope.mp4"))
        with self.assertRaisesRegex(ValueError, "needs a file path"):
            self.check("   ")

    def test_plan_with_blocked_upload_is_refused_before_approval(self):
        secret = self.make("Docs", ".env")
        approvals = []
        ctx = {"confirm": lambda *a: approvals.append(a) or True}
        call = {"function": {"name": "computer_task",
                             "arguments": json.dumps({"steps": [{"action": "browser_upload", "path": secret}]})}}
        with patch.object(server, "run_computer_task") as run:
            result = server.exec_tool(call, ctx, lambda e: None)
        self.assertEqual(approvals, [])
        run.assert_not_called()
        self.assertIn("secret or credential", result["error"])

    def test_approved_upload_shows_the_resolved_path(self):
        clip = self.make("Videos", "clip.mp4")
        args = server._validate_computer_task({"steps": [{"action": "browser_upload", "path": clip}]})
        self.assertTrue(args["steps"][0]["path"].endswith("clip.mp4"))
        self.assertIn("clip.mp4", server.describe_action(server.TOOLS["computer_task"], args))


if __name__ == "__main__":
    unittest.main()
