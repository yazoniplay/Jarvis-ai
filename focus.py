"""Focus guard for desktop and browser plans.

Before any step that sends a click, keystroke or scroll, the foreground window must be the one the
plan started in. Browser input additionally needs a browser in front. If focus moves to another
application, the plan stops and nothing else is clicked or typed. A browser that the plan opened
itself (browser_open) becomes the plan's window.
"""

BROWSER_EXES = frozenset({"chrome.exe", "msedge.exe", "firefox.exe", "brave.exe", "opera.exe", "vivaldi.exe"})
BROWSER_INPUT_ACTIONS = frozenset({"browser_click_text", "browser_click_role", "browser_fill", "browser_press",
                                   "browser_upload", "browser_scroll"})
DESKTOP_INPUT_ACTIONS = frozenset({"desktop_click", "desktop_click_control", "desktop_type", "desktop_hotkey",
                                   "desktop_press", "desktop_scroll"})
INPUT_ACTIONS = BROWSER_INPUT_ACTIONS | DESKTOP_INPUT_ACTIONS


class FocusRefused(Exception):
    """Raised when a step would send input to a window other than the plan's."""


def _name(app):
    return str(app.get("exe") or "unknown application")


def is_browser(app):
    return bool(app) and str(app.get("exe", "")).lower() in BROWSER_EXES


def focus_problem(action, plan_app, current):
    """Why this input step must not run, or None when it may run."""
    if current is None:
        return "Could not read which window has focus, so nothing was clicked or typed."
    if plan_app is None:
        return "The plan's starting window was not recorded, so nothing was clicked or typed."
    if action in BROWSER_INPUT_ACTIONS and not is_browser(current):
        return ("The focused window is " + _name(current) + ", not a browser, so nothing was clicked or typed.")
    if str(current.get("exe", "")).lower() != str(plan_app.get("exe", "")).lower():
        return ("Focus moved from " + _name(plan_app) + " to " + _name(current)
                + ", so the plan stopped. Nothing else was clicked or typed.")
    return None


class FocusGuard:
    def __init__(self, reader):
        self.reader = reader  # returns {"hwnd", "exe", "title"} or None
        self.plan_app = None

    def start(self):
        self.plan_app = self.reader()
        if self.plan_app is None:
            raise RuntimeError("Could not read the foreground window when the plan started, so nothing was done.")

    def check(self, action):
        if action not in INPUT_ACTIONS:
            return
        problem = focus_problem(action, self.plan_app, self.reader())
        if problem:
            raise FocusRefused(problem)

    def note_opened(self):
        """The plan opened a browser itself; that window is now the plan's window."""
        self.plan_app = self.reader()
