"""YouTube upload through the user's own browser: validation, approval text, step plan and failure reporting."""
import json, os, sys, tempfile, unittest
from unittest.mock import patch

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
import youtube  # noqa: E402


class ValidateTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.jarvis = os.path.join(self.tmp, "jarvis")
        self.data = os.path.join(self.jarvis, "data")
        self.videos = os.path.join(self.tmp, "videos")
        for d in (self.data, self.videos):
            os.makedirs(d)
        self.video = os.path.join(self.videos, "trip.mp4")
        with open(self.video, "wb") as f:
            f.write(b"fake video bytes")

    def validate(self, **overrides):
        args = {"path": self.video, "title": "Trip to Lisbon", "description": "Day one."}
        args.update(overrides)
        return youtube.validate_upload(args, self.jarvis, self.data)

    def test_valid_request_defaults_to_private_and_not_for_kids(self):
        spec = self.validate()
        self.assertEqual(spec["visibility"], "private")
        self.assertFalse(spec["made_for_kids"])
        self.assertEqual(spec["title"], "Trip to Lisbon")
        self.assertEqual(spec["path"], os.path.realpath(self.video))

    def test_missing_file_is_refused(self):
        with self.assertRaises(FileNotFoundError):
            self.validate(path=os.path.join(self.videos, "nope.mp4"))

    def test_non_video_files_are_refused(self):
        notes = os.path.join(self.videos, "notes.txt")
        with open(notes, "w") as f:
            f.write("x")
        with self.assertRaisesRegex(ValueError, "video"):
            self.validate(path=notes)

    def test_secret_and_jarvis_paths_are_refused(self):
        secret = os.path.join(self.videos, "password_clip.mp4")
        with open(secret, "wb") as f:
            f.write(b"x")
        with self.assertRaisesRegex(ValueError, "secret"):
            self.validate(path=secret)
        inside = os.path.join(self.data, "clip.mp4")
        with open(inside, "wb") as f:
            f.write(b"x")
        with self.assertRaisesRegex(ValueError, "JARVIS"):
            self.validate(path=inside)

    def test_title_is_required_and_limited(self):
        with self.assertRaises(ValueError):
            self.validate(title="   ")
        with self.assertRaises(ValueError):
            self.validate(title="x" * (youtube.MAX_TITLE_CHARS + 1))
        with self.assertRaises(ValueError):
            self.validate(title="line one\nline two")

    def test_made_for_kids_is_refused_until_it_can_be_set_reliably(self):
        with self.assertRaisesRegex(ValueError, "not supported yet"):
            self.validate(made_for_kids=True)
        self.assertFalse(self.validate(made_for_kids=False)["made_for_kids"])

    def test_description_is_limited(self):
        with self.assertRaises(ValueError):
            self.validate(description="x" * (youtube.MAX_DESCRIPTION_CHARS + 1))

    def test_unknown_visibility_is_refused(self):
        with self.assertRaises(ValueError):
            self.validate(visibility="friends")
        self.assertEqual(self.validate(visibility="Unlisted")["visibility"], "unlisted")


class ApprovalTextTests(unittest.TestCase):
    def test_approval_shows_file_title_visibility_and_kids_answer(self):
        spec = {"path": "C:\\Users\\me\\Videos\\trip.mp4", "title": "Trip", "description": "Hello",
                "visibility": "public", "made_for_kids": False}
        text = youtube.describe_upload(spec)
        for part in ("C:\\Users\\me\\Videos\\trip.mp4", "Trip", "Public", "Made for kids: no"):
            self.assertIn(part, text)
        self.assertIn("Upload to YouTube", text)


class StepPlanTests(unittest.TestCase):
    def spec(self, visibility="private", kids=False):
        return {"path": "/videos/trip.mp4", "title": "Trip", "description": "Hello",
                "visibility": visibility, "made_for_kids": kids}

    def test_plan_opens_studio_then_selects_the_file_and_fills_details(self):
        steps = youtube.upload_steps(self.spec())
        self.assertEqual(steps[0], {"action": "browser_open", "url": youtube.STUDIO_URL})
        actions = [s["action"] for s in steps]
        self.assertLess(actions.index("browser_click_text"), actions.index("browser_upload"))
        upload = next(s for s in steps if s["action"] == "browser_upload")
        self.assertEqual(upload["path"], "/videos/trip.mp4")
        titles = [s for s in steps if s["action"] == "browser_fill"]
        self.assertEqual(titles[0]["value"], "Trip")
        self.assertEqual(titles[1]["value"], "Hello")

    def test_publish_is_the_last_step_and_follows_the_visibility_choice(self):
        steps = youtube.upload_steps(self.spec(visibility="public"))
        self.assertEqual(steps[-1]["action"], "browser_click_text")
        self.assertEqual(steps[-1]["text"], "Publish")
        visibility = next(st for st in steps if st.get("name") == "Public")
        self.assertEqual(visibility["action"], "browser_click_role")
        self.assertEqual(visibility["role"], "RadioButton")
        self.assertLess(steps.index(visibility), len(steps) - 1)
        private = youtube.upload_steps(self.spec(visibility="private"))
        self.assertEqual(private[-1]["text"], "Save")

    def test_made_for_kids_answer_is_set_explicitly(self):
        steps = youtube.upload_steps(self.spec(kids=False))
        self.assertIn("not made for kids", [s.get("text", "") for s in steps])

    def test_steps_use_only_known_browser_actions(self):
        known = {"browser_open", "browser_wait", "browser_click_text", "browser_click_role",
                 "browser_fill", "browser_upload"}
        for step in youtube.upload_steps(self.spec()):
            self.assertIn(step["action"], known)


class FailureReportTests(unittest.TestCase):
    def test_failure_before_publish_says_nothing_was_published(self):
        steps = youtube.upload_steps({"path": "/v/a.mp4", "title": "T", "description": "",
                                      "visibility": "private", "made_for_kids": False})
        result = {"ok": False, "failed_step": 2, "failed_action": "browser_click_text", "error": "not found"}
        message = youtube.failure_message(result, steps)
        self.assertIn("Nothing was published", message)
        self.assertIn("not found", message)

    def test_failure_at_publish_asks_the_user_to_check_studio(self):
        steps = youtube.upload_steps({"path": "/v/a.mp4", "title": "T", "description": "",
                                      "visibility": "private", "made_for_kids": False})
        # computer_task numbers failed_step from 1, so the final step is len(steps).
        result = {"ok": False, "failed_step": len(steps), "failed_action": "browser_click_text", "error": "disabled"}
        self.assertIn("Check YouTube Studio", youtube.failure_message(result, steps))
        self.assertNotIn("Nothing was published", youtube.failure_message(result, steps))

    def test_failure_message_names_the_step_number_counted_from_one(self):
        steps = youtube.upload_steps({"path": "/v/a.mp4", "title": "T", "description": "",
                                      "visibility": "private", "made_for_kids": False})
        result = {"ok": False, "failed_step": 1, "failed_action": "browser_open", "error": "no browser"}
        self.assertIn("step 1 (browser_open)", youtube.failure_message(result, steps))


if __name__ == "__main__":
    unittest.main()
