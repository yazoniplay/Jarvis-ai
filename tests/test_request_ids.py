"""Each chat turn logs under one request ID, so a turn's lines can be grepped together."""
import contextlib, io, os, sys, tempfile, unittest
from unittest.mock import patch

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
os.environ.setdefault("JARVIS_DATA", tempfile.mkdtemp())
os.environ.setdefault("JARVIS_PC_AUDIO", "0")
import server  # noqa: E402


class RequestIdTests(unittest.TestCase):
    def test_log_lines_carry_the_current_request_id(self):
        server.set_request_id("abc12345")
        try:
            out = io.StringIO()
            with contextlib.redirect_stdout(out):
                server.log("step one")
        finally:
            server.set_request_id(None)
        self.assertIn("[abc12345] step one", out.getvalue())

    def test_log_lines_have_no_id_outside_a_turn(self):
        server.set_request_id(None)
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            server.log("idle")
        self.assertNotIn("[", out.getvalue().split("idle")[0])

    def test_each_turn_gets_its_own_id(self):
        seen = []
        with patch.object(server, "gemini_task_turn", return_value=""), \
             patch.object(server, "groq_stream", side_effect=lambda t, cb, c="": (seen.append(server.get_request_id()) or {"content": "ok"})):
            server.run_turn("hello", lambda e: None, {"actions": []})
            server.run_turn("hi", lambda e: None, {"actions": []})
        self.assertEqual(len(seen), 2)
        self.assertTrue(seen[0] and seen[1])
        self.assertNotEqual(seen[0], seen[1])
        self.assertIsNone(server.get_request_id())


if __name__ == "__main__":
    unittest.main()
