"""Search-in-app URLs and public-only page fetching.

web_fetch refuses any address that is not public: loopback, private, link-local, multicast and
reserved ranges, including IPv4 addresses wrapped as IPv6. Every redirect hop is checked again, and
the number of hops, the body size and the text length are capped.

Known limit: the address is checked when resolved, then the connection resolves the name again. A
DNS server that changes its answer in between could still reach a private address.
"""
import html.parser, ipaddress, json, os, re, socket, urllib.error, urllib.parse, urllib.request

SEARCH_APPS = {
    "youtube": "https://www.youtube.com/results?search_query={q}",
    "google": "https://www.google.com/search?q={q}",
    "maps": "https://www.google.com/maps/search/{q}",
    "wikipedia": "https://en.wikipedia.org/w/index.php?search={q}",
    "spotify": "spotify:search:{q}",
}
ALLOWED_TEMPLATE_SCHEMES = ("http", "https", "spotify")
MAX_QUERY_CHARS = 200
MAX_REDIRECTS = 5
MAX_BYTES = 1_000_000
MAX_TEXT_CHARS = 8000
TIMEOUT_SECONDS = 10
TEXT_TYPES = ("text/html", "text/plain", "application/xhtml+xml")
REDIRECT_CODES = (301, 302, 303, 307, 308)


def load_search_apps(data_dir):
    """Built-in search templates, overridden by data/searches.json when it exists."""
    apps = dict(SEARCH_APPS)
    path = os.path.join(data_dir, "searches.json")
    if os.path.isfile(path):
        with open(path, encoding="utf-8") as f:
            apps.update({str(k).strip().lower(): str(v) for k, v in json.load(f).items()})
    return apps


def build_search_url(app, query, data_dir):
    apps = load_search_apps(data_dir)
    key = str(app or "").strip().lower()
    if key not in apps:
        raise ValueError("Unknown search app. Known apps: " + ", ".join(sorted(apps)) + ".")
    words = " ".join(str(query or "").split())
    if not words:
        raise ValueError("Search needs something to look for.")
    if len(words) > MAX_QUERY_CHARS:
        raise ValueError("That search is too long.")
    template = apps[key]
    if template.split(":", 1)[0].lower() not in ALLOWED_TEMPLATE_SCHEMES:
        raise ValueError("That search template uses a scheme JARVIS does not open.")
    return template.replace("{q}", urllib.parse.quote(words, safe=""))


def is_public_ip(address):
    try:
        ip = ipaddress.ip_address(str(address))
    except ValueError:
        return False
    if ip.version == 6 and ip.ipv4_mapped is not None:
        ip = ip.ipv4_mapped
    return bool(ip.is_global and not ip.is_multicast and not ip.is_loopback and not ip.is_link_local)


def resolve_host(host):
    infos = socket.getaddrinfo(host, None)
    return sorted({info[4][0] for info in infos})


def _check_public_url(url):
    parts = urllib.parse.urlparse(url)
    if parts.scheme not in ("http", "https") or not parts.hostname:
        raise ValueError("Only public http and https pages can be read.")
    if parts.username or parts.password:
        raise ValueError("Links with a user name or password are refused.")
    try:
        addresses = resolve_host(parts.hostname)
    except OSError:
        raise ValueError("That host name could not be resolved.")
    if not addresses or not all(is_public_ip(a) for a in addresses):
        raise ValueError("That address is not a public internet address, so it was not read.")


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None  # the caller follows redirects itself, so every hop is checked


_OPENER = urllib.request.build_opener(_NoRedirect)


def _open_once(url, timeout=TIMEOUT_SECONDS):
    """One request with no redirects. Returns (status, location, content_type, body)."""
    req = urllib.request.Request(url, headers={"User-Agent": "JARVIS-web-fetch/1.0",
                                               "Accept": "text/html,text/plain;q=0.9,*/*;q=0.1"})
    try:
        with _OPENER.open(req, timeout=timeout) as r:
            return r.status, None, r.headers.get("Content-Type", ""), r.read(MAX_BYTES)
    except urllib.error.HTTPError as e:
        return e.code, e.headers.get("Location"), e.headers.get("Content-Type", ""), b""


class _TextExtractor(html.parser.HTMLParser):
    SKIP = {"script", "style", "noscript", "template"}

    def __init__(self):
        super().__init__()
        self.parts, self._skip = [], 0

    def handle_starttag(self, tag, attrs):
        if tag in self.SKIP:
            self._skip += 1

    def handle_endtag(self, tag):
        if tag in self.SKIP and self._skip:
            self._skip -= 1

    def handle_data(self, data):
        if not self._skip:
            self.parts.append(data)


def _html_to_text(body):
    parser = _TextExtractor()
    parser.feed(body.decode("utf-8", errors="replace"))
    return re.sub(r"\s+", " ", " ".join(parser.parts)).strip()


def fetch_public_text(url, max_redirects=MAX_REDIRECTS, timeout=TIMEOUT_SECONDS):
    current = str(url or "").strip()
    for _hop in range(max_redirects + 1):
        _check_public_url(current)
        status, location, content_type, body = _open_once(current, timeout)
        if status in REDIRECT_CODES:
            if not location:
                raise ValueError("The page redirected without saying where to.")
            current = urllib.parse.urljoin(current, location)
            continue
        if status >= 400:
            raise ValueError("The page returned HTTP %d." % status)
        media_type = content_type.split(";")[0].strip().lower()
        if media_type not in TEXT_TYPES:
            raise ValueError("Only text pages can be read; this one is %s." % (media_type or "of unknown type"))
        if media_type == "text/plain":
            text = re.sub(r"\s+", " ", body.decode("utf-8", errors="replace")).strip()
        else:
            text = _html_to_text(body)
        return {"url": current, "text": text[:MAX_TEXT_CHARS], "truncated": len(text) > MAX_TEXT_CHARS}
    raise ValueError("Too many redirects.")
