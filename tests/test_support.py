"""glossary.txt, cast.txt and instructions.txt."""

import unittest

from helpers import BookCase

from nori.support import cast_hint, glossary_notes, load_support, parse_cast, parse_glossary, term_in_text


class TestGlossary(unittest.TestCase):
    def test_aliases_policies_and_comments(self):
        terms = parse_glossary(
            "# c\n\nHero|Heroine\tAnh hùng\tPreferred\nVillain\tKẻ xấu|Tên xấu\tforbidden\nOld  Man\tÔng già\n"
        )
        self.assertEqual(
            [(t.names, t.policy) for t in terms],
            [(("Hero", "Heroine"), "preferred"), (("Villain",), "forbidden"), (("Old Man",), "hard_locked")],
        )
        self.assertEqual(
            glossary_notes(terms, "The heroine met the Villain."),
            "- Hero (also: Heroine) => Anh hùng (preferred; keep consistent)\n"
            "- Villain: DO NOT render as Kẻ xấu / Tên xấu (forbidden)",
        )

    def test_a_line_that_would_be_ignored_is_an_error(self):
        """Spaces instead of a tab used to drop the term without a word."""
        with self.assertRaisesRegex(ValueError, "dòng 2.*dòng 3.*locked"):
            parse_glossary("Hero\tAnh hùng\nVillain   Kẻ xấu\nOld\tCũ\tlocked\n")

    def test_whole_words_except_in_cjk(self):
        self.assertTrue(term_in_text("Hero", "a HERO came"))
        self.assertFalse(term_in_text("Hero", "Heroic"))
        self.assertTrue(term_in_text("佐藤", "山佐藤一"))

    def test_words_apart_in_the_source_are_still_the_term(self):
        """<span>Magic</span><span> Bullets</span> reads as two spaces, a wrapped line as a newline."""
        for text in ("the Magic  Bullets.", "the Magic\n  Bullets.", "the Magic\xa0Bullets."):
            self.assertTrue(term_in_text("Magic Bullets", text), repr(text))
        self.assertTrue(term_in_text("佐藤 一", "山佐藤\u3000一"))
        for text in ("MagicBullets", "Magic, Bullets", "Magic  Bulletsmith"):
            self.assertFalse(term_in_text("Magic Bullets", text), text)


class TestCast(unittest.TestCase):
    def test_ranges_and_pov(self):
        cast = parse_cast("# c\nA\tx\n@ch1-3\told\n@ch4+\tnew\n@ch7\tsingle\n@pov ch1-3: Kazuma (xưng tôi)\n")
        self.assertEqual(cast.static, "A\tx")
        self.assertEqual(cast.chapter_rules(1), "old\nPOV nhân vật: Kazuma (xưng tôi)")
        self.assertEqual([cast.chapter_rules(n) for n in (4, 7)], ["new", "new\nsingle"])
        self.assertEqual(cast.full(4), "A\tx\nnew")

    def test_unreadable_range_is_an_error(self):
        """Taken for an ordinary line it would tell every chapter what the range was hiding."""
        for line in ("@ch5–7 A là chị của B", "@chapter 5 A là chị của B", "@ch A là chị"):
            with self.assertRaisesRegex(ValueError, "dòng 2"):
                parse_cast("A\tx\n" + line)

    def test_hint_keeps_named_characters_and_general_rules(self):
        rules = "Kazuma\tem\nHank\tcháu\nrule"
        self.assertEqual(cast_hint(rules, "Kazuma ran"), "Kazuma\tem rule")
        self.assertEqual(cast_hint(rules, "nobody"), "Kazuma\tem Hank\tcháu rule")


class TestLoad(BookCase):
    def test_file_of_the_book_beats_the_shared_one_and_missing_is_fine(self):
        for name, text in (
            ("v1.cast.txt", "A\tone"),
            ("cast.txt", "A\tall"),
            ("glossary.txt", "# c\nHero\tAnh hùng\n"),
        ):
            (self.dir / name).write_text(text, encoding="utf-8")
        support = load_support(self.dir / "v1.epub")
        self.assertEqual(
            (support.cast.static, support.glossary_text, support.instructions), ("A\tone", "Hero\tAnh hùng\n", "")
        )
        self.assertEqual([p.name for p in support.files], ["glossary.txt", "v1.cast.txt"])
        self.assertEqual(load_support(self.dir / "v2.epub").cast.static, "A\tall")


if __name__ == "__main__":
    unittest.main()
