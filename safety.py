"""Safety helpers shared by the JARVIS server: secret redaction, rate limiting, token rotation.

Standard library only, so it runs (and is tested) on any operating system.
"""
import collections
import fnmatch
import hashlib
import json
import os
import re
import secrets
import threading
import time

# Credential formats that must never reach logs or the UI.
_SECRET_PATTERNS = [
    re.compile(r"gsk_[A-Za-z0-9]{10,}"),
    re.compile(r"AIza[0-9A-Za-z_\-]{20,}"),
    re.compile(r"tvly-[A-Za-z0-9_\-]{8,}"),
    re.compile(r"gh[pousr]_[A-Za-z0-9]{20,}"),
    re.compile(r"github_pat_[A-Za-z0-9_]{20,}"),
    re.compile(r"(?i)bearer\s+[A-Za-z0-9._\-]{8,}"),
]


def redact(text, extra=()):
    """Replace credential-shaped strings and any exact secret values in `extra`."""
    out = str(text)
    for pattern in _SECRET_PATTERNS:
        out = pattern.sub("[redacted]", out)
    for value in extra:
        if value and len(value) >= 6:
            out = out.replace(value, "[redacted]")
    return out


class RateLimiter:
    """Sliding-window limiter: at most `limit` events per `window` seconds."""

    def __init__(self, limit, window=60.0):
        self.limit, self.window = limit, window
        self._events = collections.deque()
        self._lock = threading.Lock()

    def allow(self, now=None):
        now = time.time() if now is None else now
        with self._lock:
            while self._events and now - self._events[0] > self.window:
                self._events.popleft()
            if len(self._events) >= self.limit:
                return False
            self._events.append(now)
            return True


# ---------------------------------------------------------------- computer-task plans
KNOWN_STEP_ACTIONS = frozenset({
    "launch_app", "desktop_inspect", "desktop_click", "desktop_click_control", "desktop_type", "desktop_hotkey",
    "desktop_press", "desktop_scroll", "desktop_visual_inspect", "browser_open", "browser_snapshot",
    "browser_click_text", "browser_click_role", "browser_fill", "browser_press",
    "browser_upload", "browser_scroll", "browser_back", "browser_wait", "open_url"})
PLAN_MAX_STEPS = 20
PLAN_MAX_CHARS = 6000  # the whole plan must fit in the approval dialog; longer plans are split, never truncated
DISPLAY_KEYS = ("url", "name", "text", "role", "label", "placeholder", "window", "control_text", "value",
                "path", "key", "keys", "x", "y", "amount", "milliseconds")

# Actions whose output is web, screen or repository content written by someone else.
UNTRUSTED_ACTIONS = frozenset({"browser_snapshot", "desktop_inspect", "desktop_visual_inspect"})
UNTRUSTED_TOOL_NAMES = frozenset({"tavily_search", "github_read", "list_folder", "read_file",
                                  "search_files", "web_fetch"})

_SENSITIVE_FIELD = re.compile(r"password|passcode|passwd|\bpin\b|cvv|card|credit|iban|payment|billing|one-time", re.I)
_SEND_WORDS = re.compile(r"\b(send|post|publish|submit|delete|remove|pay|buy|purchase|share|upload)\b", re.I)


def tainting_call(name, args):
    """True when running this call loads untrusted content into the conversation."""
    if name in UNTRUSTED_TOOL_NAMES:
        return True
    if name == "computer_task":
        return any(str((s or {}).get("action", "")).lower() in UNTRUSTED_ACTIONS for s in (args or {}).get("steps") or [])
    return False


def sensitive_step(action, args):
    """Return a short reason when a step is sensitive enough to need its own approval, else None."""
    args = args or {}
    action = str(action).lower()
    if action == "browser_upload":
        return "upload a file from this computer"
    if action in ("browser_fill", "desktop_type"):
        target = " ".join(str(args.get(k, "")) for k in ("label", "placeholder", "window", "control_text", "text"))
        if _SENSITIVE_FIELD.search(target):
            return "type into a password or payment field"
    if action in ("browser_click_text", "browser_click_role", "desktop_click_control"):
        target = str(args.get("text") or args.get("name") or args.get("control_text") or "")
        if _SEND_WORDS.search(target):
            return "send, post, delete, pay or upload"
    if action == "launch_app" and looks_like_path(args.get("name", "")):
        return "open an explicit file path"
    return None


_BLOCKED_UPLOAD_DIRS = frozenset({".ssh", ".aws", ".gnupg"})
_BLOCKED_UPLOAD_NAMES = (".env", ".env.*", "id_rsa*", "id_ed25519*", "*.pem", "*.key", "*.kdbx",
                         "*.p12", "*.pfx", "passwords*", "*password*")


