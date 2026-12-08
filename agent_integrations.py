"""Windows desktop, default-browser, Tavily and GitHub integrations for J.A.R.V.I.S.

Browser navigation and interaction use the user's existing Windows default
browser session, preserving its profile, cookies and sign-ins. Credentials are
read only from the local process environment / .env loaded by server.py.
"""
import base64
import difflib
import json
import logging
import os
import re
import subprocess
import time
import urllib.error
import urllib.parse
import urllib.request
import webbrowser

from safety import check_upload_path, looks_like_path
from focus import FocusRefused
import browser_profile

ROOT = os.path.dirname(os.path.abspath(__file__))
DATA_DIR = os.environ.get("JARVIS_DATA") or os.path.join(ROOT, "data")


TASK_TIME_LIMIT_SECONDS = 120


def _windows_only():
    if os.name != "nt":
        raise RuntimeError("Desktop automation is available on Windows only.")


def desktop_input():
    """Load pyautogui with the emergency stop on: slamming the mouse into a screen corner aborts input."""
    try:
        import pyautogui
    except ImportError as exc:
        raise RuntimeError("Install desktop dependencies with: python -m pip install -r requirements.txt") from exc
    pyautogui.FAILSAFE = True
    pyautogui.PAUSE = max(0.1, float(pyautogui.PAUSE or 0))
    return pyautogui


def _browser_window():
    """Return the visible default-browser window, preferring the foreground window."""
    _windows_only()
    try:
        import ctypes
        from pywinauto import Desktop
    except ImportError as exc:
        raise RuntimeError("Install desktop dependencies with: python -m pip install -r requirements.txt") from exc
    browser_markers = ("chrome", "edge", "firefox", "brave", "opera", "vivaldi")
    foreground = ctypes.windll.user32.GetForegroundWindow()
    candidates = []
    for win in Desktop(backend="uia").windows():
        try:
            title = (win.window_text() or "").strip()
            if not title or not win.is_visible() or not any(x in title.lower() for x in browser_markers):
                continue
            candidates.append((win.handle == foreground, win, title))
        except Exception:
            continue
    if not candidates:
        raise RuntimeError("No visible browser window found. Open your normal browser first.")
    candidates.sort(key=lambda item: item[0], reverse=True)
    return candidates[0][1], candidates[0][2]


def _browser_controls(window):
    found = []
    try:
        controls = window.descendants()
    except Exception:
        controls = []
    for control in controls[:500]:
        try:
            if not control.is_visible():
                continue
            name = (control.window_text() or getattr(control.element_info, "name", "") or "").strip()
            kind = str(getattr(control.element_info, "control_type", "") or "")
            if name or kind in ("Edit", "Button", "Hyperlink"):
                found.append({"control": control, "type": kind, "text": name[:240]})
        except Exception:
            continue
    return found


def _browser_find_control(controls, text, role=None):
    needle = str(text or "").strip().casefold()
    role_name = str(role or "").strip().casefold()
    for item in controls:
        if role_name and item["type"].casefold() != role_name:
            continue
        if needle and needle not in item["text"].casefold():
            continue
        try:
            if item["control"].is_enabled():
                return item["control"]
        except Exception:
            continue
    return None


def foreground_app():
    """The window that has focus now: {"hwnd", "exe", "title"}, or None when it cannot be read."""
    _windows_only()
    import ctypes
    from ctypes import wintypes
    user32, kernel32 = ctypes.windll.user32, ctypes.windll.kernel32
    hwnd = user32.GetForegroundWindow()
    if not hwnd:
        return None
    pid = wintypes.DWORD()
    user32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
    process = kernel32.OpenProcess(0x1000, False, pid.value)  # PROCESS_QUERY_LIMITED_INFORMATION
    if not process:
        return None
    try:
        buffer = ctypes.create_unicode_buffer(1024)
        size = wintypes.DWORD(1024)
        if not kernel32.QueryFullProcessImageNameW(process, 0, buffer, ctypes.byref(size)):
            return None
        exe = os.path.basename(buffer.value).lower()
    finally:
        kernel32.CloseHandle(process)
    length = user32.GetWindowTextLengthW(hwnd)
    title_buffer = ctypes.create_unicode_buffer(length + 1)
    user32.GetWindowTextW(hwnd, title_buffer, length + 1)
    return {"hwnd": int(hwnd), "exe": exe, "title": title_buffer.value}


