"""Offline tests for the new agent tool registration and input validation."""
import io
import json
import os
import sys
import tempfile
import unittest
from unittest.mock import patch

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
os.environ.setdefault("JARVIS_DATA", tempfile.mkdtemp())
os.environ.setdefault("JARVIS_PC_AUDIO", "0")
import server
import agent_integrations


class AgentToolTests(unittest.TestCase):
    def test_agent_tools_are_registered(self):
        for name in ("computer_task", "tavily_search", "github_read", "github_write"):
            self.assertIn(name, server.TOOLS)
        self.assertIn("desktop_visual_inspect", server.TOOLS["computer_task"]["parameters"]["properties"]["steps"]["items"]["properties"]["action"]["enum"])
        self.assertIn("Gemini", server.TOOLS["computer_task"]["description"])

    def test_mutating_tools_require_approval(self):
        self.assertTrue(server.TOOLS["computer_task"]["confirm"])
        self.assertTrue(server.TOOLS["github_write"]["confirm"])
        self.assertFalse(server.TOOLS["github_read"]["confirm"])
        self.assertFalse(server.TOOLS["tavily_search"]["confirm"])

    def test_gemini_is_the_task_and_vision_provider(self):
        self.assertEqual(server.env("GEMINI_MODEL", "gemini-3.5-flash-lite"), "gemini-3.5-flash-lite")
        self.assertTrue(callable(server.gemini_task_turn))
        self.assertTrue(callable(server.gemini_visual_inspect))

    def test_gemini_request_uses_compat_endpoint_and_bearer_key(self):
        values = {"GEMINI_API_KEY": "gemini-secret-test",
                  "GEMINI_BASE": "https://generativelanguage.googleapis.com/v1beta/openai"}
        with patch.dict(os.environ, values, clear=False), patch.object(
            server.urllib.request, "urlopen", return_value=io.BytesIO(b'{"choices": []}')
        ) as send:
            with server.gemini_request({"messages": []}, timeout=1) as response:
                self.assertIn(b"choices", response.read())
        request = send.call_args.args[0]
        self.assertEqual(request.full_url, values["GEMINI_BASE"] + "/chat/completions")
        self.assertEqual(request.get_header("Authorization"), "Bearer gemini-secret-test")
        self.assertEqual(json.loads(request.data)["model"], "gemini-3.5-flash-lite")

    def test_groq_key_slots_are_loaded_in_order_and_deduplicated(self):
        names = ["GROQ_API_KEY", "GROQ_API_KEY_2", "GROQ_API_KEY_3", "GROQ_API_KEY_4", "GROQ_API_KEY_5"]
        values = dict(zip(names, ["primary", "fallback-a", "fallback-b", "fallback-a", ""]))
        with patch.dict(os.environ, values, clear=False):
            self.assertEqual(server._groq_keys(), ["primary", "fallback-a", "fallback-b"])

    def test_groq_request_fails_over_to_next_key_on_rate_limit(self):
        names = ["GROQ_API_KEY", "GROQ_API_KEY_2"]
        values = dict(zip(names, ["primary-test-key", "fallback-test-key"]))
        original_index = server._GROQ_KEY_INDEX
        seen = []
        def fake_urlopen(request, timeout=60):
            seen.append(request.headers.get("Authorization"))
            if len(seen) == 1:
                raise server.urllib.error.HTTPError("https://api.groq.com", 429, "rate limited", None, None)
            return io.BytesIO(b"success")
        try:
            server._GROQ_KEY_INDEX = 0
            with patch.dict(os.environ, values, clear=False), patch.object(server.urllib.request, "urlopen", side_effect=fake_urlopen):
                with server.groq_request({"model": "test"}, timeout=1) as response:
                    self.assertEqual(response.read(), b"success")
            self.assertEqual(seen, ["Bearer primary-test-key", "Bearer fallback-test-key"])
        finally:
            server._GROQ_KEY_INDEX = original_index

    @unittest.skipUnless(sys.platform.startswith("win"), "app discovery is Windows-only")
    def test_open_app_uses_dynamic_discovery_not_apps_json(self):
        with patch.object(server, "launch_windows_app", return_value={"ok": True, "app_name": "Microsoft Teams"}) as launch:
            result = server.t_app({"name": "Teams"}, {})
        launch.assert_called_once_with("Teams")
        self.assertTrue(result["ok"])

    def test_windows_app_discovery_matches_packaged_apps_and_launches_them(self):
        apps = [{"name": "Microsoft Teams", "kind": "packaged", "target": "MSTeams_123!App"}]
        with patch.object(agent_integrations, "_windows_only"), patch.object(
            agent_integrations, "discover_windows_apps", return_value=apps
        ), patch.object(agent_integrations.os, "startfile", create=True) as startfile:
            result = agent_integrations.launch_windows_app("teams")
        startfile.assert_called_once_with("shell:AppsFolder\\MSTeams_123!App")
        self.assertEqual(result["app_name"], "Microsoft Teams")
        self.assertEqual(result["launch_method"], "packaged")

    def test_groq_429_does_not_create_a_global_cooldown(self):
        names = ["GROQ_API_KEY", "GROQ_API_KEY_2"]
        values = dict(zip(names, ["limited-key-a", "limited-key-b"]))
        original_index = server._GROQ_KEY_INDEX
        calls = []
        def rate_limited(request, timeout=60):
            calls.append(request.headers.get("Authorization"))
            raise server.urllib.error.HTTPError("https://api.groq.com", 429, "rate limited", None, None)
        try:
            server._GROQ_KEY_INDEX = 0
            with patch.dict(os.environ, values, clear=False), patch.object(server.urllib.request, "urlopen", side_effect=rate_limited):
                with self.assertRaisesRegex(RuntimeError, "HTTP 429"):
                    server.groq_request({"model": "test"}, timeout=1)
                self.assertEqual(len(calls), 2)
                with self.assertRaisesRegex(RuntimeError, "HTTP 429"):
                    server.groq_request({"model": "test"}, timeout=1)
                self.assertEqual(len(calls), 4)
        finally:
            server._GROQ_KEY_INDEX = original_index

    def test_browser_opens_in_the_users_default_browser(self):
        url = "https://www.youtube.com/results?search_query=Minecraft"
        with patch.object(agent_integrations, "_windows_only"), patch.object(
            agent_integrations.webbrowser, "open", return_value=True
        ) as open_browser:
            result = agent_integrations.browser_action("open", {"url": url})
        open_browser.assert_called_once_with(url, new=2, autoraise=True)
        self.assertTrue(result["ok"])
        self.assertEqual(result["browser"], "Windows default browser")

    def test_github_requires_owner_repo(self):
        with self.assertRaises(ValueError):
            agent_integrations.github_action("get_repo", "not-a-repository")

    def test_github_rejects_unknown_operation(self):
        with self.assertRaises(ValueError):
            agent_integrations.github_action("run_shell", "owner/repo")

    def test_computer_approval_is_reused_within_one_turn(self):
        approvals = []
        ctx = {"confirm": lambda *args: approvals.append(args) or True, "computer_approved": False}
        call = {"function": {"name": "computer_task",
                             "arguments": '{"steps":[{"action":"desktop_inspect"}]}'}}
        with patch.object(server, "run_computer_task", return_value={"ok": True}):
            server.exec_tool(call, ctx, lambda event: None)
            server.exec_tool(call, ctx, lambda event: None)
        self.assertEqual(len(approvals), 1)
        self.assertTrue(ctx["computer_approved"])

    def test_computer_task_reports_partial_progress(self):
        with patch.object(agent_integrations, "_windows_only"), patch.object(
            agent_integrations, "desktop_action",
            side_effect=[{"ok": True}, RuntimeError("window disappeared")],
        ):
            result = agent_integrations.computer_task([
                {"action": "launch_app", "name": "Teams"},
                {"action": "desktop_click", "x": 20, "y": 30},
            ])
        self.assertFalse(result["ok"])
        self.assertEqual(result["steps_completed"], 1)
        self.assertEqual(result["failed_step"], 2)
        self.assertEqual(result["results"][0]["action"], "launch_app")


if __name__ == "__main__":
    unittest.main()
