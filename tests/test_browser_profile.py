"""Optional dedicated Chrome profile for JARVIS: name validation, Chrome lookup, and no fallback."""
import os, sys, tempfile, unittest
from unittest.mock import patch

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
import browser_profile  # noqa: E402
import agent_integrations  # noqa: E402


class ProfileNameTests(unittest.TestCase):
    def test_ordinary_profile_names_are_accepted(self):
        for name in ("Profile 2", "JARVIS", "Default", "jarvis-ai_1", "Work (test)"):
            with self.subTest(name=name):
                self.assertEqual(browser_profile.validate_profile_name(name), name)

    def test_paths_and_shell_characters_are_refused(self):
        for name in ("", "   ", "../Default", "C:\\Users", "a;b", "a&b", "x" * 65, ".hidden", "a/b", "a\\b", "a\nb"):
            with self.subTest(name=name), self.assertRaises(ValueError):
                browser_profile.validate_profile_name(name)


class ChromeLookupTests(unittest.TestCase):
    def test_finds_chrome_in_the_first_existing_standard_location(self):
        env = {"ProgramFiles": "C:\\PF", "ProgramFiles(x86)": "C:\\PF86", "LOCALAPPDATA": "C:\\Local"}
        present = {"C:\\PF86\\Google\\Chrome\\Application\\chrome.exe"}
        found = browser_profile.find_chrome(env, exists=lambda p: p in present)
        self.assertEqual(found, "C:\\PF86\\Google\\Chrome\\Application\\chrome.exe")

    def test_returns_none_when_chrome_is_missing(self):
        self.assertIsNone(browser_profile.find_chrome({}, exists=lambda p: False))


class OpenWithProfileTests(unittest.TestCase):
    def test_opens_the_url_in_the_named_profile_without_a_shell(self):
        calls = []
        browser_profile.open_with_profile("https://studio.youtube.com/", "Profile 2",
                                          chrome_path="C:\\chrome.exe",
                                          popen=lambda args, **kw: calls.append((args, kw)))
        args, kwargs = calls[0]
        self.assertEqual(args, ["C:\\chrome.exe", "--profile-directory=Profile 2", "--new-window",
                                "https://studio.youtube.com/"])
        self.assertFalse(kwargs.get("shell", False))

    def test_refuses_when_chrome_is_missing_instead_of_using_the_default_browser(self):
        calls = []
        with patch.object(browser_profile, "find_chrome", return_value=None):
            with self.assertRaisesRegex(RuntimeError, "Chrome was not found"):
                browser_profile.open_with_profile("https://example.com/", "JARVIS",
                                                  popen=lambda args, **kw: calls.append(args))
        self.assertEqual(calls, [])

    def test_only_http_and_https_are_opened(self):
        with self.assertRaises(ValueError):
            browser_profile.open_with_profile("file:///C:/secret.txt", "JARVIS", chrome_path="C:\\chrome.exe",
                                              popen=lambda *a, **k: None)


class BrowserActionOpenTests(unittest.TestCase):
    def test_open_uses_the_profile_when_the_setting_is_present(self):
        with patch.dict(os.environ, {"JARVIS_BROWSER_PROFILE": "JARVIS"}), \
             patch.object(agent_integrations, "_windows_only"), \
             patch.object(browser_profile, "open_with_profile", return_value="C:\\chrome.exe") as opener, \
             patch.object(agent_integrations.webbrowser, "open") as default_browser, \
             patch.object(agent_integrations.time, "sleep"):
            result = agent_integrations.browser_action("open", {"url": "https://studio.youtube.com/"})
        opener.assert_called_once_with("https://studio.youtube.com/", "JARVIS")
        default_browser.assert_not_called()
        self.assertTrue(result["ok"])
        self.assertIn("JARVIS", result["browser"])

    def test_open_keeps_the_default_browser_when_the_setting_is_absent(self):
        env = {k: v for k, v in os.environ.items() if k != "JARVIS_BROWSER_PROFILE"}
        with patch.dict(os.environ, env, clear=True), \
             patch.object(agent_integrations, "_windows_only"), \
             patch.object(browser_profile, "open_with_profile") as opener, \
             patch.object(agent_integrations.webbrowser, "open", return_value=True) as default_browser, \
             patch.object(agent_integrations.time, "sleep"):
            agent_integrations.browser_action("open", {"url": "https://example.com/"})
        opener.assert_not_called()
        default_browser.assert_called_once()


if __name__ == "__main__":
    unittest.main()
