"""Lint findings: what is damage, what is only a doubt."""

import unittest

from helpers import BookCase

from nori.check import high, lint_book, lint_chapter, technical
from nori.files import read_json, write_text
from nori.support import parse_glossary


def kinds(source, translation, src="en", glossary="", **options):
    return [(f.severity, f.type) for f in lint_chapter(source, translation, src, parse_glossary(glossary), **options)]


class TestDamage(unittest.TestCase):
    def test_lost_parts(self):
        for source, translation, kind in (
            ("<p>One.</p><p>Two.</p>", "<p>Một.</p>", "STRUCTURE"),
            ("<p>One.</p>", "<p></p>", "STRUCTURE"),
            ("<p>a<br/>b.</p>", "<p>a b.</p>", "STRUCTURE"),
            ('<p>Aa <a id="x" href="#y">b</a>.</p>', '<p>Bb <a href="#y">c</a>.</p>', "STRUCTURE"),
            ('<p>Look <img src="a.jpg"/> here.</p>', "<p>Nhìn đây.</p>", "IMAGE_MISSING"),
            ("<p>A.</p><p>* * *</p>", "<p>A.</p><p>hết.</p>", "SCENE_MARKER"),
            ("<p>Use leaked here.</p>", "<p>[[i]] leaked [[/i]].</p>", "LEAK"),
            ("<p>He left.</p>", "<p>[NGỮ CẢNH TRƯỚC: x] Anh đi.</p>", "LEAK"),
            ("<p>The night was long and cold.</p>", "<p>The night was long and cold.</p>", "UNTRANSLATED"),
        ):
            with self.subTest(translation):
                self.assertIn(("HIGH", kind), kinds(source, translation))

    def test_foreign_script_left_in_the_translation(self):
        for rest in ("こ", "한", "你", "Я"):
            self.assertEqual(kinds("<p>Hello.</p>", f"<p>Chào {rest}.</p>"), [("HIGH", "UNTRANSLATED")])

    def test_every_damaged_block_is_named(self):
        page = "<p>The night was long and cold.</p><p>Ok.</p><p>Nobody came to the door.</p>"
        self.assertEqual([f.block for f in technical(lint_chapter(page, page))], [0, 2])

    def test_brackets_of_the_book_are_not_a_leak(self):
        self.assertEqual(kinds("<p>Use [[Quest]] now.</p>", "<p>Dùng [[Quest]] ngay.</p>"), [])

    def test_readings_do_not_count_as_text(self):
        source = "<p><ruby>約束<rt>やくそく</rt></ruby>を守る。</p>"
        self.assertEqual(kinds(source, "<p>Giữ kín.</p>", "ja", "約束を守る\tgiữ lời hứa"), [("HIGH", "GLOSSARY")])


class TestDoubts(unittest.TestCase):
    def test_glossary(self):
        source, translation = "<p>The Hero meets the Villain.</p>", "<p>Người hùng gặp Kẻ xấu.</p>"
        for line, found in (
            ("Hero\tAnh hùng", [("HIGH", "GLOSSARY")]),
            ("Hero\tAnh hùng\tpreferred", [("LOW", "GLOSSARY")]),
            ("Hero\tAnh hùng\tcontext_dependent", []),
            ("Hero\tngười hùng", []),
            ("Queen\tNữ hoàng", []),
            ("Villain\tKẻ xấu|Tên xấu\tforbidden", [("HIGH", "GLOSSARY")]),
        ):
            self.assertEqual(kinds(source, translation, glossary=line), found, line)

    def test_length_against_the_rest_of_the_book(self):
        source, short = "<p>" + "word " * 59 + "end.</p>", "<p>" + "từ " * 30 + "hết.</p>"
        self.assertEqual(kinds(source, short, usual_ratio=1.2), [("HIGH", "LENGTH")])
        self.assertEqual(kinds(source, short), [])

    def test_ending_quotes_and_repeats(self):
        self.assertEqual(kinds("<p>This ends here.</p>", "<p>Câu này kết thúc</p>"), [("HIGH", "TRUNCATION")])
        self.assertEqual(kinds("<p>“Go.”</p>", "<p>“Đi.</p>"), [("LOW", "QUOTE")])
        line = "<p>Một câu đủ dài để thấy là bị lặp lại.</p>"
        self.assertEqual(kinds("<p>One line here.</p><p>Two line here.</p>", line * 2), [("LOW", "DUPLICATE")])

    def test_stiff_phrases_but_not_ordinary_grammar(self):
        self.assertEqual(kinds("<p>He spoke.</p>", "<p>Anh nói một cách nhẹ nhàng.</p>"), [("LOW", "STYLE")])
        for fine in (
            "Cô không thể mở cửa được.",
            "Sự xuất hiện của anh làm cô ngạc nhiên.",
            "Những điều cô biết là đúng.",
        ):
            self.assertEqual(kinds("<p>She knew things.</p>", f"<p>{fine}</p>"), [], fine)

    def test_only_provable_damage_is_technical(self):
        findings = lint_chapter("<p>The Hero left.</p>", "<p>Anh đi</p>", "en", parse_glossary("Hero\tAnh hùng"))
        self.assertEqual((len(high(findings)), technical(findings)), (2, []))


class TestBook(BookCase):
    def test_usual_length_comes_from_the_story_and_reports_are_saved(self):
        text = "<p>" + "word " * 60 + "end.</p>"
        job = self.job(*[text] * 4)
        for doc, times in zip(job.book["spine"], (60, 60, 60, 20), strict=True):
            write_text(job.cache_dir / f"{doc}.html", "<p>" + "chữ " * times + "hết.</p>")
        found = lint_book(job.book, job.cache_dir, "en", [])
        self.assertEqual([[f.type for f in found[doc]] for doc in job.book["spine"]], [[], [], [], ["LENGTH"]])
        self.assertEqual(read_json(job.cache_dir / "c4.lint.json")["high"], 1)


if __name__ == "__main__":
    unittest.main()
