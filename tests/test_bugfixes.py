"""Regression tests for the bug batch: inspect rectangles, snapshot newlines, compaction, action log, chat provider.
Offline and cross-platform: pywinauto and browser objects are faked."""
import io, json, os, sys, tempfile, types, unittest
from unittest.mock import patch

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
os.environ.setdefault("JARVIS_DATA", tempfile.mkdtemp())
os.environ.setdefault("JARVIS_PC_AUDIO", "0")
os.environ.setdefault("GEMINI_API_KEY", "gemini_test")
import agent_integrations  # noqa: E402
import server  # noqa: E402

NO_GROQ = {"GROQ_API_KEY": "", "GROQ_API_KEY_2": "", "GROQ_API_KEY_3": "", "GROQ_API_KEY_4": "", "GROQ_API_KEY_5": ""}


class Rect:
    def __init__(self, left, top, right, bottom):
        self.left, self.top, self.right, self.bottom = left, top, right, bottom


class Control:
    def __init__(self, text, rect, kind="Button"):
        self._text, self._rect = text, rect
        self.element_info = types.SimpleNamespace(control_type=kind)

    def window_text(self):
        return self._text

    def rectangle(self):
        return self._rect

    def is_visible(self):
        return True


class Window:
    def __init__(self, title, controls):
        self._title, self._controls = title, controls

    def window_text(self):
        return self._title

    def is_visible(self):
        return True

    def descendants(self):
        return self._controls


class InspectTests(unittest.TestCase):
    def test_unlabelled_and_invalid_controls_are_skipped_and_each_centre_is_its_own(self):
        controls = [
            Control("", Rect(0, 0, 10, 10)),                    # no label: skipped, no NameError
            Control("Save", Rect(10, 20, 110, 60)),             # centre (60, 40)
            Control("Broken", Rect(50, 50, 40, 40)),            # inverted rectangle: skipped
            Control("Cancel", Rect(200, 200, 300, 260)),        # centre (250, 230), not reused from Save
        ]
        fake_pywinauto = types.SimpleNamespace(Desktop=lambda backend: types.SimpleNamespace(
            windows=lambda: [Window("Notepad", controls)]))
        with patch.dict(sys.modules, {"pywinauto": fake_pywinauto}), \
             patch.object(agent_integrations, "_windows_only"):
            result = agent_integrations.desktop_action("inspect", {})
        found = {c["text"]: c["center"] for c in result["windows"][0]["controls"]}
        self.assertEqual(found, {"Save": {"x": 60, "y": 40}, "Cancel": {"x": 250, "y": 230}})

    def test_a_control_that_raises_is_logged_not_silently_dropped_or_fatal(self):
        class Bad(Control):
            def rectangle(self):
                raise RuntimeError("element went away")
        controls = [Bad("Gone", Rect(0, 0, 1, 1)), Control("Ok", Rect(0, 0, 4, 4))]
        fake_pywinauto = types.SimpleNamespace(Desktop=lambda backend: types.SimpleNamespace(
            windows=lambda: [Window("App", controls)]))
        with patch.dict(sys.modules, {"pywinauto": fake_pywinauto}), patch.object(agent_integrations, "_windows_only"), \
             self.assertLogs("jarvis", level="WARNING") as logs:
            result = agent_integrations.desktop_action("inspect", {})
        self.assertEqual([c["text"] for c in result["windows"][0]["controls"]], ["Ok"])
        self.assertTrue(any("skipped a control" in line for line in logs.output))


class SnapshotTests(unittest.TestCase):
    def test_snapshot_uses_real_newlines_between_lines(self):
        items = [{"type": "Button", "text": "Sign in"}, {"type": "Edit", "text": "Email"}]
        with patch.object(agent_integrations, "_windows_only"), \
             patch.object(agent_integrations, "_browser_window", return_value=(object(), "Chrome")), \
             patch.object(agent_integrations, "_browser_controls", return_value=items):
            result = agent_integrations.browser_action("snapshot", {})
        self.assertEqual(result["text"], "Button: Sign in\nEdit: Email")
        self.assertNotIn("\\n", result["text"])


def history(pairs):
    out = []
    for i in range(pairs):
        out.append({"role": "user", "content": f"question {i}"})
        out.append({"role": "assistant", "content": f"answer {i}"})
    return out


