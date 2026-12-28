"""Ways a run used to lose text, overwrite a book, or claim to be done when it was not."""
import contextlib
import io
import json
import os
import subprocess
import sys
import tempfile
import threading
import time
import types
import unittest
import urllib.error
import zipfile
from unittest import mock

from bs4 import BeautifulSoup

from nori import cache, check, epub, files, markup, model, review, run, translate
from sample import make_sample


def make_book(path, pages=None, extra=None):
    """The sample book with some pages replaced; `pages` maps chap1/chap2 to bytes."""
    make_sample(path, "en")
    with zipfile.ZipFile(path) as z:
        entries = {i.filename: z.read(i) for i in z.infolist()}
    for name, data in (pages or {}).items():
        entries[f"OEBPS/{name}.xhtml"] = data
    entries.update(extra or {})
    with zipfile.ZipFile(path, "w") as z:
        for name, data in entries.items():
            z.writestr(name, data)


def page(body, head="<title>t</title>", declaration="<?xml version='1.0' encoding='utf-8'?>"):
    return f"{declaration}<html xmlns='http://www.w3.org/1999/xhtml'><head>{head}</head><body>{body}</body></html>"


def fake_model(sent=None, qa='{"errors": []}'):
    """Stands in for model.translate: tags every block, answers QA with `qa`."""
    def respond(*args, **kwargs):
        user = kwargs.get("user", args[2] if len(args) > 2 else "")
        if user.startswith("SOURCE:"):
            if sent is not None:
                sent.append("QA")
            return qa
        blocks = json.loads(user)["b"]
        if sent is not None:
            sent.extend(blocks)
        return json.dumps({"t": ["[VI] " + b for b in blocks]})
    return respond


def run_main(*argv, answer=None):
    """(exit code, stdout, stderr) of one command line."""
    out, err = io.StringIO(), io.StringIO()
    code = 0
    with mock.patch.object(model, "translate", side_effect=answer or fake_model()), \
            mock.patch.object(time, "sleep"), \
            contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
        try:
            run.main(list(map(str, argv)))
        except SystemExit as e:
            code = e.code or 0
    return code, out.getvalue(), err.getvalue()


NO_CACHE = types.SimpleNamespace(
    src="en", dst="vi", model="m", provider="openrouter", temperature=0.3, max_tokens=100, timeout=5, retries=0,
    openrouter_delay=0, deepseek_delay=0, chunk_size=16000, chunk_words=2500, cache_dir=None, no_cache=True,
    hint_once_per_chunk=False)


