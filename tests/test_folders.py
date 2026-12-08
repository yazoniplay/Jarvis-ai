"""Read-only folder access: allowed roots only, no traversal, no symlink escape, no secret files."""
import io, os, sys, tempfile, unittest, zipfile

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
import folders  # noqa: E402


class FolderTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.home = os.path.join(self.tmp, "home")
        self.jarvis = os.path.join(self.tmp, "jarvis")
        self.data = os.path.join(self.jarvis, "data")
        for d in (self.home, self.jarvis, self.data):
            os.makedirs(d)
        self.docs = os.path.join(self.home, "Documents")
        os.makedirs(self.docs)
        self.outside = os.path.join(self.tmp, "outside")
        os.makedirs(self.outside)
        with open(os.path.join(self.outside, "secret_plan.txt"), "w") as f:
            f.write("outside the allowed roots")

    def roots(self):
        return folders.configured_roots(self.data, self.jarvis, home=self.home)

    def protected(self):
        return [self.jarvis, self.data]

    def test_defaults_are_existing_home_folders(self):
        os.makedirs(os.path.join(self.home, "Downloads"))
        roots = self.roots()
        self.assertEqual(sorted(os.path.basename(r) for r in roots), ["Documents", "Downloads"])

    def test_roots_inside_jarvis_are_dropped(self):
        with open(os.path.join(self.data, "folders.json"), "w") as f:
            f.write('["%s", "%s"]' % (self.jarvis.replace("\\", "/"), self.docs.replace("\\", "/")))
        self.assertEqual(folders.configured_roots(self.data, self.jarvis, home=self.home),
                         [os.path.realpath(self.docs)])

    def test_reads_a_text_file_inside_a_root(self):
        p = os.path.join(self.docs, "notes.txt")
        with open(p, "w", encoding="utf-8") as f:
            f.write("hello there")
        result = folders.read_file(p, self.roots(), self.protected())
        self.assertEqual(result["text"], "hello there")
        self.assertFalse(result["truncated"])

    def test_long_text_is_capped(self):
        p = os.path.join(self.docs, "long.txt")
        with open(p, "w", encoding="utf-8") as f:
            f.write("a" * (folders.MAX_READ_CHARS + 500))
        result = folders.read_file(p, self.roots(), self.protected())
        self.assertEqual(len(result["text"]), folders.MAX_READ_CHARS)
        self.assertTrue(result["truncated"])

    def test_refuses_a_file_outside_the_roots(self):
        with self.assertRaises(PermissionError):
            folders.read_file(os.path.join(self.outside, "secret_plan.txt"), self.roots(), self.protected())

    def test_refuses_dot_dot_traversal(self):
        sneaky = os.path.join(self.docs, "..", "..", "outside", "secret_plan.txt")
        with self.assertRaises(PermissionError):
            folders.read_file(sneaky, self.roots(), self.protected())

    def test_refuses_a_symlink_that_points_outside(self):
        link = os.path.join(self.docs, "link.txt")
        try:
            os.symlink(os.path.join(self.outside, "secret_plan.txt"), link)
        except (OSError, NotImplementedError):
            self.skipTest("symlinks need extra privileges on this system")
        with self.assertRaises(PermissionError):
            folders.read_file(link, self.roots(), self.protected())

    def test_refuses_secret_named_files_and_credential_folders(self):
        for name in (".env", "id_rsa", "passwords.txt", "server.pem"):
            p = os.path.join(self.docs, name)
            with open(p, "w") as f:
                f.write("x")
            with self.subTest(name=name), self.assertRaises(ValueError):
                folders.read_file(p, self.roots(), self.protected())
        ssh = os.path.join(self.docs, ".ssh")
        os.makedirs(ssh)
        with open(os.path.join(ssh, "config"), "w") as f:
            f.write("x")
        with self.assertRaises(ValueError):
            folders.read_file(os.path.join(ssh, "config"), self.roots(), self.protected())

    def test_refuses_binary_files(self):
        p = os.path.join(self.docs, "photo.bin")
        with open(p, "wb") as f:
            f.write(b"\x00\x01\x02binary")
        with self.assertRaises(ValueError):
            folders.read_file(p, self.roots(), self.protected())

    def test_reads_text_from_a_docx(self):
        p = os.path.join(self.docs, "letter.docx")
        buf = io.BytesIO()
        with zipfile.ZipFile(buf, "w") as z:
            z.writestr("word/document.xml",
                       '<w:document xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main"><w:body><w:p><w:r><w:t>Dear Sam,</w:t></w:r></w:p>'
                       '<w:p><w:r><w:t>See you Monday.</w:t></w:r></w:p></w:body></w:document>')
        with open(p, "wb") as f:
            f.write(buf.getvalue())
        result = folders.read_file(p, self.roots(), self.protected())
        self.assertIn("Dear Sam,", result["text"])
        self.assertIn("See you Monday.", result["text"])

    def test_list_folder_hides_secret_entries(self):
        for name in ("report.txt", ".env"):
            with open(os.path.join(self.docs, name), "w") as f:
                f.write("x")
        names = [e["name"] for e in folders.list_folder(self.docs, self.roots(), self.protected())]
        self.assertEqual(names, ["report.txt"])

    def test_search_finds_by_name_and_skips_secrets(self):
        sub = os.path.join(self.docs, "projects")
        os.makedirs(sub)
        for path in (os.path.join(sub, "Budget2026.csv"), os.path.join(sub, "budget_password.txt"), os.path.join(self.docs, "notes.txt")):
            with open(path, "w") as f:
                f.write("x")
        hits = folders.search_files("budget", self.roots(), self.protected())
        self.assertEqual([os.path.basename(h["path"]) for h in hits], ["Budget2026.csv"])

    def test_search_respects_the_result_limit(self):
        for i in range(10):
            with open(os.path.join(self.docs, "tax_%d.txt" % i), "w") as f:
                f.write("x")
        self.assertEqual(len(folders.search_files("tax", self.roots(), self.protected(), max_results=3)), 3)


if __name__ == "__main__":
    unittest.main()
