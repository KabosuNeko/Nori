"""Language, titles, contents and page direction."""

import unittest
from unittest import mock

from helpers import BookCase, make_book, page, read_zip

from nori import epub, localize


class TestLocalizeTitle(unittest.TestCase):
    def test_volume_markers(self):
        self.assertEqual(localize.localize_title("EXP Is Golden: Volume 1"), "EXP Is Golden: Tập 1")
        self.assertEqual(localize.localize_title("My Book Vol. 3"), "My Book Tập 3")
        self.assertEqual(localize.localize_title("My Book vol. 3"), "My Book Tập 3")
        self.assertEqual(localize.localize_title("小説 第2巻"), "小説 Tập 2")
        self.assertEqual(localize.localize_title("凡人修仙传 第2卷"), "凡人修仙传 Tập 2")

    def test_keeps_series_name(self):
        self.assertEqual(localize.localize_title("The Pale Woman"), "The Pale Woman")
        self.assertEqual(localize.localize_title("Untitled"), "Untitled")


class TestLabels(unittest.TestCase):
    def test_exact_match_wins(self):
        en2vi = {"Cover": "Bìa", "Chapter 1: Leah": "Chương 1: Rhea"}
        self.assertEqual(localize.localize_label("Cover", en2vi), "Bìa")

    def test_chapter_number_fallback(self):
        en2vi = {"Chapter 1: Leah": "Chương 1: Rhea"}
        self.assertEqual(localize.localize_label("Chapter 1: Rhea", en2vi), "Chương 1: Rhea")
        self.assertEqual(localize.localize_label("第一章", {}), "Chương 1")
        self.assertEqual(localize.localize_label("第 3 章", {}), "Chương 3")

    def test_chapter_title_is_kept_without_a_translated_toc(self):
        for label, want in (
            ("Chapter 1: The Beginning", "Chương 1: The Beginning"),
            ("Chapter 1 - The Beginning", "Chương 1: The Beginning"),
            ("Chapter 1 The Beginning", "Chương 1: The Beginning"),
            ("Chapter 1. The Beginning", "Chương 1: The Beginning"),
            ("Chapter 1.5: Interlude", "Chương 1.5: Interlude"),
            ("Chapter 1", "Chương 1"),
            ("Chapter 1:", "Chương 1"),
            ("第1章 始まり", "Chương 1: 始まり"),
            ("第1章：始まり", "Chương 1: 始まり"),
            ("第1章", "Chương 1"),
            ("第一章 开始", "Chương 1: 开始"),
            ("第十二章-开始", "Chương 12: 开始"),
            ("第十二章", "Chương 12"),
        ):
            with self.subTest(label):
                self.assertEqual(localize.localize_label(label, {}), want)
        translated = {"Chapter 1: Leah": "Chương 1: Khởi đầu"}
        for label in ("Chapter 1: Rhea", "第一章 开始"):
            self.assertEqual(localize.localize_label(label, translated), "Chương 1: Khởi đầu")

    def test_fallback_table_and_keep(self):
        self.assertEqual(localize.localize_label("Map", {}), "Bản đồ")
        self.assertEqual(localize.localize_label("目录", {}), "Mục lục")
        self.assertEqual(localize.localize_label("Weird Label", {}), "Weird Label")


class TestBook(BookCase):
    """The whole package, as the last step of a run sees it."""

    def book(self, extra=None, opf=lambda text: text):
        make_book(self.dir / "a.epub")
        text = (
            read_zip(self.dir / "a.epub")["OEBPS/content.opf"]
            .decode()
            .replace("Sample Novel", "EXP Is Golden: Volume 1")
        )
        make_book(self.dir / "a.epub", extra={"OEBPS/content.opf": opf(text).encode(), **(extra or {})})
        return epub.read_epub(self.dir / "a.epub")

    NCX = (
        '<ncx xmlns="http://www.daisy.org/z3986/2005/ncx/">'
        "<docTitle><text>EXP Is Golden: Volume 1</text></docTitle><navMap>"
        + "".join(
            f"<navPoint><navLabel><text>{t}</text></navLabel></navPoint>"
            for t in ("Cover", "Chapter 1: Leah", "Chapter 1.5: Tea", "Copyright")
        )
        + "</navMap></ncx>"
    )

    def test_language_titles_and_contents(self):
        book = self.book({"OEBPS/toc.ncx": self.NCX.encode()})
        localize.localize_book(book, {})
        opf, ncx, nav = (book["entries"]["OEBPS/" + n].decode() for n in ("content.opf", "toc.ncx", "nav.xhtml"))
        self.assertIn(">vi<", opf)
        for text in (opf, ncx):
            self.assertIn("EXP Is Golden: Tập 1", text)
        for label in ("Bìa", "Chương 1: Leah", "Chương 1.5: Tea", "Bản quyền"):
            self.assertIn(f">{label}<", ncx)
        self.assertIn('href="chap1.xhtml"', nav)

    def test_words_of_a_translated_contents_page_win(self):
        before = "<ol><li><a href='a'>Chapter 1: Leah</a></li><li><a href='b'>Tea</a></li></ol>"
        after = "<ol><li><a href='a'>Chương 1: Rhea</a></li><li><a href='b'>Trà</a></li></ol>"
        book = self.book({"OEBPS/toc.ncx": self.NCX.encode(), "OEBPS/toc.xhtml": page(before).encode()})
        book["spine"].append("OEBPS/toc.xhtml")
        localize.localize_book(book, {"OEBPS/toc.xhtml": page(after)})
        ncx = book["entries"]["OEBPS/toc.ncx"].decode()
        self.assertIn(">Chương 1: Rhea<", ncx)
        self.assertIn(">Chương 1.5: Tea<", ncx)  # its own chapter, not chapter 1

    def test_unreadable_contents_file_is_left_alone(self):
        book = self.book({"OEBPS/toc.ncx": b"<ncx><broken>"})
        with mock.patch("sys.stderr") as err:
            localize.localize_book(book, {})
        self.assertEqual(book["entries"]["OEBPS/toc.ncx"], b"<ncx><broken>")
        self.assertTrue(err.write.called)

    def test_vertical_book_becomes_horizontal_once(self):
        def rtl(text):
            return text.replace("<spine>", '<spine page-progression-direction="rtl">')

        vertical = b"html { writing-mode: vertical-rl; }"
        for extra, opf, changed in (
            ({"OEBPS/style.css": vertical}, rtl, True),
            ({}, rtl, True),
            ({"OEBPS/style.css": vertical}, str, True),
            ({}, str, False),
            ({"OEBPS/x.xhtml": b"<p style='writing-mode: vertical-rl'>x</p>"}, str, True),
        ):
            book = self.book(extra, opf)
            for _ in range(2):
                localize.localize_book(book, {})
            css = book["entries"]["OEBPS/style.css"].decode()
            self.assertEqual(css.count(localize.VERTICAL_CSS_MARKER), int(changed))
            self.assertNotIn('"rtl"', book["entries"]["OEBPS/content.opf"].decode())


if __name__ == "__main__":
    unittest.main()
