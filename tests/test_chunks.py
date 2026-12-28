"""Requests of a bounded size that never lose or tear text."""

import unittest

from bs4 import BeautifulSoup

from nori import chunks, markup


class TestChunking(unittest.TestCase):
    def test_chunks_respect_max_size(self):
        raw = ["x" * 400, "y" * 500, "z" * 400]
        soup = BeautifulSoup("<p>" + "</p><p>".join(raw) + "</p>", "html.parser")
        blocks = list(markup.iter_blocks(soup))
        found = chunks.build_chunks(blocks, 800)
        self.assertEqual(len(found), 3)
        for c in found:
            self.assertLessEqual(sum(len(b.get_text(" ", strip=False)) for b in c), 800)

    def test_chunks_respect_max_words(self):
        soup = BeautifulSoup("<p>" + "word " * 1000 + "</p><p>" + "word " * 1000 + "</p>", "html.parser")
        blocks = list(markup.iter_blocks(soup))
        found = chunks.build_chunks(blocks, 10**6, 1500)
        self.assertEqual(len(found), 2)

    def test_count_words_cjk(self):
        self.assertEqual(chunks.count_words("hello world"), 2)
        self.assertEqual(chunks.count_words("第一章"), 3)  # 3 CJK chars, no space
        self.assertEqual(chunks.count_words("第一章 朝"), 4)  # 4 CJK chars

    def test_unbroken_token_respects_max_chars(self):
        soup = BeautifulSoup("<p>" + "漢" * 2000 + "</p>", "html.parser")
        found = chunks.build_chunks(list(markup.iter_blocks(soup)), 1000, 0, soup)
        self.assertGreater(len(found), 1)
        self.assertTrue(all(len(c[0].get_text()) <= 1000 for c in found))
        self.assertEqual("".join(c[0].get_text() for c in found), "漢" * 2000)

    def test_full_chunk_flushes_before_empty_inline_text(self):
        soup = BeautifulSoup("<p>a b c d e<i></i>f</p>", "html.parser")
        found = chunks.build_chunks(list(markup.iter_blocks(soup)), 10**6, 5, soup)
        words = [chunks.count_words(" ".join(b.get_text(" ", strip=False) for b in c)) for c in found]
        self.assertTrue(all(w <= 5 for w in words), words)
        self.assertEqual(sum(words), 6)

    def test_single_block_over_limit_is_split(self):
        """One oversized paragraph must be split into <=max_words parts, never
        sent whole (a 7000-word <p> used to become a single 7000-word chunk)."""
        soup = BeautifulSoup("<p>" + "word " * 7000 + "</p>", "html.parser")
        blocks = list(markup.iter_blocks(soup))
        found = chunks.build_chunks(blocks, 10**6, 2500, soup)
        words = [sum(chunks.count_words(b.get_text(" ", strip=False)) for b in c) for c in found]
        self.assertEqual(len(found), 3)
        self.assertTrue(all(w <= 2500 for w in words), words)
        # parts are spliced into the soup so translated content survives
        self.assertEqual(len(soup.find_all("p")), 3)

    def test_oversized_block_after_a_short_one_is_split(self):
        """An open chunk must not let the next oversized paragraph through whole."""
        long_text = " ".join(f"Line {i} ends here." for i in range(100))
        html = f'<body><p id="a">First words.</p><p id="b">{long_text}</p><p id="c">Last words.</p></body>'

        def norm(text):
            return " ".join(text.split())

        for size, words in ((300, 0), (10**6, 50)):
            with self.subTest(chunk_size=size, chunk_words=words):
                soup = BeautifulSoup(html, "html.parser")
                texts = [
                    " ".join(b.get_text(" ", strip=False) for b in c)
                    for c in chunks.build_chunks(list(markup.iter_blocks(soup)), size, words, soup)
                ]
                self.assertLessEqual(max(map(len, texts)), size)
                if words:
                    self.assertLessEqual(max(map(chunks.count_words, texts)), words)
                self.assertEqual(norm(" ".join(texts)), f"First words. {long_text} Last words.")

    def test_oversized_inline_wrapper_is_split(self):
        """A 3000-word <i> letter must not become one oversized request, and
        the parts keep the italic formatting."""
        soup = BeautifulSoup("<p><i>" + "word " * 3000 + "</i></p>", "html.parser")
        blocks = list(markup.iter_blocks(soup))
        found = chunks.build_chunks(blocks, 10**6, 2500, soup)
        words = [sum(chunks.count_words(b.get_text(" ", strip=False)) for b in c) for c in found]
        self.assertEqual(len(found), 2)
        self.assertTrue(all(w <= 2500 for w in words), words)
        self.assertTrue(all(b.find("i") is not None for c in found for b in c))

    def test_split_never_tears_sentences(self):
        """Splitting cuts at sentence boundaries: no sentence may be split
        across two requests (that would lose the model's context)."""
        sent = ("a " * 49 + "Stop. ") * 60  # 60 sentences x 50 words = 3000
        soup = BeautifulSoup("<p>" + sent + "</p>", "html.parser")
        found = chunks.build_chunks(list(markup.iter_blocks(soup)), 16000, 2500, soup)
        texts = [" ".join(b.get_text(" ", strip=False) for b in c).rstrip() for c in found]
        self.assertEqual(len(found), 2)
        for t in texts:
            self.assertTrue(t.endswith("Stop."), t[-30:])
            self.assertEqual(t.count("Stop.") * 50, len(t.split()))