def check_upload_path(path, jarvis_root, data_dir):
    """Return the resolved path for an upload, or raise ValueError/FileNotFoundError.

    Refuses credential folders, secret-looking file names, and anything inside JARVIS's own
    folder or data directory. Symlinks are resolved first, so a link cannot hide a blocked file.
    """
    raw = os.path.expandvars(os.path.expanduser(str(path or "").strip()))
    if not raw:
        raise ValueError("An upload needs a file path.")
    real = os.path.normcase(os.path.realpath(raw))
    reason = secret_path_reason(real) or inside_protected_reason(real, [jarvis_root, data_dir])
    if reason:
        raise ValueError(reason)
    if not os.path.isfile(real):
        raise FileNotFoundError("The upload file does not exist: " + raw)
    return os.path.realpath(raw)


def secret_path_reason(real):
    """Why a resolved path must never be uploaded or read, or None. Shared by uploads and folder reads."""
    parts = {p.lower() for p in re.split(r"[\\/]", real) if p}
    if parts & _BLOCKED_UPLOAD_DIRS:
        return "Refused: files in .ssh, .aws or .gnupg folders are never uploaded or read."
    name = os.path.basename(real).lower()
    if any(fnmatch.fnmatch(name, pattern) for pattern in _BLOCKED_UPLOAD_NAMES):
        return "Refused: this looks like a secret or credential file (" + os.path.basename(real) + ")."
    return None


def inside_protected_reason(real, protected_paths):
    """Why a resolved path lies inside JARVIS's own folder or data, or None."""
    for protected in protected_paths:
        base = os.path.normcase(os.path.realpath(protected))
        try:
            inside = os.path.commonpath([real, base]) == base
        except ValueError:  # different drives on Windows
            inside = False
        if inside:
            return "Refused: JARVIS's own folder and data are never uploaded or read."
    return None


def looks_like_path(value):
    text = str(value or "")
    return bool(re.match(r"^(?:[A-Za-z]:[\\/]|\\\\|/|~[\\/]|\.{1,2}[\\/])", text) or re.search(r"[\\/]", text))


def wrap_untrusted(text):
    """Delimit content from the web, screen, repositories or files so the model treats it as data only."""
    return "<<UNTRUSTED_CONTENT>>\n" + str(text) + "\n<<END_UNTRUSTED_CONTENT>>"


def validate_plan(steps):
    """Return a normalised copy of a computer-task plan, or raise ValueError with a clear reason."""
    if not isinstance(steps, list) or not 1 <= len(steps) <= PLAN_MAX_STEPS:
        raise ValueError(f"A task must have between 1 and {PLAN_MAX_STEPS} steps. Split larger work into several tasks.")
    normalised = []
    for index, step in enumerate(steps, 1):
        if not isinstance(step, dict):
            raise ValueError(f"Step {index} must be an object.")
        action = str(step.get("action", "")).lower()
        if action not in KNOWN_STEP_ACTIONS:
            raise ValueError(f"Step {index} has an unsupported action: {action or '(missing)'}")
        normalised.append({**step, "action": action})
    if len(describe_plan(normalised)) > PLAN_MAX_CHARS:
        raise ValueError(f"The plan is too long to show for approval (limit {PLAN_MAX_CHARS} characters). "
                         "Split it into smaller tasks and request each one separately.")
    return normalised


def describe_step(index, step):
    """One line per step: the action plus every key argument, with values shown in full."""
    action = str(step.get("action", "")).lower()
    parts = [f"{key}={json.dumps(step[key], ensure_ascii=False)}" for key in DISPLAY_KEYS
             if step.get(key) not in (None, "", [])]
    return f"{index}. {action}" + (" " + " ".join(parts) if parts else "")


def describe_plan(steps):
    return "\n".join(describe_step(i, s) for i, s in enumerate(steps, 1))


def plan_id(steps):
    """Stable fingerprint of the exact steps. Any change to any argument produces a new id."""
    canonical = json.dumps(steps, sort_keys=True, ensure_ascii=False, separators=(",", ":"))
    return hashlib.sha256(canonical.encode("utf8")).hexdigest()[:12]


def rotate_token(path):
    """Write a new random access token to `path` and return it. Old links stop working."""
    token = secrets.token_urlsafe(18)
    os.makedirs(os.path.dirname(path) or ".", exist_ok=True)
    with open(path, "w", encoding="utf8") as handle:
        handle.write(token)
    return token
