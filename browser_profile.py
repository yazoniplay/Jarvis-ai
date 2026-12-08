"""Open URLs in a dedicated Chrome profile when JARVIS_BROWSER_PROFILE is set.

Use a separate profile that holds only the sign-ins JARVIS needs (for example YouTube Studio), so
the browsing you do yourself is not exposed to automation. Create the profile in Chrome first.
When the setting is set and Chrome cannot be found, opening fails. It never falls back to the
default browser, because the user asked for the dedicated profile.
"""
import ntpath, os, re, subprocess
from urllib.parse import urlparse

_PROFILE_NAME = re.compile(r"^[A-Za-z0-9][A-Za-z0-9 _().\-]{0,63}$")


def validate_profile_name(name):
    text = str(name or "").strip()
    if not _PROFILE_NAME.match(text):
        raise ValueError("JARVIS_BROWSER_PROFILE must be a Chrome profile name such as 'JARVIS' or 'Profile 2' "
                         "(letters, digits, spaces, _ - ( ) and at most 64 characters).")
    return text


def find_chrome(env=os.environ, exists=os.path.isfile):
    relative = ntpath.join("Google", "Chrome", "Application", "chrome.exe")
    candidates = []
    for var in ("ProgramFiles", "ProgramFiles(x86)"):
        if env.get(var):
            candidates.append(ntpath.join(env[var], relative))
    if env.get("LOCALAPPDATA"):
        candidates.append(ntpath.join(env["LOCALAPPDATA"], relative))
    return next((path for path in candidates if exists(path)), None)


def open_with_profile(url, profile, chrome_path=None, popen=subprocess.Popen):
    parts = urlparse(str(url or ""))
    if parts.scheme not in ("http", "https") or not parts.netloc:
        raise ValueError("Only http:// and https:// URLs can be opened.")
    name = validate_profile_name(profile)
    chrome = chrome_path or find_chrome()
    if not chrome:
        raise RuntimeError("Chrome was not found. Install Chrome, or clear JARVIS_BROWSER_PROFILE to use your default browser.")
    popen([chrome, "--profile-directory=" + name, "--new-window", url], close_fds=True)
    return chrome