class InTempDir(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.dir = folder.name

    def path(self, *parts):
        return os.path.join(self.dir, *parts)


class TestDeclaredEncoding(InTempDir):
    def translate(self, data, answer=None):
        folder = tempfile.mkdtemp(dir=self.dir)
        book, out = os.path.join(folder, "a.epub"), os.path.join(folder, "v.epub")
        make_book(book, {"chap1": data})
        result = run_main(book, "--out", out, answer=answer)
        text = ""
        if os.path.exists(out):
            with zipfile.ZipFile(out) as z:
                text = z.read("OEBPS/chap1.xhtml").decode("utf-8")
        return result, text

    def test_declared_encodings_reach_the_model_and_the_book_intact(self):
        for declared, codec in (("utf-16", "utf-16"), ("gb2312", "gb18030"), ("Shift_JIS", "cp932"),
                                ("iso-2022-jp", "iso-2022-jp")):
            with self.subTest(declared):
                source = page("<p>清晨、雪が Snow fell.</p>",
                              declaration=f"<?xml version='1.0' encoding='{declared}'?>").encode(codec)
                sent = []
                (code, _out, _err), text = self.translate(source, fake_model(sent))
                self.assertEqual(code, 0)
                self.assertIn("清晨、雪が Snow fell.", sent)
                self.assertIn("[VI] 清晨、雪が Snow fell.", text)
                self.assertIn("encoding='utf-8'", text)

    def test_charset_in_a_meta_tag_counts_and_is_updated(self):
        source = page("<p>清晨、雪が Snow.</p>", head='<meta charset="gbk"/><title>t</title>', declaration="").encode("gbk")
        (code, _out, _err), text = self.translate(source)
        self.assertEqual(code, 0)
        self.assertIn("清晨、雪が Snow.", text)
        self.assertIn('charset="utf-8"', text)

    def test_plain_ascii_page_does_not_keep_a_declaration_the_translation_breaks(self):
        for declared in ("us-ascii", "iso-8859-1", "windows-1252"):
            source = page("<p>Snow.</p>", declaration=f"<?xml version='1.0' encoding='{declared}'?>").encode("ascii")
            _result, text = self.translate(source)
            self.assertIn("encoding='utf-8'", text)

    def test_uncertain_encoding_stops_before_the_model(self):
        cases = {"no declaration": page("<p>清晨、雪が Snow.</p>", declaration="").encode("gbk"),
                 "wrong declaration": page("<p>清晨、雪が Snow.</p>").encode("gbk"),
                 "bytes are UTF-8 but declared GBK":
                     page("<p>清晨、雪が Snow.</p>", declaration="<?xml version='1.0' encoding='gbk'?>").encode("utf-8"),
                 "unknown codec": page("<p>é</p>", declaration="<?xml version='1.0' encoding='x-none'?>").encode("latin-1")}
        for label, source in cases.items():
            with self.subTest(label):
                sent = []
                (code, _out, err), text = self.translate(source, fake_model(sent))
                self.assertNotEqual(code, 0)
                self.assertIn("OEBPS/chap1.xhtml", err)
                self.assertEqual((sent, text), ([], ""))

    def test_utf8_pages_keep_their_bytes(self):
        data = page("<p>é</p>").encode()
        book = {"entries": {"a.xhtml": data}, "spine": ["a.xhtml"]}
        epub.normalize_encoding(book)
        self.assertIs(book["entries"]["a.xhtml"], data)


class TestMarkupSurvives(InTempDir):
    def translate(self, body):
        book = {"entries": {"a.xhtml": page(body).encode()}, "spine": ["a.xhtml"]}
        with mock.patch.object(model, "translate", side_effect=fake_model()):
            out = translate.translate_document(book, "a.xhtml", NO_CACHE, "", "", "")
        return markup.restore_svg_case(out, book["entries"]["a.xhtml"].decode())

    def test_link_targets_and_note_links_survive(self):
        out = self.translate('<p>One<sup id="n1">1</sup> <span id="m">two</span> '
                             '<a epub:type="noteref" href="#n1">3</a></p>')
        for kept in ('<sup id="n1">', '<span id="m">', 'epub:type="noteref"'):
            self.assertIn(kept, out)

    def test_link_targets_on_tags_that_are_dropped_survive(self):
        out = self.translate('<ul><li>Label <p id="p1">one</p></li></ul><p><font id="f1">two</font> <a name="n">x</a></p>')
        for kept in ('id="p1"', 'id="f1"', 'name="n"'):
            self.assertIn(kept, out)

    def test_divs_in_a_wrapper_stay_separate_paragraphs(self):
        for wrapper in ("blockquote", "li", "td"):
            out = self.translate(f"<{wrapper}><div>First.</div><div>Second.</div></{wrapper}>")
            self.assertIn("<div>[VI] First.</div><div>[VI] Second.</div>", out, wrapper)

    def test_quote_and_small_text_tags_survive(self):
        body = "<p>A <q>b</q> <small>c</small> <s>d</s> <cite>e</cite></p>"
        self.assertIn(body.replace("A ", "[VI] A ", 1), self.translate(body))

    def test_svg_keeps_its_case(self):
        svg = '<svg viewBox="0 0 9 9"><linearGradient id="g"></linearGradient><text>Hello World</text></svg>'
        out = self.translate(f"<div>{svg}</div><p>viewbox World</p>")
        self.assertIn('viewBox="0 0 9 9"', out)
        self.assertIn("<linearGradient", out)
        self.assertIn("</linearGradient>", out)
        self.assertIn("viewbox World", out)

    def test_blocks_are_sent_in_reading_order(self):
        soup = BeautifulSoup("<body><div>1</div><p>2</p><div>3</div></body>", "html.parser")
        self.assertEqual([b.get_text() for b in markup.iter_blocks(soup)], ["1", "2", "3"])

    def test_lint_reports_a_lost_link_target(self):
        found = check.lint_chapter('<p>Aa <a id="x" href="#y">b</a>.</p>', '<p>Bb <a href="#y">c</a>.</p>')
        self.assertEqual([(f["severity"], f["type"]) for f in found], [("HIGH", "STRUCTURE")])

    def test_whole_book_output_restores_svg_case_from_an_older_cache(self):
        make_book(self.path("a.epub"), {"chap1": page('<div><svg viewBox="0 0 1 1"></svg></div><p>Hi.</p>').encode()})
        os.mkdir(self.path("c"))
        with open(self.path("c", "OEBPS__chap1.xhtml.html"), "w", encoding="utf-8") as f:
            f.write(page('<div><svg viewbox="0 0 1 1"></svg></div><p>Chào.</p>'))
        run_main(self.path("a.epub"), "--cache-dir", self.path("c"), "--out", self.path("v.epub"))
        with zipfile.ZipFile(self.path("v.epub")) as z:
            self.assertIn(b"viewBox", z.read("OEBPS/chap1.xhtml"))


class TestInputIsNeverOverwritten(InTempDir):
    def setUp(self):
        super().setUp()
        self.book = self.path("a.epub")
        make_book(self.book)
        with open(self.book, "rb") as f:
            self.before = f.read()

    def spellings(self):
        os.symlink(self.book, self.path("link.epub"))
        os.link(self.book, self.path("hard.epub"))
        os.symlink(self.dir, self.path("folder"))
        return (self.book, self.path("link.epub"), self.path("hard.epub"), self.path("folder", "a.epub"),
                os.path.relpath(self.book), self.path("folder", "..", os.path.basename(self.dir), "a.epub"))

    def test_translate_refuses_every_spelling_before_calling_the_model(self):
        for out in self.spellings():
            for flags in ((), ("--dry-run",)):
                with self.subTest(out=out, flags=flags):
                    sent = []
                    code, _out, err = run_main(self.book, "--out", out, *flags, answer=fake_model(sent))
                    self.assertNotEqual(code, 0)
                    self.assertIn("ghi đè", err)
                    self.assertEqual(sent, [])
                    with open(self.book, "rb") as f:
                        self.assertEqual(f.read(), self.before)

    def test_support_files_are_inputs_too(self):
        with open(self.path("glossary.txt"), "w", encoding="utf-8") as f:
            f.write("night\tđêm\n")
        code, _out, err = run_main(self.book, "--out", self.path("glossary.txt"))
        self.assertNotEqual(code, 0)
        self.assertIn("ghi đè", err)

    def test_check_script_refuses_when_the_result_is_the_original(self):
        os.rename(self.book, self.path("goc.epub"))
        os.symlink("goc.epub", self.path("sau.epub"))
        with zipfile.ZipFile(self.path("goc.epub")) as z:
            z.extractall(self.path("work"))
        done = subprocess.run([sys.executable, "-m", "nori", "pack", self.dir], capture_output=True, text=True)
        self.assertNotEqual(done.returncode, 0)
        self.assertIn("ghi đè", done.stderr)
        with open(self.path("goc.epub"), "rb") as f:
            self.assertEqual(f.read(), self.before)


class TestReviewOnlyReports(InTempDir):
    SRC = "<p>I said hello to her.</p><p>The night was long and cold.</p>"
    OLD = "<p>Tôi chào cô ấy.</p><p>Đêm dài và lạnh.</p>"

    def review(self, html, qa='{"errors": []}', src=None, answer=None, **over):
        self.sent = []
        args = types.SimpleNamespace(**{**vars(NO_CACHE), "cache_dir": self.dir, "no_cache": False,
                                        "qa_chapter": True, "qa_model": None, **over})
        book = {"entries": {"c": (src or self.SRC).encode()}, "spine": ["c"]}
        files._atomic_write_text(cache._doc_cache_path(self.dir, "c"), html)
        with mock.patch.object(model, "translate", side_effect=answer or fake_model(self.sent, qa)), \
                mock.patch.object(time, "sleep"):
            result = review.review_chapter(book, "c", html, args, "", "", "", "")
        self.cached = cache._read_cache_html(cache._doc_cache_path(self.dir, "c"))
        return result

    def test_a_model_finding_never_changes_the_translation(self):
        qa = json.dumps({"errors": [
            {"severity": "HIGH", "type": "PRONOUN", "src": "I said hello to her.", "dst": "Tôi chào cô ấy.", "detail": ""},
            {"severity": "HIGH", "type": "PRONOUN", "src": "not in the book", "dst": "x", "detail": ""}]})
        html, note, err = self.review(self.OLD, qa)
        self.assertEqual((html, self.cached, self.sent, err), (self.OLD, self.OLD, ["QA"], None))
        self.assertIn("2 HIGH", note)
        report = files._read_json(self.path("c.qa.json"))["errors"]
        self.assertEqual([f["quote_found"] for f in report], [True, False])

    def test_untranslated_blocks_are_retried_once_and_only_they_change(self):
        html, note, _err = self.review("<p>Tôi chào cô ấy.</p><p>The night was long and cold.</p>")
        self.assertEqual(self.sent, ["The night was long and cold.", "QA"])
        self.assertIn("<p>Tôi chào cô ấy.</p><p>[VI] The night", html)
        self.assertEqual(self.cached, html)
        self.assertTrue(os.path.exists(self.path("c.pre-fix.html")))
        self.assertIn("tự dịch lại", note)

    def test_every_untranslated_block_is_sent_not_just_the_first(self):
        self.review(self.SRC)
        self.assertEqual(len(self.sent), 3)

    def test_a_missing_block_retranslates_the_chapter(self):
        html, _note, _err = self.review("<p>Tôi chào cô ấy.</p>")
        self.assertEqual(html.count("[VI]"), 2)

    def test_a_retry_that_is_no_better_is_refused_and_not_paid_for_again(self):
        def lazy(*args, **kwargs):
            user = kwargs.get("user", args[2] if len(args) > 2 else "")
            self.sent.append(user)
            return '{"errors": []}' if user.startswith("SOURCE:") else json.dumps({"t": json.loads(user)["b"]})
        bad = "<p>Tôi chào cô ấy.</p><p>The night was long and cold.</p>"
        html, note, _err = self.review(bad, answer=lazy)
        self.assertEqual((html, self.cached), (bad, bad))
        self.assertIn("không nhận", note)
        self.review(bad, answer=lazy)
        self.assertEqual(self.sent, [])

    def test_a_later_hand_edit_is_never_translated_over(self):
        self.review(self.OLD)
        edited = "<p>Anh chào cô ấy.</p>"
        html, note, _err = self.review(edited)
        self.assertEqual((html, self.cached, self.sent), (edited, edited, []))
        self.assertIn("lint", note)

    def test_glossary_and_length_guesses_are_left_to_the_agent(self):
        with mock.patch.object(review, "lint_chapter", return_value=[
                check._lint_finding("HIGH", kind, "") for kind in ("GLOSSARY", "LENGTH", "TRUNCATION")]):
            self.review(self.OLD)
        self.assertEqual(self.sent, ["QA"])

    def test_interrupted_review_is_picked_up_again(self):
        """Stopped after the report was saved: the technical retry must still happen."""
        files._write_json(self.path("c.qa.json"), {"errors": []})
        html, _note, _err = self.review("<p>Tôi chào cô ấy.</p><p>The night was long and cold.</p>")
        self.assertIn("[VI] The night", html)


class TestCacheKnowsItsConfig(InTempDir):
    GLOSSARY = "night\tđêm\nletter\tlá thư\n"

    def setUp(self):
        super().setUp()
        make_book(self.path("goc.epub"))
        self.cache = self.path("goc_vi_cache")
        self.write("glossary.txt", self.GLOSSARY)
        self.write("cast.txt", "She\txưng tôi\n@ch2 He\txưng ta\n")

    def write(self, name, text):
        with open(self.path(name), "w", encoding="utf-8") as f:
            f.write(text)

    def run_book(self, sent=None, book="goc.epub", answer=None):
        return run_main(self.path(book), "--cache-dir", self.cache, "--out", self.path("v.epub"),
                        answer=answer or fake_model(sent))

    def test_unchanged_setup_says_nothing(self):
        self.run_book()
        sent = []
        _code, out, _err = self.run_book(sent)
        self.assertEqual(sent, [])
        self.assertNotIn("cache", out.lower())

    def test_only_the_chapters_a_change_touches_are_listed(self):
        self.run_book()
        for name, text, changed, why in (
                ("glossary.txt", "night\tban đêm\nletter\tlá thư\n", "chap1", "glossary"),
                ("cast.txt", "She\txưng tôi\n@ch2 He\txưng tao\n", "chap2", "cast")):
            with self.subTest(name):
                before = open(self.path(name), encoding="utf-8").read()
                self.write(name, text)
                sent = []
                _code, out, _err = self.run_book(sent)
                self.write(name, before)
                self.assertEqual(sent, [])
                lines = [ln for ln in out.splitlines() if why in ln and "OEBPS/" in ln]
                self.assertEqual(len(lines), 1, out)
                self.assertIn(changed, lines[0])

    def test_interrupted_run_keeps_what_it_knows(self):
        """Killed after chapter 1, glossary changed, resumed, glossary changed back."""
        def stops(*args, **kwargs):
            if "letter" in kwargs.get("user", ""):
                raise KeyboardInterrupt
            return fake_model()(*args, **kwargs)
        with self.assertRaises(KeyboardInterrupt):
            self.run_book(answer=stops)
        self.write("glossary.txt", "night\tKHÁC\nletter\tKHÁC\n")
        _code, out, _err = self.run_book()
        self.assertIn("chap1", next(ln for ln in out.splitlines() if "glossary" in ln and "OEBPS/" in ln))
        self.write("glossary.txt", self.GLOSSARY)
        _code, out, _err = self.run_book()
        self.assertIn("chap2", next(ln for ln in out.splitlines() if "glossary" in ln and "OEBPS/" in ln))

    def test_another_book_in_the_same_cache_is_noticed(self):
        self.run_book()
        make_book(self.path("khac.epub"), {"chap1": page("<p>Another story.</p>").encode()})
        _code, out, _err = self.run_book(book="khac.epub")
        self.assertIn("trang nguồn", next(ln for ln in out.splitlines() if "OEBPS/chap1" in ln))

    def test_cache_from_before_is_used_and_called_unknown(self):
        self.run_book()
        for name in os.listdir(self.cache):
            if name.endswith(".meta.json"):
                os.unlink(os.path.join(self.cache, name))
        files._write_json(os.path.join(self.cache, "meta.json"), {"fingerprint": "x", "config": {}})
        sent = []
        _code, out, _err = self.run_book(sent)
        self.assertEqual(sent, [])
        self.assertIn("không rõ cấu hình", out)
        self.assertIn("chap1", out)


class TestRetiredChapter(InTempDir):
    def test_every_file_of_the_chapter_moves_and_nothing_else(self):
        cache_path = self.path("goc_vi_cache")
        mine = ["a.x.html", "a.x.qa.json", "a.x.lint.json", "a.x.qa_state.json", "a.x.pre-fix.html", "a.x.meta.json"]
        others = ["a.x.html.html", "b.html", "manifest.json"]
        for name in mine + others:
            files._atomic_write_text(os.path.join(cache_path, name), name)
        for round_ in ("lan-1", "lan-2"):
            files._atomic_write_text(os.path.join(cache_path, "a.x.html"), round_)
            target = cache.retire_chapters(cache_path, ["a.x"])
            self.assertEqual(target, self.path("cache-cu", round_))
            self.assertEqual(sorted(os.listdir(cache_path)), sorted(others))
        self.assertEqual(sorted(os.listdir(self.path("cache-cu", "lan-1"))), sorted(mine))
        self.assertIsNone(cache.retire_chapters(cache_path, ["a.x"]))

    def test_a_chapter_translated_again_is_reviewed_again(self):
        """Moving only the .html left the old report behind, so the new text was never reviewed."""
        make_book(self.path("goc.epub"))
        cache_path, sent = self.path("goc_vi_cache"), []
        run_main(self.path("goc.epub"), "--out", self.path("v.epub"))
        os.unlink(os.path.join(cache_path, "OEBPS__chap1.xhtml.html"))
        run_main(self.path("goc.epub"), "--out", self.path("v.epub"), answer=fake_model(sent))
        self.assertEqual(sent.count("QA"), 1)
        self.assertIn("OEBPS__chap1.xhtml.qa.json", os.listdir(self.path("cache-cu", "lan-1")))


class TestLintExitCode(InTempDir):
    def lint(self, *cached):
        make_book(self.path("goc.epub"))
        for name in cached:
            files._atomic_write_text(self.path("c", f"OEBPS__{name}.xhtml.html"),
                                  page("<h1>Chương</h1><p>Một câu “dài” vừa đủ để lint không kêu ca gì về độ dài.</p>"))
        with mock.patch.object(check, "lint_chapter", return_value=[]):
            return run_main(self.path("goc.epub"), "--lint", "--cache-dir", self.path("c"))

    def test_nothing_cached_is_a_failure(self):
        code, out, err = self.lint()
        self.assertEqual(code, 1)
        self.assertIn("OEBPS/chap1.xhtml", out + err)

    def test_missing_chapter_is_named_and_fails(self):
        code, out, err = self.lint("chap1")
        self.assertEqual(code, 1)
        self.assertIn("OEBPS/chap2.xhtml", out + err)

    def test_complete_and_clean_passes(self):
        self.assertEqual(self.lint("chap1", "chap2")[0], 0)


class TestNoWastedCalls(InTempDir):
    def many(self):
        make_book(self.path("goc.epub"))
        book = epub.read_epub(self.path("goc.epub"))
        opf = book["entries"][book["opf_name"]].decode()
        names = [f"x{i}" for i in range(8)]
        opf = opf.replace("</manifest>", "".join(
            f'<item id="{n}" href="{n}.xhtml" media-type="application/xhtml+xml"/>' for n in names) + "</manifest>")
        opf = opf.replace("</spine>", "".join(f'<itemref idref="{n}"/>' for n in names) + "</spine>")
        make_book(self.path("goc.epub"), {n: page(f"<p>Chapter {n}.</p>").encode() for n in names},
                  {book["opf_name"]: opf.encode()})

    def test_interrupt_stops_the_queued_chapters(self):
        self.many()
        sent = []

        def interrupted(futures):
            next(iter(futures)).result()
            raise KeyboardInterrupt

        def slow(*args, **kwargs):
            threading.Event().wait(0.05)
            return fake_model(sent)(*args, **kwargs)
        with mock.patch.object(run, "as_completed", interrupted), self.assertRaises(KeyboardInterrupt):
            run_main(self.path("goc.epub"), "--parallel", "2", "--no-qa", answer=slow)
        self.assertLess(len(sent), 8)

    def test_no_credit_stops_the_whole_run_at_once(self):
        self.many()
        calls = []

        def broke(request, timeout=None):
            calls.append(1)
            raise urllib.error.HTTPError("u", 402, "x", {}, io.BytesIO(b'{"error": {"message": "no credit"}}'))
        with mock.patch.object(urllib.request, "urlopen", broke), mock.patch.object(model, "OPENROUTER_KEYS", ["k"]):
            code, _out, err = run_main(self.path("goc.epub"), answer=model.translate)
        self.assertEqual((code, len(calls)), (1, 1))
        self.assertIn("no credit", err)

    def test_a_second_key_is_tried_when_the_first_has_no_credit(self):
        used = []

        def answer(request, timeout=None):
            used.append(request.headers["Authorization"])
            if used[-1].endswith("a"):
                raise urllib.error.HTTPError("u", 402, "x", {}, io.BytesIO(b"{}"))
            return contextlib.closing(io.BytesIO(b'{"choices": [{"message": {"content": "ok"}}]}'))
        with mock.patch.object(urllib.request, "urlopen", answer), mock.patch.dict(model._KEY_IDX, OPENROUTER=0), \
                mock.patch.object(model, "OPENROUTER_KEYS", ["a", "b"]), mock.patch.object(time, "sleep"):
            self.assertEqual(model.translate("m", "s", "u", 0, 1, 1), "ok")

    def test_broken_package_is_reported_before_the_model_is_called(self):
        make_book(self.path("goc.epub"))
        with zipfile.ZipFile(self.path("goc.epub")) as z:
            entries = {n: z.read(n) for n in z.namelist() if not n.endswith(".css")}
        with zipfile.ZipFile(self.path("goc.epub"), "w") as z:
            for name, data in entries.items():
                z.writestr(name, data)
        for flags in ((), ("--dry-run",)):
            sent = []
            code, _out, err = run_main(self.path("goc.epub"), *flags, answer=fake_model(sent))
            self.assertNotEqual(code, 0)
            self.assertIn("style.css", err)
            self.assertEqual(sent, [])


class TestManifest(InTempDir):
    def test_run_records_the_book_and_no_key(self):
        make_book(self.path("goc.epub"))
        with mock.patch.object(model, "OPENROUTER_KEYS", ["sk-or-secret"]):
            run_main(self.path("goc.epub"))
        manifest = files._read_json(self.path("goc_vi_cache", "manifest.json"))
        self.assertEqual((manifest["input"], manifest["documents"]["spine"]), ("goc.epub", 2))
        self.assertNotIn("sk-or", json.dumps(manifest))