def browser_action(action, args):
    """Navigate and interact in the user's real default browser window."""
    _windows_only()
    if action == "open":
        url = str(args["url"]).strip()
        parsed = urllib.parse.urlparse(url)
        if parsed.scheme not in ("http", "https") or not parsed.netloc:
            raise ValueError("Only http:// and https:// URLs can be opened.")
        profile = os.environ.get("JARVIS_BROWSER_PROFILE", "").strip()
        if profile:
            browser_profile.open_with_profile(url, profile)
            time.sleep(1.5)
            return {"ok": True, "browser": "Chrome profile " + profile, "url": url,
                    "note": "Opened in the dedicated JARVIS browser profile."}
        opened = webbrowser.open(url, new=2, autoraise=True)
        if not opened:
            os.startfile(url)
            opened = True
        time.sleep(1.5)
        return {"ok": bool(opened), "browser": "Windows default browser", "url": url,
                "note": "Opened in the user's existing browser profile."}

    if action == "wait":
        time.sleep(max(0.1, min(10.0, int(args.get("milliseconds", 1000)) / 1000)))
        return {"ok": True}

    if action == "back":
        desktop_input().hotkey("alt", "left")
        return {"ok": True}

    if action == "press":
        return desktop_action("press", {"key": args.get("key", "enter")})

    if action == "scroll":
        return desktop_action("scroll", {"amount": args.get("amount", 600)})

    window, title = _browser_window()
    controls = _browser_controls(window)

    if action == "snapshot":
        visible = [{"role": item["type"], "text": item["text"]} for item in controls]
        return {"browser_window": title, "text": "\n".join(
                    f'{item["role"]}: {item["text"]}' for item in visible if item["text"])[:14000],
                "interactive_elements": visible[:160],
                "note": "This is the user's normal browser session, not a separate automation profile."}

    if action in ("click_text", "click_role"):
        text = args.get("text") if action == "click_text" else args.get("name")
        role = None if action == "click_text" else args.get("role", "Button")
        control = _browser_find_control(controls, text, role)
        if control is None:
            raise RuntimeError("Could not find a visible browser control matching: " + str(text))
        control.click_input()
        return {"ok": True, "browser_window": title, "clicked": str(text)}

    if action == "fill":
        needle = str(args.get("label") or args.get("placeholder") or "").casefold()
        value = str(args.get("value", ""))
        edit = next((item["control"] for item in controls
                     if item["type"].casefold() == "edit" and
                     (not needle or needle in item["text"].casefold())), None)
        if edit is None:
            raise RuntimeError("Could not find a visible browser text field matching: " + needle)
        try:
            edit.set_edit_text(value)
        except Exception:
            edit.click_input()
            pyautogui = desktop_input()
            pyautogui.hotkey("ctrl", "a")
            pyautogui.write(value, interval=0.01)
        return {"ok": True, "browser_window": title}

    if action == "upload":
        path = check_upload_path(args.get("path"), ROOT, DATA_DIR)
        from pywinauto import Desktop
        pyautogui = desktop_input()
        pyautogui.sleep(0.4)
        dialogs = Desktop(backend="uia").windows()
        dialog = next((w for w in dialogs if w.is_visible() and
                       any(x in (w.window_text() or "").casefold() for x in ("open", "choose file", "file upload"))), None)
        if dialog is None:
            raise RuntimeError("The browser file picker is not open. Click the page's upload control first.")
        edits = [c for c in dialog.descendants() if
                 getattr(c.element_info, "control_type", "") == "Edit" and c.is_visible()]
        if not edits:
            raise RuntimeError("Could not find the file-name field in the browser file picker.")
        edits[-1].set_edit_text(path)
        pyautogui.press("enter")
        return {"ok": True, "file": os.path.basename(path)}

    raise ValueError("Unsupported browser action: " + action)


