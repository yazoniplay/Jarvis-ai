"""Windows desktop, browser, Tavily and GitHub integrations for J.A.R.V.I.S.

All browser work is serialized on a dedicated Playwright thread because the
Playwright synchronous API is thread-affine. Credentials are read only from
the local process environment / .env loaded by server.py.
"""
import base64
import json
import os
import queue
import re
import subprocess
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
import webbrowser

ROOT = os.path.dirname(os.path.abspath(__file__))
def _data_dir():
    return os.environ.get("JARVIS_DATA", os.path.join(ROOT, "data"))
_BROWSER_QUEUE = queue.Queue()
_BROWSER_THREAD = None
_BROWSER_READY = threading.Event()
_BROWSER_ERROR = None


def _windows_only():
    if os.name != "nt":
        raise RuntimeError("Desktop automation is available on Windows only.")


def _browser_worker():
    global _BROWSER_ERROR
    try:
        from playwright.sync_api import sync_playwright
        pw = sync_playwright().start()
        profile = os.path.join(_data_dir(), "browser-profile")
        os.makedirs(profile, exist_ok=True)
        try:
            context = pw.chromium.launch_persistent_context(
                profile, channel=os.environ.get("JARVIS_BROWSER_CHANNEL", "chrome"),
                headless=False, args=["--start-maximized"], no_viewport=True)
        except Exception:
            context = pw.chromium.launch_persistent_context(
                profile, headless=False, args=["--start-maximized"], no_viewport=True)
        _BROWSER_READY.set()
    except Exception as exc:
        _BROWSER_ERROR = str(exc)
        _BROWSER_READY.set()
        return

    while True:
        item = _BROWSER_QUEUE.get()
        if item is None:
            break
        action, args, done, result = item
        try:
            pages = context.pages
            page = pages[-1] if pages else context.new_page()
            if action == "open":
                url = str(args["url"]).strip()
                parsed = urllib.parse.urlparse(url)
                if parsed.scheme not in ("http", "https") or not parsed.netloc:
                    raise ValueError("Only http:// and https:// URLs can be opened.")
                page.goto(url, wait_until="domcontentloaded", timeout=45000)
                result["value"] = {"ok": True, "url": page.url, "title": page.title()}
            elif action == "snapshot":
                controls = page.locator("a,button,input,textarea,select,[role='button']").evaluate_all(
                    "(els) => els.slice(0, 100).map(e => ({tag:e.tagName.toLowerCase(), role:e.getAttribute('role') || '', "
                    "text:(e.innerText || e.getAttribute('aria-label') || e.getAttribute('placeholder') || '').trim().slice(0,160), "
                    "placeholder:e.getAttribute('placeholder') || '', href:e.href || ''}))")
                result["value"] = {"url": page.url, "title": page.title(),
                                   "text": page.locator("body").inner_text(timeout=12000)[:14000],
                                   "interactive_elements": controls}
            elif action == "click_text":
                page.get_by_text(str(args["text"]), exact=False).first.click(timeout=15000)
                result["value"] = {"ok": True, "url": page.url}
            elif action == "click_role":
                page.get_by_role(str(args.get("role", "button")),
                                 name=str(args["name"]), exact=False).first.click(timeout=15000)
                result["value"] = {"ok": True, "url": page.url}
            elif action == "fill":
                value = str(args.get("value", ""))
                if args.get("label"):
                    locator = page.get_by_label(str(args["label"]), exact=False).first
                elif args.get("placeholder"):
                    locator = page.get_by_placeholder(str(args["placeholder"]), exact=False).first
                else:
                    raise ValueError("Provide a field label or placeholder.")
                locator.fill(value, timeout=15000)
                result["value"] = {"ok": True}
            elif action == "press":
                page.keyboard.press(str(args["key"]))
                result["value"] = {"ok": True}
            elif action == "upload":
                path = os.path.abspath(os.path.expanduser(str(args["path"])))
                if not os.path.isfile(path):
                    raise FileNotFoundError("The supplied upload file does not exist: " + path)
                locator = page.locator('input[type="file"]').first
                locator.set_input_files(path, timeout=15000)
                result["value"] = {"ok": True, "file": os.path.basename(path)}
            elif action == "scroll":
                page.mouse.wheel(0, int(args.get("amount", 600)))
                result["value"] = {"ok": True}
            elif action == "back":
                page.go_back(wait_until="domcontentloaded", timeout=30000)
                result["value"] = {"ok": True, "url": page.url}
            elif action == "wait":
                page.wait_for_timeout(max(100, min(10000, int(args.get("milliseconds", 1000)))))
                result["value"] = {"ok": True}
            else:
                raise ValueError("Unsupported browser action: " + action)
        except Exception as exc:
            result["error"] = str(exc)
        finally:
            done.set()

    try:
        context.close()
        pw.stop()
    except Exception:
        pass


