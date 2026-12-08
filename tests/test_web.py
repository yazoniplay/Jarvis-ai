"""Search templates and public-only web fetching (SSRF protection)."""
import io, json, os, sys, tempfile, unittest
from unittest.mock import patch

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
import web  # noqa: E402


class SearchInAppTests(unittest.TestCase):
    def setUp(self):
        self.data = tempfile.mkdtemp()

    def test_youtube_query_is_url_encoded(self):
        url = web.build_search_url("youtube", "cats & dogs?", self.data)
        self.assertEqual(url, "https://www.youtube.com/results?search_query=cats%20%26%20dogs%3F")

    def test_unknown_app_is_refused(self):
        with self.assertRaises(ValueError):
            web.build_search_url("notarealapp", "x", self.data)

    def test_empty_and_overlong_queries_are_refused(self):
        with self.assertRaises(ValueError):
            web.build_search_url("google", "   ", self.data)
        with self.assertRaises(ValueError):
            web.build_search_url("google", "x" * (web.MAX_QUERY_CHARS + 1), self.data)

    def test_user_templates_in_data_override_defaults(self):
        with open(os.path.join(self.data, "searches.json"), "w") as f:
            json.dump({"wiki": "https://example.org/find?q={q}"}, f)
        self.assertEqual(web.build_search_url("wiki", "a b", self.data), "https://example.org/find?q=a%20b")
        self.assertEqual(web.build_search_url("youtube", "a", self.data).split("?")[0],
                         "https://www.youtube.com/results")

    def test_templates_must_be_http_or_a_plain_scheme(self):
        with open(os.path.join(self.data, "searches.json"), "w") as f:
            json.dump({"bad": "javascript:alert({q})"}, f)
        with self.assertRaises(ValueError):
            web.build_search_url("bad", "x", self.data)


class PublicIpTests(unittest.TestCase):
    def test_private_and_special_addresses_are_not_public(self):
        for ip in ("127.0.0.1", "10.1.2.3", "192.168.0.5", "172.16.9.9", "169.254.169.254",
                   "0.0.0.0", "224.0.0.1", "::1", "fc00::1", "fe80::1"):
            with self.subTest(ip=ip):
                self.assertFalse(web.is_public_ip(ip))

    def test_ordinary_addresses_are_public(self):
        self.assertTrue(web.is_public_ip("93.184.216.34"))
        self.assertTrue(web.is_public_ip("2606:2800:220:1:248:1893:25c8:1946"))


def fake_resolve(mapping):
    def resolve(host):
        if host not in mapping:
            raise OSError("no such host")
        return mapping[host]
    return resolve


class FetchPublicTests(unittest.TestCase):
    def fetch(self, url, responses, resolve_map=None):
        resolve_map = resolve_map or {"example.com": ["93.184.216.34"], "other.example": ["93.184.216.35"]}
        calls = []

        def once(u, timeout):
            calls.append(u)
            return responses.pop(0)
        with patch.object(web, "resolve_host", fake_resolve(resolve_map)), patch.object(web, "_open_once", once):
            try:
                return web.fetch_public_text(url), calls
            except Exception as exc:  # noqa: BLE001 - tests inspect the exception
                return exc, calls

    def test_rejects_non_http_schemes(self):
        for url in ("file:///etc/passwd", "ftp://example.com/x", "javascript:alert(1)"):
            with self.subTest(url=url):
                result, calls = self.fetch(url, [])
                self.assertIsInstance(result, ValueError)
                self.assertEqual(calls, [])

    def test_rejects_hosts_that_resolve_to_private_addresses(self):
        for ip in ("127.0.0.1", "10.0.0.7", "169.254.169.254"):
            with self.subTest(ip=ip):
                result, calls = self.fetch("http://internal.example/", [],
                                           {"internal.example": [ip]})
                self.assertIsInstance(result, ValueError)
                self.assertEqual(calls, [])

    def test_rejects_a_host_when_any_resolved_address_is_private(self):
        result, calls = self.fetch("http://mixed.example/", [],
                                   {"mixed.example": ["93.184.216.34", "10.0.0.1"]})
        self.assertIsInstance(result, ValueError)
        self.assertEqual(calls, [])

    def test_public_html_is_reduced_to_text_without_scripts(self):
        html = (b"<html><head><script>var x='hidden';</script><style>p{}</style></head>"
                b"<body><h1>Title</h1><p>Hello   world</p></body></html>")
        result, _ = self.fetch("https://example.com/a", [(200, None, "text/html; charset=utf-8", html)])
        self.assertIn("Title", result["text"])
        self.assertIn("Hello world", result["text"])
        self.assertNotIn("hidden", result["text"])
        self.assertEqual(result["url"], "https://example.com/a")

    def test_redirect_to_a_private_address_is_blocked(self):
        responses = [(302, "http://127.0.0.1/admin", "text/html", b"")]
        result, calls = self.fetch("https://example.com/start", responses)
        self.assertIsInstance(result, ValueError)
        self.assertEqual(calls, ["https://example.com/start"])

    def test_redirect_is_followed_when_the_target_is_public(self):
        responses = [(301, "https://other.example/final", "text/html", b""),
                     (200, None, "text/plain", b"done")]
        result, calls = self.fetch("https://example.com/start", responses)
        self.assertEqual(result["text"], "done")
        self.assertEqual(result["url"], "https://other.example/final")

    def test_redirect_chains_are_limited(self):
        responses = [(302, "https://example.com/%d" % i, "text/html", b"") for i in range(10)]
        result, calls = self.fetch("https://example.com/0", responses)
        self.assertIsInstance(result, ValueError)
        self.assertLessEqual(len(calls), web.MAX_REDIRECTS + 1)

    def test_binary_content_is_refused(self):
        result, _ = self.fetch("https://example.com/pic", [(200, None, "image/png", b"\x89PNG")])
        self.assertIsInstance(result, ValueError)

    def test_text_is_capped(self):
        body = b"a" * (web.MAX_TEXT_CHARS + 1000)
        result, _ = self.fetch("https://example.com/big", [(200, None, "text/plain", body)])
        self.assertEqual(len(result["text"]), web.MAX_TEXT_CHARS)
        self.assertTrue(result["truncated"])


if __name__ == "__main__":
    unittest.main()