def discover_windows_apps():
    """Discover installed Windows desktop and packaged apps without a static allowlist."""
    _windows_only()
    found = {}

    def add(name, kind, target):
        clean = re.sub(r"\s+", " ", str(name or "")).strip()
        if clean and target:
            key = clean.casefold()
            found.setdefault(key, {"name": clean, "kind": kind, "target": str(target)})

    # Start Menu shortcuts (per-user and all-users), including Microsoft Teams.
    import glob
    import os
    roots = [
        os.path.join(os.environ.get("APPDATA", ""), "Microsoft", "Windows", "Start Menu", "Programs"),
        os.path.join(os.environ.get("PROGRAMDATA", ""), "Microsoft", "Windows", "Start Menu", "Programs"),
    ]
    for root in roots:
        if not root or not os.path.isdir(root):
            continue
        for current, dirs, files in os.walk(root):
            dirs[:] = [d for d in dirs if d.lower() not in {"uninstall", "startup"}]
            for filename in files:
                if filename.lower().endswith((".lnk", ".url")):
                    path = os.path.join(current, filename)
                    add(os.path.splitext(filename)[0].replace("_", " "), "shortcut", path)

    # Packaged apps registered in the Windows Start menu (UWP/MSIX).
    try:
        flags = getattr(subprocess, "CREATE_NO_WINDOW", 0)
        raw = subprocess.check_output(
            ["powershell.exe", "-NoProfile", "-NonInteractive", "-Command",
             "Get-StartApps | Select-Object Name,AppID | ConvertTo-Json -Compress"],
            text=True, timeout=12, creationflags=flags, stderr=subprocess.DEVNULL)
        entries = json.loads(raw) if raw.strip() else []
        if isinstance(entries, dict):
            entries = [entries]
        for item in entries:
            add(item.get("Name"), "packaged", item.get("AppID"))
    except Exception:
        pass

    # Executables registered through Windows App Paths.
    try:
        import winreg
        roots = [
            (winreg.HKEY_CURRENT_USER, r"Software\Microsoft\Windows\CurrentVersion\App Paths"),
            (winreg.HKEY_LOCAL_MACHINE, r"Software\Microsoft\Windows\CurrentVersion\App Paths"),
        ]
        for hive, key_path in roots:
            try:
                with winreg.OpenKey(hive, key_path) as root_key:
                    index = 0
                    while True:
                        try:
                            subkey = winreg.EnumKey(root_key, index); index += 1
                        except OSError:
                            break
                        try:
                            with winreg.OpenKey(root_key, subkey) as app_key:
                                target, _ = winreg.QueryValueEx(app_key, None)
                            add(os.path.splitext(subkey)[0], "executable", target)
                        except OSError:
                            continue
            except OSError:
                continue
    except ImportError:
        pass

    return sorted(found.values(), key=lambda item: item["name"].casefold())


def _requested_name(name):
    requested = re.sub(r"\s+", " ", str(name or "")).strip()
    if not requested or len(requested) > 180:
        raise ValueError("Provide an application name (up to 180 characters).")
    return requested


def _ranked_matches(requested, apps):
    """Score discovered apps against the requested name: 100 exact, 80 prefix, 60 contained."""
    normalized = requested.casefold()
    compact = re.sub(r"[^a-z0-9]", "", normalized)
    ranked = []
    for app in apps:
        label = app["name"].casefold()
        label_compact = re.sub(r"[^a-z0-9]", "", label)
        score = 0
        if label == normalized or (compact and label_compact == compact):
            score = 100
        elif label.startswith(normalized) or (compact and label_compact.startswith(compact)):
            score = 80
        elif normalized in label or (compact and compact in label_compact):
            score = 60
        if score:
            ranked.append((score, app))
    ranked.sort(key=lambda pair: (-pair[0], pair[1]["name"].casefold()))
    return ranked


def exact_app_match(name):
    """The discovered app whose name matches exactly, or None. Used to decide whether a launch needs approval."""
    _windows_only()
    requested = _requested_name(name)
    ranked = _ranked_matches(requested, discover_windows_apps())
    return ranked[0][1] if ranked and ranked[0][0] == 100 else None


