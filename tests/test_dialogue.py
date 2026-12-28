"""Finding speech in any quotes, and listing it for an agent to read."""
import unittest

from helpers import BookCase, make_book, page

from nori import dialogue
from nori.files import write_text
from nori.pronouns import problem, speech


def spoken(*blocks):
    return [[text[a:b] for a, b in spans] for text, spans in zip(blocks, speech(list(blocks)))]


class TestSpeech(unittest.TestCase):
    def test_every_kind_of_double_quote(self):
        for text in ("“Tôi đi.”", '"Tôi đi."', "「Tôi đi.」", "『Tôi đi.』", "«Tôi đi.»", "„Tôi đi.“", "„Tôi đi.”"):
            self.assertEqual(spoken(f"Nó nói {text} rồi {text}"), [[text, text]], text)
        self.assertEqual(spoken("「Nó bảo 『đi』 đó」 hả"), [["「Nó bảo 『đi』 đó」"]])

    def test_speech_over_several_blocks(self):
        for left, right in ("“”", '""', "「」"):
            # The mark may be repeated on each paragraph, or written once at each end.
            self.assertEqual(spoken(f"{left}Một.", f"{left}Hai.{right}", "Kể."), [[f"{left}Một."], [f"{left}Hai.{right}"], []])
            self.assertEqual(spoken(f"{left}Một.", "Hai.", f"Ba.{right} Kể.", "Kể."),
                             [[f"{left}Một."], ["Hai."], [f"Ba.{right}"], []])

    def test_a_forgotten_mark_does_not_swallow_the_narration(self):
        for left, right in ("“”", '""', "「」"):
            self.assertEqual(spoken(f"{left}Một.", "Kể.", f"Nó: {left}Hai.{right}"), [[f"{left}Một."], [], [f"{left}Hai.{right}"]])
            self.assertEqual(spoken(f"{left}Một.", "Kể."), [[f"{left}Một."], []])

    def test_pronouns_can_be_fixed_in_the_same_quotes(self):
        for left, right in ("“”", '""', "「」"):
            self.assertEqual(problem(f"<p>{left}Tôi đi.</p><p>Tôi về.{right} Tôi kể.</p>",
                                     f"<p>{left}Tao đi.</p><p>Tao về.{right} Tôi kể.</p>"), "")
            self.assertIn("ngoài ngoặc kép", problem(f"<p>{left}Đi.{right} Tôi kể.</p>", f"<p>{left}Đi.{right} Tao kể.</p>"))


class TestDialogue(BookCase):
    def show(self, source, translation, *chapters):
        folder = self.dir / "sach"
        folder.mkdir(exist_ok=True)
        make_book(folder / "goc.epub", {"chap1": page(source)})
        write_text(folder / "goc_vi_cache" / "OEBPS__chap1.xhtml.html", page(translation))
        self.code, out, self.err = self.run_command(dialogue.main, folder, *(chapters or ["1"]))
        return out

    def test_only_speech_with_a_pronoun_is_listed_with_its_source(self):
        out = self.show("<p>He sat.</p><p>“You go,” he said.</p><p>“Yes.”</p>",
                        "<p>Nó ngồi.</p><p>“Mày đi đi,” nó nói.</p><p>“Vâng.”</p>")
        self.assertEqual(self.code, 0)
        self.assertIn("[2] “You go,” he said.\n    “Mày đi đi,” nó nói.", out)
        self.assertNotIn("[3]", out)
        self.assertIn("1 lời thoại có đại từ / 2 lời thoại", out)

    def test_long_narration_is_cut_and_bare_speech_gets_its_neighbours(self):
        words = " ".join(f"từ{i}" for i in range(40))
        out = self.show("<p>a</p><p>“I.”</p><p>b</p>", f"<p>{words}</p><p>“Tôi.”</p><p>{words}</p>")
        self.assertIn("từ39", out)
        self.assertIn("từ0 ", out)
        self.assertNotIn("từ20", out)

    def test_narration_that_uses_an_address_word_is_apart(self):
        out = self.show("<p>a</p><p>b</p><p>c</p>", "<p>Tao đi về.</p><p>Anh ta và tôi đi.</p><p>Tôi đi.</p>")
        self.assertRegex(out, r"(?s)Lời kể.*\[1\] Tao đi về\.")
        self.assertNotIn("[2]", out)
        self.assertNotIn("[3]", out)
        self.assertIn("0 lời thoại có đại từ / 0 lời thoại, 1 chỗ ở lời kể", out)

    def test_speech_that_lost_its_quotes_is_still_listed(self):
        self.assertIn("[1] “I go.”\n    Tôi đi.\n    (bản dịch không có ngoặc kép)", self.show("<p>“I go.”</p>", "<p>Tôi đi.</p>"))

    def test_blocks_that_cannot_be_paired_are_listed_and_say_so(self):
        out = self.show("<p>“I go.”</p><p>“You.”</p>", "<p>“Tôi đi.” “Mày.”</p>")
        self.assertIn("KHÔNG GHÉP ĐƯỢC", out)
        self.assertIn("2 khối gốc, 1 khối dịch", out)
        self.assertIn("“Tôi đi.” “Mày.”", out)

    def test_untranslated_and_unknown_chapters(self):
        self.assertIn("Chương 2: chưa dịch", self.show("<p>a</p>", "<p>b</p>", "1-2"))
        self.assertEqual(self.code, 1)
        self.show("<p>a</p>", "<p>b</p>", "9")
        self.assertEqual(self.code, 2)


if __name__ == "__main__":
    unittest.main()
