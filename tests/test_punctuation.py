"""Marks are fixed only where they are certain."""

import collections
import unittest

from nori import punctuation


class TestPunctuation(unittest.TestCase):
    def test_punctuation_script(self):
        cases = {
            '"Ừ ... đi , nhé." Rồi thôi.': "“Ừ… đi, nhé.” Rồi thôi.",
            'Anh nói:"Ừ."Rồi\xa0 thôi. ': "Anh nói: “Ừ.” Rồi thôi.",
            '"Đi đi. " cậu nói': "“Đi đi.” cậu nói",
            "cô viết.” Vì vậy, đi thôi.”": "cô viết. “Vì vậy, đi thôi.”",
            "cô nói ”Đi”, rồi về.": "cô nói “Đi”, rồi về.",
            "để tâm.Thậm chí": "để tâm. Thậm chí",
            "vui :3, hết rồi :v": "vui :3, hết rồi :v",
            "xem www.abc.com lúc 7:30, giá 3.5": "xem www.abc.com lúc 7:30, giá 3.5",
            "“Thế nào là “tài năng”?”": "“Thế nào là “tài năng”?”",
            "McCartney's": "McCartney’s",
            '"Tớ nói "xin lỗi" rồi," cô kể.': "“Tớ nói “xin lỗi” rồi,” cô kể.",
            '"Hay hơn?""Tôi chịu."': "“Hay hơn?” “Tôi chịu.”",
        }
        for before, after in cases.items():
            with self.subTest(before):
                soup = punctuation.BeautifulSoup(f"<p>{before}</p>", "html.parser")
                self.assertTrue(punctuation.fix_block(soup.p, collections.Counter()))
                self.assertEqual(soup.p.get_text(), after)
                counts = collections.Counter()
                punctuation.fix_block(soup.p, counts)
                self.assertEqual(counts, {})
        soup = punctuation.BeautifulSoup('<p><b>áo:</b>là "<i>áo</i> "</p>', "html.parser")
        punctuation.fix_block(soup.p, collections.Counter())
        self.assertEqual(str(soup.p), "<p><b>áo:</b> là “<i>áo</i>”</p>")
        # A quote mark the translator lost is reported, never invented.
        soup = punctuation.BeautifulSoup("<p>Đi thôi.”</p>", "html.parser")
        self.assertFalse(punctuation.fix_block(soup.p, collections.Counter()))
        self.assertEqual(soup.p.get_text(), "Đi thôi.”")
        # A narration glued to a closing mark reads as an opening one: ask, do not guess.
        soup = punctuation.BeautifulSoup('<p>"Lạnh lùng, "Cậu cười.</p>', "html.parser")
        self.assertFalse(punctuation.fix_block(soup.p, collections.Counter()))
        soup = punctuation.BeautifulSoup('<p>"Đi", cô nói. "Về đi</p>', "html.parser")
        self.assertFalse(punctuation.fix_block(soup.p, collections.Counter()))
        self.assertEqual(soup.p.get_text(), "“Đi”, cô nói. “Về đi")

    def test_edges_of_a_block_across_its_nodes(self):
        edge, quote, space = "khoảng trắng đầu, cuối đoạn", "ngoặc kép", "khoảng trắng cứng, khoảng trắng thừa"
        cases = (
            ("<p></p>", "<p></p>", {}),
            ("<p><img/></p>", "<p><img/></p>", {}),
            ("<p> </p>", "<p></p>", {edge: 1}),
            ("<p><b> </b><i>\n </i></p>", "<p><b></b><i></i></p>", {space: 1, edge: 1}),
            ("<p><b> Đi</b> thôi<i>. </i></p>", "<p><b>Đi</b> thôi<i>.</i></p>", {edge: 2}),
            ('<p>Cậu nói: <i>"Đi"</i> rồi về.</p>', "<p>Cậu nói: <i>“Đi”</i> rồi về.</p>", {quote: 2}),
            ('<p><i>"Đi</i> thôi<b>"</b> </p>', "<p><i>“Đi</i> thôi<b>”</b></p>", {quote: 2, edge: 1}),
        )
        for before, after, expected in cases:
            with self.subTest(before):
                soup = punctuation.BeautifulSoup(before, "html.parser")
                counts = collections.Counter()
                self.assertTrue(punctuation.fix_block(soup.p, counts))
                self.assertEqual(str(soup.p), after)
                self.assertEqual(counts, expected)


if __name__ == "__main__":
    unittest.main()
