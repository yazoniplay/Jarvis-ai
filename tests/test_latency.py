"""Latency: conversational turns skip the planner; timings are recorded without message content."""
import os, sys, tempfile, unittest
from unittest.mock import patch

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
os.environ.setdefault("JARVIS_DATA", tempfile.mkdtemp())
os.environ.setdefault("JARVIS_PC_AUDIO", "0")
os.environ.setdefault("GEMINI_API_KEY", "gemini_test")
import server  # noqa: E402


def fake_groq_stream(text, on_chunk, task_context=""):
    on_chunk("Hi there.")
    return {"content": "Hi there.", "task_context": task_context}


class RunTurnRoutingTests(unittest.TestCase):
    def run_turn_with(self, text):
        events = []
        ctx = {"actions": []}
        with patch.object(server, "gemini_task_turn", return_value="") as planner, \
             patch.object(server, "groq_stream", side_effect=fake_groq_stream):
            server.run_turn(text, events.append, ctx)
        return planner, events

    def test_greeting_never_calls_the_planner(self):
        planner, events = self.run_turn_with("hello")
        planner.assert_not_called()
        self.assertIn({"t": "end"}, events)

    def test_action_request_still_calls_the_planner(self):
        planner, _ = self.run_turn_with("open notepad")
        planner.assert_called_once()

    def test_timings_record_route_and_durations_only(self):
        self.run_turn_with("hello")
        timings = server.last_timings()
        self.assertEqual(timings["route"], "chat")
        self.assertIsNone(timings["planner_ms"])
        self.assertIsInstance(timings["total_ms"], int)
        self.assertNotIn("text", timings)
        self.assertNotIn("message", timings)

    def test_action_request_is_acknowledged_before_the_planner_runs(self):
        events = []
        seen_when_planner_started = []

        def planner(text, emit, ctx):
            seen_when_planner_started.extend(events)
            return ""
        with patch.object(server, "gemini_task_turn", side_effect=planner), \
             patch.object(server, "groq_stream", side_effect=fake_groq_stream):
            server.run_turn("open notepad", events.append, {"actions": []})
        self.assertIn({"t": "ack", "v": "Certainly, one moment."}, seen_when_planner_started)

    def test_greetings_get_no_acknowledgement(self):
        events = []
        self.run_turn_with("hello")
        with patch.object(server, "groq_stream", side_effect=fake_groq_stream):
            server.run_turn("hello", events.append, {"actions": []})
        self.assertFalse([e for e in events if e.get("t") == "ack"])

    def test_planner_route_records_planner_duration(self):
        self.run_turn_with("open notepad")
        timings = server.last_timings()
        self.assertEqual(timings["route"], "planner")
        self.assertIsInstance(timings["planner_ms"], int)


if __name__ == "__main__":
    unittest.main()
