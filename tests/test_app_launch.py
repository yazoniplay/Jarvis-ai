"""App launching: no keystroke fallback, approval unless an exact installed-app match, explicit paths need approval.
Cross-platform: discovery and os.startfile are mocked."""
import json, os, sys, tempfile, unittest
from unittest.mock import MagicMock, patch

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
os.environ.setdefault("JARVIS_DATA", tempfile.mkdtemp())
os.environ.setdefault("JARVIS_PC_AUDIO", "0")
import agent_integrations  # noqa: E402
import server  # noqa: E402

APPS = [
    {"name": "Discord", "kind": "shortcut", "target": "C:/ProgramData/Discord.lnk"},
    {"name": "Microsoft Teams", "kind": "packaged", "target": "MSTeams_8wekyb3d8bbwe!MSTeams"},
    {"name": "Spotify", "kind": "shortcut", "target": "C:/Users/me/Spotify.lnk"},
]


def call(name, args):
    return {"id": "c1", "type": "function", "function": {"name": name, "arguments": json.dumps(args)}}


class LaunchTests(unittest.TestCase):
    def setUp(self):
        self.patches = [
            patch.object(agent_integrations, "_windows_only"),
            patch.object(agent_integrations, "discover_windows_apps", return_value=APPS),
            patch.object(agent_integrations.os, "startfile", create=True),
        ]
        for p in self.patches:
            p.start()
        self.startfile = agent_integrations.os.startfile

    def tearDown(self):
        for p in self.patches:
            p.stop()

    def test_unknown_app_launches_nothing_and_suggests_close_names(self):
        result = agent_integrations.launch_windows_app("Dicsord")
        self.startfile.assert_not_called()
        self.assertFalse(result["ok"])
        self.assertIn("Discord", result["close_matches"])
        self.assertIn("Nothing was launched", result["note"])

    def test_keystroke_fallback_is_gone(self):
        fake_pyautogui = MagicMock()
        with patch.dict(sys.modules, {"pyautogui": fake_pyautogui}):
            agent_integrations.launch_windows_app("Some Unknown App")
        fake_pyautogui.press.assert_not_called()
        fake_pyautogui.write.assert_not_called()

    def test_exact_match_launches_the_discovered_target(self):
        result = agent_integrations.launch_windows_app("discord")
        self.startfile.assert_called_once_with("C:/ProgramData/Discord.lnk")
        self.assertTrue(result["ok"])

    def test_exact_match_lookup_is_strict(self):
        self.assertEqual(agent_integrations.exact_app_match("Discord")["name"], "Discord")
        self.assertIsNone(agent_integrations.exact_app_match("Disc"))
        self.assertIsNone(agent_integrations.exact_app_match("Teams"))

    def test_explicit_path_must_exist(self):
        result = agent_integrations.launch_explicit_path(os.path.join(tempfile.gettempdir(), "no-such-file.exe"))
        self.assertFalse(result["ok"])
        self.startfile.assert_not_called()


class OpenAppApprovalTests(unittest.TestCase):
    def setUp(self):
        self.stack = [
            patch.object(agent_integrations, "_windows_only"),
            patch.object(agent_integrations, "discover_windows_apps", return_value=APPS),
            patch.object(agent_integrations.os, "startfile", create=True),
            patch.object(server.sys, "platform", "win32"),
        ]
        for p in self.stack:
            p.start()

    def tearDown(self):
        for p in self.stack:
            p.stop()

    def run_open(self, name, approve):
        asked = []
        ctx = {"confirm": lambda *a: asked.append(a) or approve}
        with patch.object(server, "launch_windows_app", return_value={"ok": True}) as launch, \
             patch.object(server, "launch_explicit_path", return_value={"ok": True}) as explicit:
            result = server.exec_tool(call("open_app", {"name": name}), ctx, lambda e: None)
        return asked, result, launch, explicit

    def test_exact_installed_app_opens_without_a_prompt(self):
        asked, result, launch, _ = self.run_open("Discord", approve=False)
        self.assertEqual(asked, [])
        launch.assert_called_once_with("Discord")
        self.assertTrue(result["ok"])

    def test_partial_name_needs_approval_and_is_not_run_when_refused(self):
        asked, result, launch, _ = self.run_open("Spot", approve=False)
        self.assertEqual(len(asked), 1)
        launch.assert_not_called()
        self.assertEqual(result, {"error": "User denied the action."})

    def test_explicit_path_needs_approval_showing_the_full_path(self):
        path = os.path.join(tempfile.gettempdir(), "tool.exe")
        asked, _, _, explicit = self.run_open(path, approve=True)
        self.assertEqual(len(asked), 1)
        self.assertIn(path, asked[0][1]["name"])
        explicit.assert_called_once_with(path)

    def test_explicit_path_refused_is_not_launched(self):
        path = os.path.join(tempfile.gettempdir(), "tool.exe")
        _, _, _, explicit = self.run_open(path, approve=False)
        explicit.assert_not_called()

    def test_unattended_run_cannot_open_non_exact_apps(self):
        with patch.object(server, "launch_windows_app") as launch:
            result = server.exec_tool(call("open_app", {"name": "Spot"}), {"confirm": lambda *a: True, "unattended": True},
                                      lambda e: None)
        launch.assert_not_called()
        self.assertIn("needs a person", result["error"])


if __name__ == "__main__":
    unittest.main()
