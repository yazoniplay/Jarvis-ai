"""Safety helpers shared by the JARVIS server: secret redaction, rate limiting, token rotation.

Standard library only, so it runs (and is tested) on any operating system.
"""
import collections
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


def rotate_token(path):
    """Write a new random access token to `path` and return it. Old links stop working."""
    token = secrets.token_urlsafe(18)
    os.makedirs(os.path.dirname(path) or ".", exist_ok=True)
    with open(path, "w", encoding="utf8") as handle:
        handle.write(token)
    return token