def browser_action(action, args):
    global _BROWSER_THREAD, _BROWSER_ERROR
    if _BROWSER_THREAD is None or not _BROWSER_THREAD.is_alive():
        _BROWSER_READY.clear()
        _BROWSER_ERROR = None
        _BROWSER_THREAD = threading.Thread(target=_browser_worker, daemon=True, name="JarvisBrowser")
        _BROWSER_THREAD.start()
    if not _BROWSER_READY.wait(45):
        raise RuntimeError("Browser automation did not initialize in time.")
    if _BROWSER_ERROR:
        raise RuntimeError("Playwright could not start. Install it with: python -m playwright install chromium. " + _BROWSER_ERROR[:300])
    done, result = threading.Event(), {}
    _BROWSER_QUEUE.put((action, args, done, result))
    if not done.wait(60):
        raise TimeoutError("Browser action timed out.")
    if "error" in result:
        raise RuntimeError(result["error"])
    return result.get("value")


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


def launch_windows_app(name):
    """Resolve and launch an installed app by name; no app allowlist is used."""
    _windows_only()
    requested = re.sub(r"\s+", " ", str(name or "")).strip()
    if not requested or len(requested) > 180:
        raise ValueError("Provide an application name (up to 180 characters).")

    apps = discover_windows_apps()
    normalized = requested.casefold()
    compact = re.sub(r"[^a-z0-9]", "", normalized)
    ranked = []
    for app in apps:
        label = app["name"].casefold()
        label_compact = re.sub(r"[^a-z0-9]", "", label)
        score = 0
        if label == normalized or label_compact == compact:
            score = 100
        elif label.startswith(normalized) or label_compact.startswith(compact):
            score = 80
        elif normalized in label or (compact and compact in label_compact):
            score = 60
        if score:
            ranked.append((score, app))
    if ranked:
        ranked.sort(key=lambda pair: (-pair[0], pair[1]["name"].casefold()))
        app = ranked[0][1]
        if app["kind"] == "packaged":
            os.startfile("shell:AppsFolder\\" + app["target"])
        else:
            os.startfile(app["target"])
        return {"ok": True, "app_name": app["name"], "launch_method": app["kind"],
                "note": "Launch request sent. Inspect visible windows to verify the app opened."}

    # Last-resort Windows Start search handles aliases and apps not exposed by discovery.
    try:
        import pyautogui
        pyautogui.press("win")
        time.sleep(0.45)
        pyautogui.write(requested, interval=0.035)
        time.sleep(0.8)
        pyautogui.press("enter")
        time.sleep(1.5)
        return {"request_sent": True, "app_name": requested, "launch_method": "windows_start_search",
                "note": "Windows Start search was used because discovery returned no exact app match. Inspect visible windows to verify."}
    except Exception as exc:
        raise RuntimeError("Could not resolve or launch " + requested + ": " + str(exc))


def desktop_action(action, args):
    _windows_only()
    try:
        import pyautogui
    except ImportError as exc:
        raise RuntimeError("Install desktop dependencies with: pip install -r requirements.txt") from exc

    if action == "launch_app":
        name = str(args.get("name", "")).strip()
        expanded = os.path.expandvars(os.path.expanduser(name))
        if os.path.exists(expanded):
            os.startfile(expanded)
            return {"ok": True, "app_name": name, "launch_method": "explicit_path"}
        return launch_windows_app(name)
    if action == "click":
        x, y = int(args["x"]), int(args["y"])
        if not (0 <= x <= pyautogui.size().width and 0 <= y <= pyautogui.size().height):
            raise ValueError("Click coordinates are outside the current screen.")
        pyautogui.click(x, y)
        return {"ok": True, "x": x, "y": y}
    if action == "click_control":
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
                except Exception:
                    continue
        raise RuntimeError("Could not find a visible enabled control matching: " + control_name)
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
    if action == "inspect":
        try:
            from pywinauto import Desktop
            windows = []
            for win in Desktop(backend="uia").windows():
                if not win.is_visible():
                    continue
                title = win.window_text()
                if not title:
                    continue
                controls = []
                try:
                    for c in win.descendants()[:100]:
                        label = (c.window_text() or "").strip()
                        if label:
                            rect = c.rectangle()
                        controls.append({"type": c.element_info.control_type, "text": label[:180],
                                         "rect": {"left": rect.left, "top": rect.top, "right": rect.right, "bottom": rect.bottom},
                                         "center": {"x": (rect.left + rect.right) // 2, "y": (rect.top + rect.bottom) // 2}})
                except Exception:
                    pass
                windows.append({"title": title[:180], "controls": controls[:60]})
            return {"windows": windows[:25]}
        except ImportError:
            return {"error": "Install pywinauto with pip install -r requirements.txt."}
    raise ValueError("Unsupported desktop action: " + action)


def computer_task(steps, visual_inspector=None):
    """Run approved desktop/browser steps; visual_inspector is the server's Gemini vision adapter."""
    _windows_only()
    if not isinstance(steps, list) or not 1 <= len(steps) <= 20:
        raise ValueError("A task must contain between 1 and 20 steps.")
    results = []
    for index, step in enumerate(steps, 1):
        if not isinstance(step, dict):
            return {"ok": False, "steps_completed": len(results), "failed_step": index,
                    "error": "Each step must be an object.", "results": results}
        action = str(step.get("action", "")).lower()
        args = {k: v for k, v in step.items() if k != "action"}
        try:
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
