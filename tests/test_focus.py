"""Focus guard: browser input needs a browser in front, and focus must not move to another app mid-plan."""
import os, sys, unittest
from unittest.mock import patch

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
import focus  # noqa: E402
import agent_integrations  # noqa: E402

CHROME = {"hwnd": 1, "exe": "chrome.exe", "title": "YouTube Studio - Google Chrome"}
CHROME_OTHER_WINDOW = {"hwnd": 2, "exe": "chrome.exe", "title": "JARVIS"}
EDGE = {"hwnd": 3, "exe": "msedge.exe", "title": "Something - Microsoft Edge"}
NOTEPAD = {"hwnd": 4, "exe": "notepad.exe", "title": "Untitled - Notepad"}


class FocusProblemTests(unittest.TestCase):
    def test_browser_input_is_allowed_in_the_plan_browser_window(self):
        self.assertIsNone(focus.focus_problem("browser_click_text", CHROME, CHROME_OTHER_WINDOW))

    def test_browser_input_is_refused_when_a_non_browser_has_focus(self):
        message = focus.focus_problem("browser_fill", CHROME, NOTEPAD)
        self.assertIn("not a browser", message)
        self.assertIn("notepad.exe", message)

    def test_focus_moving_to_another_browser_stops_the_plan(self):
        self.assertIn("Focus moved", focus.focus_problem("browser_click_text", CHROME, EDGE))

    def test_desktop_input_stays_in_the_plan_app(self):
        self.assertIsNone(focus.focus_problem("desktop_type", NOTEPAD, {"hwnd": 9, "exe": "notepad.exe", "title": "x"}))
        self.assertIn("Focus moved", focus.focus_problem("desktop_click", NOTEPAD, CHROME))

    def test_unknown_focus_or_unknown_plan_start_refuses(self):
        self.assertIn("Could not read", focus.focus_problem("browser_click_text", CHROME, None))
        self.assertIn("not recorded", focus.focus_problem("browser_click_text", None, CHROME))


class FocusGuardTests(unittest.TestCase):
    def guard_with(self, *readings):
        queue = list(readings)
        return focus.FocusGuard(lambda: queue.pop(0) if len(queue) > 1 else queue[0])

    def test_plan_refuses_to_start_when_focus_cannot_be_read(self):
        guard = focus.FocusGuard(lambda: None)
        with self.assertRaisesRegex(RuntimeError, "Could not read"):
            guard.start()

    def test_non_input_steps_are_not_checked(self):
        guard = focus.FocusGuard(lambda: NOTEPAD)
        guard.start()
        guard.check("browser_wait")  # no exception: waits do not send input

    def test_check_raises_when_focus_moved(self):
        guard = self.guard_with(CHROME, NOTEPAD)
        guard.start()
        with self.assertRaisesRegex(focus.FocusRefused, "not a browser"):
            guard.check("browser_click_text")

    def test_a_browser_opened_by_the_plan_becomes_the_plan_window(self):
        guard = self.guard_with(NOTEPAD, EDGE, EDGE)
        guard.start()
        guard.note_opened()  # browser_open just opened Edge
        guard.check("browser_click_text")  # does not raise: focus is where the plan opened it


class ComputerTaskFocusTests(unittest.TestCase):
    def test_focus_change_mid_plan_stops_before_the_next_input(self):
        readings = [CHROME, CHROME, NOTEPAD]
        guard = focus.FocusGuard(lambda: readings.pop(0) if len(readings) > 1 else readings[0])
        calls = []
        with patch.object(agent_integrations, "_windows_only"), \
             patch.object(agent_integrations, "browser_action", side_effect=lambda a, args: calls.append(a) or {"ok": True}):
            result = agent_integrations.computer_task(
                [{"action": "browser_click_text", "text": "Create"},
                 {"action": "browser_click_text", "text": "Upload videos"}],
                focus_guard=guard)
        self.assertFalse(result["ok"])
        self.assertEqual(result["failed_step"], 2)
        self.assertEqual(calls, ["click_text"])
        self.assertIn("not a browser", result["error"])

    def test_an_app_the_plan_launched_takes_over_as_the_plan_window(self):
        readings = [CHROME, NOTEPAD, NOTEPAD]
        guard = focus.FocusGuard(lambda: readings.pop(0) if len(readings) > 1 else readings[0])
        with patch.object(agent_integrations, "_windows_only"), \
             patch.object(agent_integrations, "desktop_action", return_value={"ok": True}) as desktop:
            result = agent_integrations.computer_task(
                [{"action": "launch_app", "name": "Notepad"}, {"action": "desktop_type", "text": "hi"}],
                focus_guard=guard)
        self.assertTrue(result["ok"], result)
        self.assertEqual(desktop.call_count, 2)

    def test_a_plan_without_a_guard_runs_as_before(self):
        with patch.object(agent_integrations, "_windows_only"), \
             patch.object(agent_integrations, "browser_action", return_value={"ok": True}) as action:
            result = agent_integrations.computer_task([{"action": "browser_click_text", "text": "Create"}])
        self.assertTrue(result["ok"])
        action.assert_called_once()


if __name__ == "__main__":
    unittest.main()
