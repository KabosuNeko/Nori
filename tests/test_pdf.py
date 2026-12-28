"""PDF to EPUB, with its two libraries stubbed out."""
import contextlib
import io
import os
import tempfile
import types
import unittest
from unittest import mock


class TestPdf2EpubSplit(unittest.TestCase):
    """The PDF bookmark split, with its PDF/EPUB deps stubbed (not in CI)."""

    def setUp(self):
        import importlib
        import sys
        stubs = {"pymupdf": types.ModuleType("pymupdf"),
                 "ebooklib": types.ModuleType("ebooklib")}
        stubs["ebooklib"].epub = types.ModuleType("epub")
        self._saved = {k: sys.modules.get(k) for k in stubs}
        sys.modules.update(stubs)
        sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
        self.p2e = importlib.import_module("nori.pdf")

    def tearDown(self):
        import sys
        sys.path.pop(0)
        for k, v in self._saved.items():
            if v is None:
                sys.modules.pop(k, None)
            else:
                sys.modules[k] = v
        sys.modules.pop("nori.pdf", None)

    def test_blank_page_does_not_shift_chapters(self):
        # PDF page 2 is blank; chapter 2 bookmark points at PDF page 4.
        pages = self.p2e.strip_repeated_lines(["Preface", "", "Ch1 text", "Ch2 text"])
        toc = [[1, "One", 3], [2, "sub", 3], [1, "Two", 4]]
        chapters = self.p2e.split_by_toc(toc, pages)
        self.assertEqual([c[0] for c in chapters], ["Mở đầu", "One", "Two"])
        self.assertEqual(chapters[1][1], ["Ch1 text"])
        self.assertEqual(chapters[2][1], ["Ch2 text"])

    def test_out_of_order_bookmarks_do_not_repeat_pages(self):
        chapters = self.p2e.split_by_toc([[1, "A", 4], [1, "B", 2]], ["1", "2", "3", "4"])
        self.assertEqual(chapters, [("Mở đầu", ["1"]), ("B", ["2", "3"]), ("A", ["4"])])

    def test_each_honors_sort_date(self):
        done = []
        with tempfile.TemporaryDirectory() as tmp:
            for name, mtime in (("02.pdf", 200), ("10.pdf", 100)):
                path = os.path.join(tmp, name)
                open(path, "w").close()
                os.utime(path, (mtime, mtime))
            with mock.patch.object(self.p2e, "pdf_metadata", return_value={"title": "T", "author": ""}), \
                    mock.patch.object(self.p2e, "convert_single",
                                      side_effect=lambda p, *a, **k: done.append(os.path.basename(p))), \
                    contextlib.redirect_stdout(io.StringIO()):
                self.p2e.convert_each(tmp, "S", True, False)
        self.assertEqual(done, ["10.pdf", "02.pdf"])

    def test_no_bookmarks(self):
        self.assertEqual(self.p2e.split_by_toc([], ["a"]), [])

    def test_repeated_header_keeps_paragraph_breaks(self):
        pages = [f"Para {i} one\n\nPara {i} two\n\nFOOTER" for i in range(6)]
        out = self.p2e.strip_repeated_lines(pages)
        self.assertEqual(out[0].strip(), "Para 0 one\n\nPara 0 two")
        html = self.p2e.html_body(out[0])
        self.assertEqual(html.count("<p>"), 2)

    def test_short_pdf_strips_repeated_footer(self):
        pages = [f"Text {i}\n\nFOOTER" for i in range(4)]
        out = self.p2e.strip_repeated_lines(pages)
        self.assertTrue(all("FOOTER" not in page for page in out))

    def test_repeated_story_line_inside_pages_is_kept(self):
        """In a 3-page chapter a short reply seen on two pages is not a header."""
        page = "Series 1\nA{0}\nB{0}\n- Vâng.\nC{0}\nD{0}\n[site]"
        out = self.p2e.strip_repeated_lines([page.format(i) for i in range(3)])
        self.assertEqual(out[0], "A0\nB0\n- Vâng.\nC0\nD0")

    def test_html_body_escapes_text(self):
        self.assertEqual(self.p2e.html_body("A < B & C"), "<p>A &lt; B &amp; C</p>")

    def test_common_suffix_numbered_and_single_names(self):
        self.assertEqual(self.p2e.common_suffix(["Truyện A 01", "Truyện A 02"]),
                         "Truyện A")
        self.assertEqual(self.p2e.common_suffix(["Hồi 1 - Series", "Hồi 2 - Series"]),
                         "Series")
        self.assertEqual(self.p2e.common_suffix(["Series 1 - Chapter", "Series 2 - Chapter"]),
                         "Series")
        self.assertEqual(self.p2e.common_suffix(["Only One"]), "")
        # Generic chapter words and numeric-only tails are not series labels.
        self.assertEqual(self.p2e.common_suffix(["Hồi 1", "Hồi 2"]), "")
        self.assertEqual(self.p2e.common_suffix(["A 1", "B 1"]), "")
        self.assertEqual(self.p2e._strip_series_label("Hồi Thứ 1 (Nhất): A", "Hồi"),
                         "Hồi Thứ 1 (Nhất): A")
        self.assertEqual(self.p2e._strip_series_label("Series - Hồi 1", "Series"),
                         "Hồi 1")

    def test_make_cover_creates_missing_output_dir(self):
        old_render = self.p2e.render_cover

        def fake_render(pdf, png):
            with open(png, "wb") as f:
                f.write(b"png")
            return True

        self.p2e.render_cover = fake_render
        try:
            with tempfile.TemporaryDirectory() as tmp:
                out = os.path.join(tmp, "newdir", "book.epub")
                cover = self.p2e._make_cover("in.pdf", out)
                self.assertIsNotNone(cover)
                self.assertTrue(os.path.exists(cover))
                self.p2e._remove_cover(cover)
                self.assertFalse(os.path.exists(cover))
        finally:
            self.p2e.render_cover = old_render

    def test_build_epub_writes_atomically(self):
        mod = self.p2e.epub

        class FakeBook:
            def __init__(self):
                self.toc = ()
                self.spine = []
            def set_identifier(self, *_a): pass
            def set_title(self, *_a): pass
            def set_language(self, *_a): pass
            def add_author(self, *_a): pass
            def add_item(self, *_a): pass
            def set_cover(self, *_a): pass

        class FakeItem:
            def __init__(self, *a, **kw):
                self.content = ""
            def add_link(self, *a, **kw): pass

        mod.EpubBook = FakeBook
        mod.EpubItem = FakeItem
        mod.EpubHtml = FakeItem
        mod.EpubNcx = FakeItem
        mod.EpubNav = FakeItem
        mod.Link = lambda *a, **kw: None

        def boom(path, book, opts):
            with open(path, "wb") as f:
                f.write(b"partial")
            raise RuntimeError("write failed")

        mod.write_epub = boom
        with tempfile.TemporaryDirectory() as tmp:
            out = os.path.join(tmp, "out.epub")
            with open(out, "wb") as f:
                f.write(b"old")
            with self.assertRaises(RuntimeError):
                self.p2e.build_epub("T", "", [("Ch", ["text"])], None, out)
            with open(out, "rb") as f:
                self.assertEqual(f.read(), b"old")
            self.assertFalse(any(n.startswith(".tmp-epub-") for n in os.listdir(tmp)))
    def test_existing_files_are_never_written_over(self):
        with tempfile.TemporaryDirectory() as tmp:
            source = os.path.join(tmp, "01.pdf")
            os.symlink(source, os.path.join(tmp, "link.pdf"))
            for name in ("01.pdf", "S 1 - T.epub"):
                with open(os.path.join(tmp, name), "w") as f:
                    f.write("x")
            for argv in ([source, "-o", os.path.join(tmp, "link.pdf")], [tmp, "--each", "--series", "S"]):
                with mock.patch.object(self.p2e, "pdf_metadata", return_value={"title": "T", "author": ""}), \
                        self.assertRaisesRegex(SystemExit, "ghi đè|đã tồn tại"):
                    self.p2e.main(argv)


if __name__ == "__main__":
    unittest.main()
