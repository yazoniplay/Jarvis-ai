"""Offline tests for redaction, rate limiting, token rotation and network defaults. No network, any OS."""
import io, os, sys, tempfile, unittest
from unittest.mock import patch

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
os.environ.setdefault("JARVIS_DATA", tempfile.mkdtemp())
os.environ.setdefault("JARVIS_PC_AUDIO", "0")
import safety  # noqa: E402
import server  # noqa: E402

ROOT = os.path.join(os.path.dirname(__file__), "..")


class RedactionTests(unittest.TestCase):
    def test_known_credential_formats_are_masked(self):
        text = ("groq gsk_abcdefghijklmnop gemini AIzaSyA1234567890abcdefghijklmn "
                "tavily tvly-abcdefgh1234 github ghp_abcdefghijklmnopqrstuvwxyz0123 "
                "pat github_pat_abcdefghijklmnopqrstuvwxyz0123 auth Bearer abcdefghijklmnop")
        out = safety.redact(text)
        for secret in ("gsk_abcdefghijklmnop", "AIzaSyA1234567890", "tvly-abcdefgh1234",
                       "ghp_abcdefghijklmnop", "github_pat_abcdefghij", "abcdefghijklmnop"):
            self.assertNotIn(secret, out)
        self.assertIn("[redacted]", out)

    def test_exact_secret_values_are_masked(self):
        self.assertEqual(safety.redact("token is hunter2-secret ok", ["hunter2-secret"]), "token is [redacted] ok")

    def test_short_values_are_not_masked(self):
        self.assertEqual(safety.redact("a b c", ["a"]), "a b c")

    def test_log_line_never_contains_configured_keys(self):
        buf = io.StringIO()
        with patch.dict(os.environ, {"GROQ_API_KEY": "gsk_livekeyvalue123"}), patch("sys.stdout", buf):
            server.log("request failed with key gsk_livekeyvalue123")
        self.assertNotIn("gsk_livekeyvalue123", buf.getvalue())
        self.assertIn("[redacted]", buf.getvalue())


class RateLimitTests(unittest.TestCase):
    def test_limit_is_enforced_inside_window_and_resets_after(self):
        limiter = safety.RateLimiter(limit=2, window=60)
        self.assertTrue(limiter.allow(now=0))
        self.assertTrue(limiter.allow(now=1))
        self.assertFalse(limiter.allow(now=2))
        self.assertTrue(limiter.allow(now=61.5))

    def test_server_buckets_are_stricter_for_chat_and_confirm(self):
        self.assertLess(server.CHAT_RATE.limit, server.TTS_RATE.limit)
        self.assertLessEqual(server.CONFIRM_RATE.limit, 10)


class TokenTests(unittest.TestCase):
    def test_rotate_token_replaces_the_stored_token(self):
        folder = tempfile.mkdtemp()
        path = os.path.join(folder, "token.txt")
        with open(path, "w") as handle:
            handle.write("old-token")
        new = safety.rotate_token(path)
        with open(path) as handle:
            self.assertEqual(handle.read(), new)
        self.assertNotEqual(new, "old-token")
        self.assertGreaterEqual(len(new), 20)


class NetworkDefaultTests(unittest.TestCase):
    def test_server_listens_on_localhost_by_default(self):
        self.assertEqual(server.DEFAULT_HOST, "127.0.0.1")
        with patch.dict(os.environ, {}, clear=False):
            os.environ.pop("JARVIS_HOST", None)
            self.assertEqual(server.env("JARVIS_HOST", server.DEFAULT_HOST), "127.0.0.1")

    def test_env_example_defaults_to_localhost_and_blank_voice_id(self):
        with open(os.path.join(ROOT, ".env.example"), encoding="utf8") as handle:
            lines = {k.strip(): v.strip() for k, _, v in (line.partition("=") for line in handle
                                                           if "=" in line and not line.startswith("#"))}
        self.assertEqual(lines["JARVIS_HOST"], "127.0.0.1")
        self.assertEqual(lines["FISH_AUDIO_VOICE_MODEL_ID"], "")


if __name__ == "__main__":
    unittest.main()
