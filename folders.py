"""Read-only access to the user's own folders.

Only folders in data/folders.json (default: Documents, Desktop and Downloads under the home
folder) are readable. Paths are resolved before any check, so `..` segments and symlinks cannot
leave an allowed folder. Credential files and JARVIS's own folder are never read.
"""
import json, os, zipfile
import xml.etree.ElementTree as ET

from safety import inside_protected_reason, secret_path_reason

DEFAULT_FOLDER_NAMES = ("Documents", "Desktop", "Downloads")
MAX_READ_CHARS = 20000
MAX_DOCX_BYTES = 20 * 1024 * 1024
MAX_SEARCH_DEPTH = 4
MAX_SEARCH_FILES = 5000
MAX_LIST_ENTRIES = 500
MAX_QUERY_CHARS = 200
_W_NS = "{http://schemas.openxmlformats.org/wordprocessingml/2006/main}"


def _inside(path, root):
    try:
        return os.path.commonpath([os.path.normcase(path), os.path.normcase(root)]) == os.path.normcase(root)
    except ValueError:  # different drives
        return False


def configured_roots(data_dir, jarvis_root, home=None):
    """Folders JARVIS may read, as resolved paths. Anything inside JARVIS's own folder is dropped."""
    config = os.path.join(data_dir, "folders.json")
    if os.path.isfile(config):
        with open(config, encoding="utf-8") as f:
            candidates = [str(x) for x in json.load(f) if str(x).strip()]
    else:
        base = home or os.path.expanduser("~")
        candidates = [os.path.join(base, name) for name in DEFAULT_FOLDER_NAMES]
    roots = []
    for candidate in candidates:
        real = os.path.realpath(os.path.expandvars(os.path.expanduser(candidate)))
        if not os.path.isdir(real) or inside_protected_reason(real, [jarvis_root, data_dir]):
            continue
        if real not in roots:
            roots.append(real)
    return roots


def resolve_path(path, roots, protected):
    """Resolve a user path and confirm it sits inside an allowed folder and is not a secret."""
    real = os.path.realpath(os.path.expandvars(os.path.expanduser(str(path or "").strip())))
    if not any(_inside(real, root) for root in roots):
        raise PermissionError("That path is outside the folders JARVIS may read.")
    reason = secret_path_reason(os.path.normcase(real)) or inside_protected_reason(real, protected)
    if reason:
        raise ValueError(reason)
    return real


def list_folder(path, roots, protected):
    folder = resolve_path(path, roots, protected)
    if not os.path.isdir(folder):
        raise NotADirectoryError("Not a folder: " + str(path))
    entries = []
    for name in sorted(os.listdir(folder), key=str.lower):
        full = os.path.join(folder, name)
        try:
            real = resolve_path(full, roots, protected)
        except (PermissionError, ValueError):
            continue  # hidden: outside the roots, a symlink out, or a secret
        entries.append({"name": name, "is_dir": os.path.isdir(real),
                        "size": None if os.path.isdir(real) else os.path.getsize(real)})
        if len(entries) >= MAX_LIST_ENTRIES:
            break
    return entries


def _docx_text(path):
    if os.path.getsize(path) > MAX_DOCX_BYTES:
        raise ValueError("That Word file is too large to read here.")
    with zipfile.ZipFile(path) as z:
        xml_bytes = z.read("word/document.xml")
    paragraphs = []
    for para in ET.fromstring(xml_bytes).iter(_W_NS + "p"):
        paragraphs.append("".join(t.text or "" for t in para.iter(_W_NS + "t")))
    return "\n".join(paragraphs)


def read_file(path, roots, protected):
    real = resolve_path(path, roots, protected)
    if not os.path.isfile(real):
        raise FileNotFoundError("Not a file: " + str(path))
    if real.lower().endswith(".docx"):
        text = _docx_text(real)
    else:
        with open(real, "rb") as f:
            raw = f.read(MAX_READ_CHARS * 4)
        if b"\x00" in raw:
            raise ValueError("This looks like a binary file, so it cannot be read as text.")
        text = raw.decode("utf-8", errors="replace")
    return {"name": os.path.basename(real), "text": text[:MAX_READ_CHARS],
            "truncated": len(text) > MAX_READ_CHARS}


def search_files(query, roots, protected, max_results=20):
    needle = " ".join(str(query or "").split()).lower()
    if not needle:
        raise ValueError("Search needs a file name to look for.")
    if len(needle) > MAX_QUERY_CHARS:
        raise ValueError("That search is too long.")
    max_results = max(1, min(int(max_results or 20), 100))
    hits, scanned = [], 0
    for root in roots:
        for dirpath, dirnames, filenames in os.walk(root, followlinks=False):
            depth = os.path.relpath(dirpath, root).count(os.sep)
            dirnames[:] = [d for d in dirnames
                           if depth < MAX_SEARCH_DEPTH and not secret_path_reason(os.path.normcase(os.path.join(dirpath, d)))]
            for name in filenames:
                scanned += 1
                if scanned > MAX_SEARCH_FILES:
                    return hits
                full = os.path.join(dirpath, name)
                if needle not in name.lower() or secret_path_reason(os.path.normcase(full)):
                    continue
                try:
                    real = resolve_path(full, roots, protected)
                except (PermissionError, ValueError):
                    continue
                hits.append({"name": name, "path": real, "size": os.path.getsize(real)})
                if len(hits) >= max_results:
                    return hits
    return hits
