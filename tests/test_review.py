"""The automatic retry of damage, and the model's review that is only a report."""

import json
import re
import unittest
from unittest import mock

from helpers import BookCase, FakeModel

from nori import check, review
from nori.files import read_json, write_json, write_text
from nori.model import BackendError
from nori.review import quote_found, read_errors, refuse_answer, review_chapter


class ReviewCase(BookCase):
    SRC = "<p>I said hello to her.</p><p>The night was long and cold.</p>"
    OLD = "<p>Tôi chào cô ấy.</p><p>Đêm dài và lạnh.</p>"
    HALF = "<p>Tôi chào cô ấy.</p><p>The night was long and cold.</p>"

    def review(self, html, source=None, fake=None, src="en", ask_model=True):
        job = self.job(source or self.SRC, src=src)
        self.cache = job.cache_dir
        write_text(self.cache / "c1.html", html)
        self.fake = fake or FakeModel()
        with self.fake.active():
            html, notes = review_chapter(job, "c1", html, ask_model)
        self.assertEqual((self.cache / "c1.html").read_text(encoding="utf-8"), html)
        return html, ", ".join(notes)


class TestRetry(ReviewCase):
    def test_only_the_damaged_block_is_sent_and_changed(self):
        html, notes = self.review(self.HALF)
        self.assertEqual(self.fake.sent, ["The night was long and cold.", "QA"])
        self.assertEqual(html, "<p>Tôi chào cô ấy.</p><p>[VI] The night was long and cold.</p>")
        self.assertEqual((self.cache / "c1.pre-fix.html").read_text(encoding="utf-8"), self.HALF)
        self.assertIn("đã sửa", notes)

    def test_a_missing_block_retranslates_the_chapter_with_the_reason(self):
        html, _ = self.review("<p>Tôi chào cô ấy.</p>")
        self.assertEqual(html.count("[VI]"), 2)
        self.assertIn("LỖI QA CẦN SỬA", self.fake.calls[0][0])
        self.assertIn("số khối chữ", self.fake.calls[0][0])

    def test_too_much_damage_for_one_request_retranslates_the_chapter(self):
        with mock.patch.object(review, "count_words", return_value=9999):
            self.review(self.HALF)
        self.assertEqual(len(self.fake.sent), 3)

    def test_an_answer_that_is_no_better_is_refused_and_not_paid_for_again(self):
        for reply, why in (
            (lambda blocks: json.dumps({"t": blocks}), "còn 1 lỗi"),
            (lambda blocks: json.dumps({"t": ["Đêm"]}), "mất dấu kết câu|dài ngắn"),
        ):
            with self.subTest(why):
                self.setUp()
                html, notes = self.review(self.HALF, fake=FakeModel(reply=reply))
                self.assertEqual(html, self.HALF)
                self.assertRegex(notes, "không nhận, .*(" + why + ")")
                self.review(self.HALF)
                self.assertEqual(self.fake.sent, [])

    def test_a_later_hand_edit_is_never_translated_over(self):
        self.review(self.OLD)
        html, notes = self.review("<p>Anh chào cô ấy.</p>")
        self.assertEqual((html, self.fake.sent), ("<p>Anh chào cô ấy.</p>", []))
        self.assertIn("lint 1 HIGH", notes)

    def test_glossary_and_length_doubts_are_left_to_the_agent(self):
        doubts = [check.Finding("HIGH", kind, "") for kind in ("GLOSSARY", "LENGTH", "TRUNCATION")]
        with mock.patch.object(review, "lint_chapter", return_value=doubts):
            self.review(self.OLD)
        self.assertEqual(self.fake.sent, ["QA"])

    def test_interrupted_after_the_report_the_retry_still_happens(self):
        self.job(self.SRC)
        write_json(self.dir / "cache" / "c1.qa.json", {"errors": []})
        self.assertIn("[VI] The night", self.review(self.HALF)[0])

    def test_reasons_to_refuse_a_block(self):
        source, before = "He said [[#0 img]] “go on now, please”.", "Anh nói “đi tiếp đi nào”."
        self.assertEqual(refuse_answer(source, "Anh bảo [[#0 img]] “đi tiếp nào em”.", before), "")
        for answer, reason in (
            ("", "trống"),
            ("Anh bảo “đi tiếp nào em”.", "ảnh"),
            ("[[#0 img]] [[i]]Anh bảo “đi tiếp”.", "thẻ"),
            ("[[#0 img]] “雪 đi tiếp nào”.", "chữ gốc"),
            ("[[#0 img]] “Đi”.", "dài ngắn"),
            ("[[#0 img]] Anh bảo đi tiếp đi nào.", "ngoặc"),
            ("[[#0 img]] “đi tiếp đi nào” nhé", "dấu kết câu"),
        ):
            self.assertIn(reason, refuse_answer(source, answer, before) or "-", answer)
        self.assertEqual(refuse_answer("* * *", "hết", "* * *"), "mất ngắt cảnh")


