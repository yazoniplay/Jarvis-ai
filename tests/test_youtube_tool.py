"""youtube_upload through exec_tool: one approval per upload, nothing runs unattended, failures are reported."""
import json, os, sys, tempfile, unittest
from unittest.mock import patch

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
os.environ.setdefault("JARVIS_PC_AUDIO", "0")
os.environ.setdefault("GEMINI_API_KEY", "gemini_test")
import server  # noqa: E402
import youtube  # noqa: E402


class YouTubeToolTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.jarvis = os.path.join(self.tmp, "jarvis")
        self.data = os.path.join(self.tmp, "jarvis", "data")
        self.videos = os.path.join(self.tmp, "videos")
        for d in (self.data, self.videos):
            os.makedirs(d)
        self.video = os.path.join(self.videos, "trip.mp4")
        with open(self.video, "wb") as f:
            f.write(b"fake")
        self.patches = [patch.object(server, "ROOT", self.jarvis), patch.object(server, "DATA", self.data)]
        for p in self.patches:
            p.start()

    def tearDown(self):
        for p in self.patches:
            p.stop()

    def call(self, args, confirm=lambda t, a, e: True, unattended=False):
        payload = {"id": "c1", "function": {"name": "youtube_upload", "arguments": json.dumps(args)}}
        ctx = {"confirm": confirm, "unattended": unattended, "open_url": lambda u: None}
        return server.exec_tool(payload, ctx, lambda e: None)

    def args(self, **extra):
        base = {"path": self.video, "title": "Trip", "description": "Day one."}
        base.update(extra)
        return base

    def test_approved_upload_runs_the_studio_steps_with_the_upload_time_limit(self):
        with patch.object(server, "run_computer_task", return_value={"ok": True, "steps_completed": 20}) as run:
            result = self.call(self.args())
        self.assertTrue(result["ok"])
        steps = run.call_args.args[0]
        self.assertEqual(steps[0]["action"], "browser_open")
        self.assertEqual(run.call_args.kwargs["time_limit"], youtube.UPLOAD_TIME_LIMIT_SECONDS)
        self.assertIsNotNone(run.call_args.kwargs["focus_guard"])  # the upload must not type into another app

    def test_each_upload_asks_for_approval_and_the_dialog_names_the_file_and_title(self):
        seen = []

        def confirm(tool, args, emit):
            seen.append(server.describe_action(tool, args))
            return False
        with patch.object(server, "run_computer_task") as run:
            result = self.call(self.args(visibility="public"), confirm=confirm)
        run.assert_not_called()
        self.assertEqual(result, {"error": "User denied the action."})
        self.assertIn(self.video, seen[0])
        self.assertIn("Trip", seen[0])
        self.assertIn("Public", seen[0])

    def test_unattended_runs_never_upload(self):
        with patch.object(server, "run_computer_task") as run:
            result = self.call(self.args(), unattended=True)
        run.assert_not_called()
        self.assertIn("error", result)

    def test_invalid_requests_are_refused_before_asking_for_approval(self):
        asked = []
        with patch.object(server, "run_computer_task") as run:
            result = self.call({"path": self.video, "title": ""}, confirm=lambda *a: asked.append(1) or True)
        self.assertIn("error", result)
        self.assertEqual(asked, [])
        run.assert_not_called()

    def test_failure_before_publish_reports_that_nothing_was_published(self):
        failure = {"ok": False, "failed_step": 2, "failed_action": "browser_click_text", "error": "Could not find Upload videos"}
        with patch.object(server, "run_computer_task", return_value=failure):
            result = self.call(self.args())
        self.assertIn("Nothing was published", result["error"])
        self.assertIn("Could not find Upload videos", result["error"])

    def test_the_approval_text_for_youtube_is_the_normalised_spec(self):
        spec = youtube.validate_upload(self.args(visibility="unlisted"), self.jarvis, self.data)
        text = server.describe_action({"name": "youtube_upload", "description": "x"}, spec)
        self.assertIn("Visibility: Unlisted", text)
        self.assertIn("Made for kids: no", text)


if __name__ == "__main__":
    unittest.main()