def launch_windows_app(name):
    """Launch an installed app found by discovery. Never types into other windows.

    When nothing matches, nothing is launched: the result lists the closest installed names instead.
    """
    _windows_only()
    requested = _requested_name(name)
    apps = discover_windows_apps()
    ranked = _ranked_matches(requested, apps)
    if not ranked:
        names = [app["name"] for app in apps]
        return {"ok": False, "error": "App not found: " + requested,
                "close_matches": difflib.get_close_matches(requested, names, n=5, cutoff=0.4),
                "note": "Nothing was launched. Ask the user which of the close matches they meant."}
    app = ranked[0][1]
    if app["kind"] == "packaged":
        os.startfile("shell:AppsFolder\\" + app["target"])
    else:
        os.startfile(app["target"])
    return {"ok": True, "app_name": app["name"], "launch_method": app["kind"],
            "note": "Launch request sent. Inspect visible windows to verify the app opened."}


def launch_explicit_path(path):
    """Open a file or program at an explicit path. Callers must have obtained approval for that exact path."""
    _windows_only()
    expanded = os.path.abspath(os.path.expandvars(os.path.expanduser(str(path or "").strip())))
    if not os.path.exists(expanded):
        return {"ok": False, "error": "Path not found: " + expanded}
    os.startfile(expanded)
    return {"ok": True, "launch_method": "explicit_path", "path": expanded}


logger = logging.getLogger("jarvis")