class TestSplitParagraph(unittest.TestCase):
    """The exact cuts: another cut is another request, and a chapter translated halfway would not line up."""

    def split(self, html, chars=10**6, words=0):
        soup = BeautifulSoup(html, "html.parser")
        found = chunks.build_chunks(list(markup.iter_blocks(soup)), chars, words, soup)
        self.assertTrue(all(len(chunk) == 1 for chunk in found))
        pieces = [chunk[0].decode_contents() for chunk in found]
        chunks.rejoin_split_blocks(soup)
        self.joined = soup
        return pieces

    def test_japanese_is_cut_after_a_sentence_and_counted_by_character(self):
        self.assertEqual(
            self.split("<p>雨が降る。風も吹く！夜は長い。</p>", words=11), ["雨が降る。風も吹く！", "夜は長い。"]
        )
        self.assertEqual(
            self.split("<p>雨が降る。風も吹く！夜は長い。</p>", chars=6), ["雨が降る。", "風も吹く！", "夜は長い。"]
        )

    def test_japanese_without_a_sentence_end_is_cut_at_the_limit(self):
        self.assertEqual(self.split("<p>あいうえおかきくけこ</p>", words=4), ["あいうえ", "おかきく", "けこ"])

    def test_nested_tags_stay_closed_in_every_piece(self):
        html = '<p class="x">One two. <i>Three <b>four five. Six</b> seven.</i> Eight.</p>'
        self.assertEqual(
            self.split(html, words=3),
            ["One two.<i>Three </i>", "<i><b>four five. Six</b></i>", "<i> seven.</i> Eight."],
        )
        self.assertEqual(self.joined.p["class"], ["x"])
        # The space before <i> is lost where a cut could fall, so only the words are compared.
        self.assertEqual("".join(self.joined.p.get_text().split()), "Onetwo.Threefourfive.Sixseven.Eight.")

    def test_an_image_in_a_long_paragraph_is_kept_once(self):
        pieces = self.split('<p>One two three. <img src="a.jpg"/> Four five six.</p>', words=3)
        self.assertEqual("".join(pieces).count("<img"), 1)
        self.assertEqual(len(self.joined.find_all("img")), 1)

    def test_a_sentence_longer_than_the_limit_is_cut_between_words(self):
        self.assertEqual(self.split("<p>one two three four five</p>", words=2), ["one two", "three four", "five"])
        self.assertEqual(self.split("<p>one two three four five</p>", chars=9), ["one two", "three", "four five"])


class TestSceneBreaks(unittest.TestCase):
    def test_a_chunk_ends_at_a_scene_break(self):
        for divider, first in (("<hr/>", 1), ("<p>* * *</p>", 2)):
            soup = BeautifulSoup(f"<p>{'word ' * 20}</p>{divider}<p>{'other ' * 20}</p>", "html.parser")
            found = chunks.build_chunks(list(markup.iter_blocks(soup)), 10**6, 0, soup)
            self.assertEqual([len(chunk) for chunk in found], [first, 1])
            self.assertIn("other", found[1][0].get_text())


if __name__ == "__main__":
    unittest.main()