class CompactionTests(unittest.TestCase):
    def setUp(self):
        server.HIST[:] = history(30)           # 60 messages: over the compaction threshold
        server.jsave("summary.json", "")

    def tearDown(self):
        server.HIST.clear()
        server.jsave("summary.json", "")

    def test_summary_is_written_and_old_history_trimmed_with_gemini_only(self):
        reply = json.dumps({"choices": [{"message": {"content": "User asked 30 questions."}}]}).encode()
        with patch.dict(os.environ, NO_GROQ), \
             patch.object(server, "gemini_request", return_value=io.BytesIO(reply)) as gemini, \
             patch.object(server, "groq_request") as groq:
            server.compact()
        groq.assert_not_called()
        self.assertEqual(server.jload("summary.json", ""), "User asked 30 questions.")
        self.assertLess(len(server.HIST), 60)

    def test_summary_uses_the_groq_model_from_settings_when_groq_is_active(self):
        reply = json.dumps({"choices": [{"message": {"content": "Summary."}}]}).encode()
        with patch.dict(os.environ, {"GROQ_API_KEY": "gsk_test_compaction_key"}), \
             patch.object(server, "groq_request", return_value=io.BytesIO(reply)) as groq, \
             patch.object(server, "gemini_request") as gemini:
            server.compact()
        gemini.assert_not_called()
        self.assertEqual(groq.call_args.args[0]["model"], server.get_settings()["model"])
        self.assertNotIn("gemini", groq.call_args.args[0]["model"].lower())
        self.assertEqual(server.jload("summary.json", ""), "Summary.")

    def test_no_provider_means_no_compaction_and_no_error(self):
        with patch.dict(os.environ, {**NO_GROQ, "GEMINI_API_KEY": ""}):
            before = len(server.HIST)
            server.compact()
        self.assertEqual(len(server.HIST), before)


class ChatProviderTests(unittest.TestCase):
    def test_groq_keys_select_groq_then_gemini_then_none(self):
        with patch.dict(os.environ, {**NO_GROQ, "GROQ_API_KEY": "gsk_x", "GEMINI_API_KEY": "g"}):
            self.assertEqual(server.chat_provider(), "groq")
        with patch.dict(os.environ, {**NO_GROQ, "GEMINI_API_KEY": "g"}):
            self.assertEqual(server.chat_provider(), "gemini")
        with patch.dict(os.environ, {**NO_GROQ, "GEMINI_API_KEY": ""}):
            self.assertIsNone(server.chat_provider())

    def test_chat_reply_comes_from_gemini_when_no_groq_key(self):
        chunks = []
        reply = json.dumps({"choices": [{"message": {"content": "Good evening."}}]}).encode()
        with patch.dict(os.environ, NO_GROQ), patch.object(server, "gemini_request", return_value=io.BytesIO(reply)), \
             patch.object(server, "groq_request") as groq:
            result = server.groq_stream("hello", chunks.append, "")
        groq.assert_not_called()
        self.assertEqual(result["content"], "Good evening.")
        self.assertEqual("".join(chunks), "Good evening.")


class ActionLogTests(unittest.TestCase):
    def setUp(self):
        server.HIST.clear()

    def tearDown(self):
        server.HIST.clear()

    def test_turn_history_records_what_ran_without_arguments(self):
        replies = [
            {"choices": [{"message": {"content": None, "tool_calls": [{"id": "g0", "type": "function", "function": {
                "name": "open_url", "arguments": json.dumps({"url": "https://example.com/private?token=abc"})}}]}}]},
            {"choices": [{"message": {"content": "Done."}}]}]
        with patch.object(server, "gemini_request", side_effect=lambda *a, **k: io.BytesIO(json.dumps(replies.pop(0)).encode())), \
             patch.object(server, "groq_stream", return_value={"content": "Opened."}):
            server.run_turn("open example", lambda e: None, {"open_url": lambda u: None, "confirm": lambda *a: True})
        logged = [m["content"] for m in server.HIST if str(m.get("content", "")).startswith("[Action log]")]
        self.assertEqual(logged, ["[Action log] open_url: ok"])
        self.assertNotIn("example.com", logged[0])

    def test_failures_are_logged_and_secrets_in_errors_are_redacted(self):
        ctx = {"actions": []}
        server.record_action(ctx, "tavily_search", {"error": "bad key tvly-abcdefgh1234"})
        self.assertEqual(ctx["actions"], ["tavily_search: failed (bad key [redacted])"])


if __name__ == "__main__":
    unittest.main()
