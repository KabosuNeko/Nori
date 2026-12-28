"""Reading and writing the package."""

import errno
import os
import stat
import tempfile
import unittest
import zipfile
from unittest import mock

from sample import make_sample

from nori import epub, files


class TestEpubRoundTrip(unittest.TestCase):
    def test_read_write_roundtrip(self):
        with tempfile.TemporaryDirectory() as tmp:
            samp = os.path.join(tmp, "s.epub")
            make_sample(samp, "en")
            book = epub.read_epub(samp)
            self.assertEqual(len(book["spine"]), 2)
            out = os.path.join(tmp, "out.epub")
            epub.write_epub(book, out, {})
            with zipfile.ZipFile(out) as z:
                self.assertIsNone(z.testzip())
                self.assertEqual(z.namelist()[0], "mimetype")

    def test_zh_sample_reads(self):
        with tempfile.TemporaryDirectory() as tmp:
            samp = os.path.join(tmp, "zh.epub")
            make_sample(samp, "zh")
            book = epub.read_epub(samp)
            self.assertEqual(len(book["spine"]), 2)
            chap1 = book["entries"]["OEBPS/chap1.xhtml"].decode("utf-8")
            self.assertIn("第一章", chap1)
            self.assertIn("清晨", chap1)

    def test_percent_encoded_opf_href_resolves(self):
        container = (
            "<?xml version='1.0' encoding='utf-8'?>\n"
            "<container version='1.0' xmlns='urn:oasis:names:tc:opendocument:xmlns:container'>"
            "<rootfiles><rootfile full-path='OEBPS/content.opf' "
            "media-type='application/oebps-package+xml'/></rootfiles></container>"
        )
        opf = (
            "<?xml version='1.0' encoding='utf-8'?>\n"
            "<package xmlns='http://www.idpf.org/2007/opf' version='3.0'>"
            "<metadata xmlns:dc='http://purl.org/dc/elements/1.1/'>"
            "<dc:title>T</dc:title><dc:language>en</dc:language></metadata>"
            "<manifest><item id='c1' href='chapter%201.xhtml' "
            "media-type='application/xhtml+xml'/></manifest>"
            "<spine><itemref idref='c1'/></spine></package>"
        )
        with tempfile.TemporaryDirectory() as tmp:
            path = os.path.join(tmp, "space.epub")
            with zipfile.ZipFile(path, "w") as z:
                z.writestr(
                    zipfile.ZipInfo("mimetype", (1980, 1, 1, 0, 0, 0)),
                    "application/epub+zip",
                    compress_type=zipfile.ZIP_STORED,
                )
                z.writestr("META-INF/container.xml", container)
                z.writestr("OEBPS/content.opf", opf)
                z.writestr("OEBPS/chapter 1.xhtml", "<html><body><p>Hi</p></body></html>")
            book = epub.read_epub(path)
            self.assertEqual(book["spine"], ["OEBPS/chapter 1.xhtml"])
            self.assertEqual(epub.structure_problems(path), [])


class TestWrites(unittest.TestCase):
    def test_atomic_write_retries_transient_replace_lock(self):
        real_replace = os.replace
        calls = []

        def flaky(src, dst):
            calls.append((src, dst))
            if len(calls) == 1:
                raise PermissionError("locked by antivirus")
            return real_replace(src, dst)

        os.replace = flaky
        try:
            with tempfile.TemporaryDirectory() as tmp:
                path = os.path.join(tmp, "out.txt")
                files.write_text(path, "hello")
                self.assertEqual(open(path, encoding="utf-8").read(), "hello")
                self.assertFalse(any(n.startswith(".tmp-") for n in os.listdir(tmp)))
        finally:
            os.replace = real_replace
        self.assertEqual(len(calls), 2)

    def test_a_disk_error_after_the_rename_is_the_error_reported(self):
        """Removing the temporary file, already renamed, used to raise FileNotFoundError over it."""
        real_fsync = os.fsync

        def fsync(fd):
            if stat.S_ISDIR(os.fstat(fd).st_mode):
                raise OSError(errno.EIO, "disk error")
            real_fsync(fd)

        with tempfile.TemporaryDirectory() as tmp, mock.patch.object(os, "fsync", fsync):
            path = os.path.join(tmp, "out.txt")
            with self.assertRaisesRegex(OSError, "disk error"):
                files.write_text(path, "hello")
            self.assertEqual(os.listdir(tmp), ["out.txt"])

    def test_epub_validator_and_atomic_write_reject_broken_book(self):
        with tempfile.TemporaryDirectory() as tmp:
            samp = os.path.join(tmp, "s.epub")
            make_sample(samp, "en")
            self.assertEqual(epub.structure_problems(samp), [])
            bad = epub.read_epub(samp)
            del bad["entries"]["OEBPS/chap1.xhtml"]
            out = os.path.join(tmp, "bad.epub")
            with self.assertRaises(ValueError):
                epub.write_epub(bad, out, {})
            self.assertFalse(os.path.exists(out))
            self.assertFalse(any(n.startswith(".tmp-epub-") for n in os.listdir(tmp)))

    def test_not_an_epub_says_what_is_missing(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = os.path.join(tmp, "a.epub")
            for name, data, reason in (
                ("x", "", "META-INF/container.xml"),
                ("META-INF/container.xml", "<a/>", "OPF"),
                ("META-INF/container.xml", "<a", "hỏng"),
                ("META-INF/container.xml", "<c><rootfile full-path='b.opf'/></c>", "b.opf"),
            ):
                with zipfile.ZipFile(path, "w") as z:
                    z.writestr(name, data)
                with self.assertRaisesRegex(ValueError, reason):
                    epub.read_epub(path)
                self.assertRegex(" ".join(epub.structure_problems(path)), reason)

    def test_utf8_pages_keep_their_bytes(self):
        data = "<p>\u00e9</p>".encode()
        book = {"entries": {"a.xhtml": data}, "spine": ["a.xhtml"]}
        epub.normalize_encoding(book)
        self.assertIs(book["entries"]["a.xhtml"], data)

    def test_a_file_that_is_not_a_zip_is_a_value_error(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = os.path.join(tmp, "a.epub")
            with open(path, "w") as f:
                f.write("khong phai zip")
            with self.assertRaisesRegex(ValueError, "zip"):
                epub.read_epub(path)

    def test_links_never_leave_the_book(self):
        for base, href, name in (
            ("OEBPS", "a%20b.xhtml#x", "OEBPS/a b.xhtml"),
            ("OEBPS/t", "../i/./a.png", "OEBPS/i/a.png"),
            ("", "../../a", "a"),
            ("OEBPS", "/a", "OEBPS/a"),
        ):
            self.assertEqual(epub.resolve_href(base, href), name)


if __name__ == "__main__":
    unittest.main()