def _inspect_control(control):
    """Describe one accessible control, or None when it has no label or no usable on-screen rectangle."""
    try:
        label = (control.window_text() or "").strip()
        if not label:
            return None
        rect = control.rectangle()
        if rect.right <= rect.left or rect.bottom <= rect.top:
            return None
        kind = str(getattr(control.element_info, "control_type", "") or "")
    except Exception as exc:
        logger.warning("inspect: skipped a control that could not be read: %s", type(exc).__name__)
        return None
    return {"type": kind, "text": label[:180],
            "rect": {"left": rect.left, "top": rect.top, "right": rect.right, "bottom": rect.bottom},
            "center": {"x": (rect.left + rect.right) // 2, "y": (rect.top + rect.bottom) // 2}}


def inspect_windows():
    """List visible windows with labelled controls and their click centres (UI Automation via pywinauto)."""
    try:
        from pywinauto import Desktop
    except ImportError:
        return {"error": "Install pywinauto with pip install -r requirements.txt."}
    windows = []
    for win in Desktop(backend="uia").windows():
        try:
            if not win.is_visible():
                continue
            title = (win.window_text() or "").strip()
            if not title:
                continue
            descendants = win.descendants()[:100]
        except Exception as exc:
            logger.warning("inspect: skipped a window that could not be read: %s", type(exc).__name__)
            continue
        controls = []
        for control in descendants:
            described = _inspect_control(control)
            if described:
                controls.append(described)
            if len(controls) >= 60:
                break
        windows.append({"title": title[:180], "controls": controls})
    return {"windows": windows[:25]}


def click_control(args):
    """Click the first visible, enabled control whose label contains the text (optionally within one window)."""
    from pywinauto import Desktop
    window_name = str(args.get("window", "")).strip().lower()
    control_name = str(args.get("control_text", "")).strip().lower()
    if not control_name:
        raise ValueError("Provide control_text.")
    for win in Desktop(backend="uia").windows():
        title = win.window_text()
        if window_name and window_name not in title.lower():
            continue
        for control in win.descendants():
            try:
                label = (control.window_text() or "").strip()
                if label and control_name in label.lower() and control.is_visible() and control.is_enabled():
                    control.click_input()
                    return {"ok": True, "window": title, "control": label}
            except Exception as exc:
                logger.warning("click_control: skipped a control: %s", type(exc).__name__)
                continue
    raise RuntimeError("Could not find a visible enabled control matching: " + control_name)


def desktop_action(action, args):
    _windows_only()
    if action == "launch_app":
        name = str(args.get("name", "")).strip()
        if looks_like_path(name):
            return launch_explicit_path(name)
        return launch_windows_app(name)
    if action == "inspect":
        return inspect_windows()
    if action == "click_control":
        return click_control(args)
    pyautogui = desktop_input()
    if action == "click":
        x, y = int(args["x"]), int(args["y"])
        if not (0 <= x <= pyautogui.size().width and 0 <= y <= pyautogui.size().height):
            raise ValueError("Click coordinates are outside the current screen.")
        pyautogui.click(x, y)
        return {"ok": True, "x": x, "y": y}
    if action == "type":
        value = str(args.get("text", ""))[:5000]
        try:
            import pyperclip
            pyperclip.copy(value)
            pyautogui.hotkey("ctrl", "v")
        except ImportError:
            pyautogui.write(value, interval=0.01)
        return {"ok": True, "characters": len(value)}
    if action == "hotkey":
        keys = args.get("keys") or []
        allowed = {"ctrl", "alt", "shift", "win", "enter", "tab", "esc", "escape",
                   "space", "backspace", "delete", "home", "end", "up", "down",
                   "left", "right", "pageup", "pagedown", "insert", "capslock"}
        valid = lambda key: str(key).lower() in allowed or bool(re.fullmatch(r"[a-z0-9]|f(?:[1-9]|1[0-2])", str(key).lower()))
        if not isinstance(keys, list) or not 1 <= len(keys) <= 4 or any(not valid(k) for k in keys):
            raise ValueError("Unsupported hotkey combination.")
        pyautogui.hotkey(*[str(k).lower() for k in keys])
        return {"ok": True}
    if action == "press":
        key = str(args.get("key", "")).lower()
        if key not in {"enter", "tab", "esc", "escape", "space", "backspace", "delete",
                       "home", "end", "up", "down", "left", "right", "pageup", "pagedown",
                       "insert"} and not re.fullmatch(r"[a-z0-9]|f(?:[1-9]|1[0-2])", key):
            raise ValueError("Unsupported key.")
        pyautogui.press(key)
        return {"ok": True}
    if action == "scroll":
        amount = max(-2000, min(2000, int(args.get("amount", 500))))
        pyautogui.scroll(amount)
        return {"ok": True}
    raise ValueError("Unsupported desktop action: " + action)


OPENING_ACTIONS = frozenset({"browser_open", "launch_app", "open_url"})


def computer_task(steps, visual_inspector=None, step_guard=None, cancel=None, time_limit=TASK_TIME_LIMIT_SECONDS,
                  focus_guard=None):
    """Run approved desktop/browser steps.

    visual_inspector: the server's Gemini vision adapter.
    step_guard(index, action, args): called before each step; raise to stop the task at that step.
    cancel: threading.Event; when set, the task stops before its next step.
    time_limit: seconds after which the task stops before its next step.
    focus_guard: focus.FocusGuard; input steps are refused unless the plan's window still has focus.
    """
    _windows_only()
    if not isinstance(steps, list) or not 1 <= len(steps) <= 20:
        raise ValueError("A task must contain between 1 and 20 steps.")
    results = []
    if focus_guard is not None:
        try:
            focus_guard.start()
        except RuntimeError as exc:
            return {"ok": False, "steps_completed": 0, "failed_step": 1, "failed_action": "focus_check",
                    "error": str(exc), "results": results}
    deadline = time.monotonic() + time_limit
    for index, step in enumerate(steps, 1):
        if cancel is not None and cancel.is_set():
            return {"ok": False, "cancelled": True, "steps_completed": len(results), "failed_step": index,
                    "error": "Cancelled by the user before this step.", "results": results}
        if time.monotonic() > deadline:
            return {"ok": False, "timed_out": True, "steps_completed": len(results), "failed_step": index,
                    "error": f"Stopped: the task passed its {time_limit}-second limit.", "results": results}
        if not isinstance(step, dict):
            return {"ok": False, "steps_completed": len(results), "failed_step": index,
                    "error": "Each step must be an object.", "results": results}
        action = str(step.get("action", "")).lower()
        args = {k: v for k, v in step.items() if k != "action"}
        try:
            if step_guard is not None:
                step_guard(index, action, args)
            if focus_guard is not None:
                focus_guard.check(action)
            if action == "desktop_visual_inspect":
                if visual_inspector is None:
                    raise RuntimeError("Visual inspection is not configured.")
                value = visual_inspector()
            elif action in {"launch_app", "desktop_click", "desktop_click_control", "desktop_type", "desktop_hotkey",
                          "desktop_press", "desktop_scroll", "desktop_inspect"}:
                mapped = {"desktop_click": "click", "desktop_click_control": "click_control", "desktop_type": "type", "desktop_hotkey": "hotkey",
                          "desktop_press": "press", "desktop_scroll": "scroll",
                          "desktop_inspect": "inspect"}.get(action, action)
                value = desktop_action(mapped, args)
            elif action in {"browser_open", "browser_snapshot", "browser_click_text",
                            "browser_click_role", "browser_fill", "browser_press",
                            "browser_upload", "browser_scroll", "browser_back", "browser_wait"}:
                mapped = {"browser_open": "open", "browser_snapshot": "snapshot",
                          "browser_click_text": "click_text", "browser_click_role": "click_role",
                          "browser_fill": "fill", "browser_press": "press", "browser_upload": "upload",
                          "browser_scroll": "scroll", "browser_back": "back", "browser_wait": "wait"}[action]
                value = browser_action(mapped, args)
            elif action == "open_url":
                url = str(args.get("url", ""))
                p = urllib.parse.urlparse(url)
                if p.scheme not in ("http", "https") or not p.netloc:
                    raise ValueError("Only http(s) URLs can be opened.")
                webbrowser.open(url)
                value = {"ok": True, "url": url}
            else:
                raise ValueError("Unsupported task action: " + action)
            if focus_guard is not None and action in OPENING_ACTIONS:
                focus_guard.note_opened()  # the window this step opened becomes the plan's window
            results.append({"step": index, "action": action, "result": value})
        except Exception as exc:
            return {"ok": False, "steps_completed": len(results), "failed_step": index,
                    "failed_action": action, "error": str(exc), "results": results}
    return {"ok": True, "steps_completed": len(results), "results": results}


def tavily_search(query, max_results=5):
    key = os.environ.get("TAVILY_API_KEY", "").strip()
    if not key:
        raise RuntimeError("TAVILY_API_KEY is missing from .env.")
    query = str(query).strip()
    if not query:
        raise ValueError("Search query is empty.")
    body = json.dumps({"api_key": key, "query": query[:400], "search_depth": "basic",
                       "max_results": max(1, min(8, int(max_results))),
                       "include_answer": True}).encode()
    req = urllib.request.Request("https://api.tavily.com/search", body,
                                 {"Content-Type": "application/json", "User-Agent": "jarvis/0.3.0"})
    try:
        with urllib.request.urlopen(req, timeout=25) as response:
            data = json.loads(response.read())
    except urllib.error.HTTPError as exc:
        raise RuntimeError("Tavily returned HTTP " + str(exc.code) + ". Check the key and usage limits.")
    return {"answer": data.get("answer", ""),
            "results": [{"title": x.get("title", ""), "url": x.get("url", ""),
                         "content": x.get("content", "")[:1800],
                         "score": x.get("score")} for x in data.get("results", [])]}


def _github_request(method, path, payload=None):
    token = os.environ.get("GITHUB_TOKEN", "").strip()
    if not token:
        raise RuntimeError("GITHUB_TOKEN is missing from .env.")
    url = "https://api.github.com" + path
    data = json.dumps(payload).encode() if payload is not None else None
    req = urllib.request.Request(url, data=data, method=method, headers={
        "Authorization": "Bearer " + token, "Accept": "application/vnd.github+json",
        "X-GitHub-Api-Version": "2022-11-28", "Content-Type": "application/json",
        "User-Agent": "JARVIS-PC"})
    try:
        with urllib.request.urlopen(req, timeout=30) as response:
            raw = response.read()
            return json.loads(raw) if raw else {"ok": True}
    except urllib.error.HTTPError as exc:
        detail = exc.read(500).decode("utf-8", "replace")
        raise RuntimeError("GitHub API " + str(exc.code) + ": " + detail[:400])


def github_write_preview(operation, repository, path, branch="", content="", message="Update via JARVIS"):
    """Everything a person needs to see before a GitHub write is approved. Read-only; never writes."""
    branch = str(branch or "").strip() or "main"
    info = {"operation": operation, "repository": repository, "path": path, "branch": branch,
            "message": str(message)[:180], "warnings": []}
    try:
        meta = github_action("get_repo", repository)
        info["default_branch"] = meta.get("default_branch")
        if branch == meta.get("default_branch"):
            info["warnings"].append("This is the repository's default branch (" + branch + "). The commit goes straight into it.")
    except Exception as exc:
        info["preview_error"] = "Could not read repository details: " + str(exc)[:160]
    if operation == "write_file":
        info["new_bytes"] = len(str(content).encode("utf-8"))
        new_lines = str(content).splitlines()
        try:
            old = github_action("read_file", repository, path, branch)
            old_lines = str(old.get("content", "")).splitlines()
            info["exists"] = True
            added = removed = 0
            for line in difflib.unified_diff(old_lines, new_lines, lineterm="", n=0):
                if line.startswith("+") and not line.startswith("+++"):
                    added += 1
                elif line.startswith("-") and not line.startswith("---"):
                    removed += 1
            info.update(added_lines=added, removed_lines=removed)
        except Exception as exc:
            if "GitHub API 404" in str(exc):
                info.update(exists=False, added_lines=len(new_lines), removed_lines=0)
            else:
                info["preview_error"] = "Could not read the current file: " + str(exc)[:160]
    return info


def github_action(operation, repository, path="", branch="main", content="", message="Update via JARVIS"):
    if not re.fullmatch(r"[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+", str(repository)):
        raise ValueError("Repository must be owner/name.")
    owner, repo = repository.split("/", 1)
    base = "/repos/" + urllib.parse.quote(owner, safe="") + "/" + urllib.parse.quote(repo, safe="")
    if operation == "get_repo":
        data = _github_request("GET", base)
        return {k: data.get(k) for k in ("full_name", "description", "default_branch", "html_url", "private")}
    if operation not in {"list_files", "read_file", "write_file", "delete_file"}:
        raise ValueError("Unsupported GitHub operation.")
    encoded_path = urllib.parse.quote(str(path).strip("/"), safe="/")
    if not encoded_path:
        encoded_path = ""
    ref = urllib.parse.quote(str(branch or "main"), safe="")
    endpoint = base + "/contents" + ("/" + encoded_path if encoded_path else "") + "?ref=" + ref
    if operation == "list_files":
        data = _github_request("GET", endpoint)
        if isinstance(data, dict):
            data = [data]
        return [{"name": x.get("name"), "path": x.get("path"), "type": x.get("type"),
                 "size": x.get("size"), "html_url": x.get("html_url")} for x in data[:100]]
    if operation == "read_file":
        data = _github_request("GET", endpoint)
        if data.get("type") != "file":
            raise ValueError("The requested path is not a file.")
        raw = base64.b64decode(data.get("content", "")).decode("utf-8", "replace")
        return {"path": data.get("path"), "content": raw[:18000], "truncated": len(raw) > 18000,
                "sha": data.get("sha")}
    if operation == "write_file":
        if len(content.encode("utf-8")) > 900000:
            raise ValueError("File content exceeds the 900 KB limit.")
        sha = None
        try:
            old = _github_request("GET", endpoint)
            sha = old.get("sha")
        except RuntimeError as exc:
            if "GitHub API 404" not in str(exc):
                raise
        payload = {"message": str(message)[:180], "content": base64.b64encode(content.encode()).decode(),
                   "branch": branch or "main"}
        if sha:
            payload["sha"] = sha
        result = _github_request("PUT", base + "/contents/" + encoded_path, payload)
        return {"ok": True, "path": result.get("content", {}).get("path"),
                "commit": result.get("commit", {}).get("sha"),
                "html_url": result.get("content", {}).get("html_url")}
    old = _github_request("GET", endpoint)
    result = _github_request("DELETE", base + "/contents/" + encoded_path,
                             {"message": str(message)[:180], "sha": old["sha"], "branch": branch or "main"})
    return {"ok": True, "commit": result.get("commit", {}).get("sha")}
