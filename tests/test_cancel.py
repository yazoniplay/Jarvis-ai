"""Kill switch: Stop cancels tasks, streams and pending approvals; desktop input keeps the failsafe. Cross-platform."""
import io, json, os, sys, tempfile, threading, unittest
from types import SimpleNamespace
from unittest.mock import patch

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
os.environ.setdefault("JARVIS_DATA", tempfile.mkdtemp())
os.environ.setdefault("JARVIS_PC_AUDIO", "0")
os.environ.setdefault("GEMINI_API_KEY", "gemini_test")
import agent_integrations  # noqa: E402
import server  # noqa: E402


def gemini_reply(content=None, tools=()):
    message = {"role": "assistant", "content": content}
    if tools:
        message["tool_calls"] = [{"id": f"g{i}", "type": "function",
                                  "function": {"name": n, "arguments": json.dumps(a)}} for i, (n, a) in enumerate(tools)]
    return io.BytesIO(json.dumps({"choices": [{"message": message}]}).encode())


class ComputerTaskCancelTests(unittest.TestCase):
    def setUp(self):
        self.patches = [patch.object(agent_integrations, "_windows_only")]
        for p in self.patches:
            p.start()

    def tearDown(self):
        for p in self.patches:
            p.stop()

    def test_cancel_before_start_runs_no_steps(self):
        cancel = threading.Event(); cancel.set()
        with patch.object(agent_integrations, "desktop_action") as action:
            result = agent_integrations.computer_task([{"action": "desktop_click", "x": 1, "y": 1}], cancel=cancel)
        action.assert_not_called()
        self.assertTrue(result["cancelled"])
        self.assertFalse(result["ok"])

    def test_cancel_during_task_stops_before_the_next_step(self):
        cancel = threading.Event()

        def first_step_then_stop(*args):
            cancel.set()
            return {"ok": True}

        with patch.object(agent_integrations, "desktop_action", side_effect=first_step_then_stop) as action:
            result = agent_integrations.computer_task(
                [{"action": "desktop_click", "x": 1, "y": 1}, {"action": "desktop_click", "x": 2, "y": 2}], cancel=cancel)
        self.assertEqual(action.call_count, 1)
        self.assertEqual(result["steps_completed"], 1)
        self.assertTrue(result["cancelled"])

    def test_task_stops_when_the_time_limit_has_passed(self):
        with patch.object(agent_integrations, "desktop_action") as action:
            result = agent_integrations.computer_task([{"action": "desktop_click", "x": 1, "y": 1}], time_limit=-1)
        action.assert_not_called()
        self.assertTrue(result["timed_out"])

    def test_default_time_limit_is_two_minutes(self):
        self.assertEqual(agent_integrations.TASK_TIME_LIMIT_SECONDS, 120)


class DesktopInputSafetyTests(unittest.TestCase):
    def test_failsafe_is_on_and_pause_is_at_least_a_tenth_of_a_second(self):
        fake = SimpleNamespace(FAILSAFE=False, PAUSE=0.0)
        with patch.dict(sys.modules, {"pyautogui": fake}):
            module = agent_integrations.desktop_input()
        self.assertTrue(module.FAILSAFE)
        self.assertGreaterEqual(module.PAUSE, 0.1)

    def test_every_desktop_path_uses_the_guarded_loader(self):
        with open(os.path.join(os.path.dirname(__file__), "..", "agent_integrations.py"), encoding="utf8") as handle:
            source = handle.read()
        self.assertEqual(source.count("import pyautogui"), 1)  # only inside desktop_input()


class StopTests(unittest.TestCase):
    def setUp(self):
        server.CANCEL.clear()
        server.PENDING.clear()

    def tearDown(self):
        server.CANCEL.clear()
        server.PENDING.clear()
        server.HIST.clear()

    def test_cancel_all_refuses_every_pending_approval_and_stops_the_turn(self):
        pending = {"ev": threading.Event(), "ok": True}
        server.PENDING["abc"] = pending
        with patch.object(server, "stop_local_audio"):
            server.cancel_all()
        self.assertTrue(pending["ev"].is_set())
        self.assertFalse(pending["ok"])
        self.assertTrue(server.CANCEL.is_set())

    def test_tools_do_not_start_once_stop_was_pressed(self):
        server.CANCEL.set()
        result = server.exec_tool({"id": "1", "type": "function",
                                   "function": {"name": "open_url", "arguments": '{"url": "https://example.com"}'}},
                                  {"open_url": lambda u: None}, lambda e: None)
        self.assertEqual(result, {"error": "Cancelled by the user."})

    def test_stop_during_planning_ends_the_turn_without_calling_chat(self):
        events = []

        def gemini(*args, **kwargs):
            server.CANCEL.set()
            return gemini_reply(tools=[("open_url", {"url": "https://example.com"})])

        with patch.object(server, "gemini_request", side_effect=gemini), \
             patch.object(server, "groq_stream") as chat:
            server.run_turn("open example.com in the browser", events.append, {"confirm": lambda *a: True})
        chat.assert_not_called()
        self.assertTrue(any(e.get("v") == "Stopped." for e in events if e.get("t") == "text"))

    def test_new_turn_clears_an_old_stop(self):
        server.CANCEL.set()
        with patch.object(server, "gemini_request", side_effect=lambda *a, **k: gemini_reply(content="ok")), \
             patch.object(server, "groq_stream", return_value={"content": "Hello."}) as chat:
            server.run_turn("hello", lambda e: None, {})
        chat.assert_called_once()
        self.assertFalse(server.CANCEL.is_set())


if __name__ == "__main__":
    unittest.main()