class TestReport(ReviewCase):
    def errors(self, *pairs, kind="PRONOUN"):
        return json.dumps(
            {"errors": [{"severity": "HIGH", "type": kind, "src": s, "dst": d, "detail": ""} for s, d in pairs]}
        )

    def test_a_finding_never_changes_the_translation(self):
        fake = FakeModel(review=self.errors(("I said hello to her.", "Tôi chào cô ấy."), ("not in the book", "x")))
        html, notes = self.review(self.OLD, fake=fake)
        self.assertEqual((html, fake.sent), (self.OLD, ["QA"]))
        self.assertIn("QA 2 HIGH, 0 LOW", notes)
        self.assertEqual([e["quote_found"] for e in read_json(self.cache / "c1.qa.json")["errors"]], [True, False])
        self.review(self.OLD)
        self.assertEqual(self.fake.sent, [])

    def test_unreadable_report_is_not_saved_as_a_clean_review(self):
        for answer in ('{"errors": [{"severity": "HI', "{}", "null", "KHÔNG CÓ LỖI"):
            with self.subTest(answer), self.assertRaises(BackendError):
                self.review(self.OLD, fake=FakeModel(review=answer))
            self.assertFalse((self.cache / "c1.qa.json").exists())
        self.assertEqual((read_errors('{"errors": []}'), read_errors("[]")), ([], []))

    def test_no_review_when_not_asked(self):
        self.review(self.OLD, ask_model=False)
        self.assertEqual(self.fake.sent, [])
        self.assertTrue((self.cache / "c1.lint.json").exists())

    def test_quotes_survive_other_punctuation_and_missing_readings(self):
        self.assertTrue(
            quote_found({"src": "Hello,   World - all!", "dst": "Xin chào"}, "hello, world, all.", "Xin chào")
        )
        self.assertFalse(quote_found({"src": "", "dst": ""}, "a", "b"))
        fake = FakeModel(review=self.errors(("漢字を読む。", "Đọc sai.")))
        self.review("<p>Đọc sai.</p>", "<p><ruby>漢字<rt>かんじ</rt></ruby>を読む。</p>", fake, src="ja")
        self.assertTrue(read_json(self.cache / "c1.qa.json")["errors"][0]["quote_found"])

    def test_every_part_of_a_long_chapter_is_reviewed_with_its_own_translation(self):
        source = "".join(f"<p>Source {i}. {'x' * 90}</p>" for i in range(40))
        translation = "".join(f"<p>Dịch {i}. {'y' * 190}</p>" for i in range(40))
        fake = FakeModel(review=self.errors(("Source 39.", "Dịch 39.")))
        with mock.patch.object(review, "REVIEW_CHARS", 2000):
            _, notes = self.review(translation, source, fake)
        parts = [(re.findall(r"Source (\d+)", user), re.findall(r"Dịch (\d+)", user)) for _, user in fake.calls]
        self.assertGreater(len(parts), 1)
        self.assertEqual([n for numbers, _ in parts for n in numbers], [str(i) for i in range(40)])
        for old, new in parts:
            self.assertEqual(old, new)
        for _, user in fake.calls:
            self.assertNotIn("truncated", user)
        saved = read_json(self.cache / "c1.qa.json")
        self.assertEqual([e["quote_found"] for e in saved["errors"]], [True] * len(parts))
        self.assertNotIn("unreviewed", saved)
        self.assertNotIn("chưa QA", notes)

    def test_a_long_chapter_with_other_blocks_says_what_was_not_reviewed(self):
        source, translation = "<p>One. </p>" * 400, "<p>Một. </p>" * 399
        fake = FakeModel()
        with mock.patch.object(review, "REVIEW_CHARS", 1000), mock.patch.object(review, "technical", return_value=[]):
            _, notes = self.review(translation, source, fake)
        self.assertEqual(fake.sent, ["QA"])
        left = read_json(self.cache / "c1.qa.json")["unreviewed"]
        self.assertIn(left, notes)
        self.assertRegex(left, "chưa QA sau ký tự 1000.*bản gốc [0-9]+, bản dịch [0-9]+")

    def test_reviewer_sees_the_support_files(self):
        job = self.job(self.SRC, glossary="Hero\tAnh hùng\n", cast="A\trule", instructions="Tone")
        with FakeModel().active() as fake:
            review.ask_review(job, "c1", self.OLD)
        for part in ("GLOSSARY:\nHero", "CAST:\nA\trule", "INSTRUCTIONS:\nTone"):
            self.assertIn(part, fake.calls[0][1])

    def test_word_findings_are_collected_once(self):
        fake = FakeModel(review=self.errors(("Turbo Zone", "Vùng Turbo"), kind="GLOSSARY"))
        self.review(self.OLD, fake=fake)
        for name in ("c1.qa.json",):
            (self.cache / name).unlink()
        self.review(self.OLD, fake=fake)
        lines = (self.cache / "qa_terms.txt").read_text(encoding="utf-8").splitlines()
        self.assertEqual(lines[1:], ["# c1", "GLOSSARY\tTurbo Zone\tVùng Turbo\t"])


if __name__ == "__main__":
    unittest.main()
