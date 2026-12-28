"""Whole runs: ways to lose text, overwrite a book, mix caches, or claim to be done when it is not."""

import io
import json
import os
import subprocess
import sys
import threading
import unittest
import urllib.error
import urllib.request
import zipfile
from email.message import Message
from unittest import mock

from helpers import BookCase, FakeModel, make_book, page, read_zip

from nori import model, run
from nori.files import read_json, write_json, write_text


class RunCase(BookCase):
    def setUp(self):
        super().setUp()
        self.book, self.out, self.cache = self.dir / "source.epub", self.dir / "v.epub", self.dir / "source_vi_cache"

    def translate(self, *flags, fake=None, book=None):
        self.fake = fake or FakeModel()
        code, self.stdout, self.stderr = self.run_command(
            run.main, book or self.book, "--out", self.out, "--cache-dir", self.cache, *flags, fake=self.fake
        )
        return code

    def result(self, name="chap1"):
        return read_zip(self.out)[f"OEBPS/{name}.xhtml"].decode("utf-8")


class TestEncoding(RunCase):
    TEXT = "清晨、雪が Snow fell."

    def page(self, declared, codec, text=TEXT):
        self.setUp()
        make_book(
            self.book,
            {
                "chap1": page(
                    f"<p>{text}</p>", declaration=declared and f"<?xml version='1.0' encoding='{declared}'?>"
                ).encode(codec)
            },
        )
        return self.translate()

    def test_declared_encoding_reaches_the_model_and_the_book(self):
        for declared, codec in (
            ("utf-16", "utf-16"),
            ("gb2312", "gb18030"),
            ("Shift_JIS", "cp932"),
            ("iso-2022-jp", "iso-2022-jp"),
        ):
            with self.subTest(declared):
                self.assertEqual(self.page(declared, codec), 0)
                self.assertIn(self.TEXT, self.fake.sent)
                self.assertIn("[VI] " + self.TEXT, self.result())
                self.assertIn("encoding='utf-8'", self.result())

    def test_charset_in_a_meta_tag(self):
        make_book(
            self.book,
            {
                "chap1": page(
                    f"<p>{self.TEXT}</p>", head='<meta charset="gbk"/><title>t</title>', declaration=""
                ).encode("gbk")
            },
        )
        self.assertEqual(self.translate(), 0)
        self.assertIn(self.TEXT, self.result())
        self.assertIn('charset="utf-8"', self.result())

    def test_ascii_page_loses_a_label_that_vietnamese_would_break(self):
        for declared in ("us-ascii", "iso-8859-1", "windows-1252"):
            self.page(declared, "ascii", "Snow.")
            self.assertIn("encoding='utf-8'", self.result())

    def test_uncertain_encoding_stops_before_the_model(self):
        for declared, codec, text in (
            ("", "gbk", self.TEXT),
            ("utf-8", "gbk", self.TEXT),
            ("gbk", "utf-8", self.TEXT),
            ("x-none", "latin-1", "é"),
        ):
            with self.subTest(declared=declared, codec=codec):
                self.assertEqual(self.page(declared, codec, text), 1)
                self.assertIn("OEBPS/chap1.xhtml", self.stderr)
                self.assertEqual((self.fake.sent, self.out.exists()), ([], False))


class TestInputsAreNeverOverwritten(RunCase):
    def setUp(self):
        super().setUp()
        make_book(self.book)
        self.before = self.book.read_bytes()

    def test_every_spelling_of_the_input_is_refused_before_the_model(self):
        (self.dir / "link.epub").symlink_to(self.book)
        os.link(self.book, self.dir / "hard.epub")
        (self.dir / "folder").symlink_to(self.dir)
        for out in (
            self.book,
            self.dir / "link.epub",
            self.dir / "hard.epub",
            self.dir / "folder" / "source.epub",
            os.path.relpath(self.book),
            f"{self.dir}/folder/../{self.dir.name}/source.epub",
        ):
            for flags in ((), ("--dry-run",)):
                with self.subTest(out=out, flags=flags):
                    self.out = out
                    self.assertEqual(self.translate(*flags), 1)
                    self.assertIn("ghi đè", self.stderr)
                    self.assertEqual((self.fake.sent, self.book.read_bytes()), ([], self.before))

    def test_support_files_are_inputs_too(self):
        self.out = self.dir / "glossary.txt"
        self.out.write_text("night\tđêm\n", encoding="utf-8")
        self.assertEqual(self.translate(), 1)
        self.assertEqual(self.out.read_text(encoding="utf-8"), "night\tđêm\n")

    def test_pack_refuses_when_the_result_is_the_original(self):
        (self.dir / "formatted.epub").symlink_to("source.epub")
        with zipfile.ZipFile(self.book) as z:
            z.extractall(self.dir / "work")
        done = subprocess.run([sys.executable, "-m", "nori", "pack", self.dir], capture_output=True, text=True)
        self.assertNotEqual(done.returncode, 0)
        self.assertIn("ghi đè", done.stderr)
        self.assertEqual(self.book.read_bytes(), self.before)


class TestCacheReuse(RunCase):
    GLOSSARY = "night\tđêm\nletter\tlá thư\n"

    def setUp(self):
        super().setUp()
        make_book(self.book)
        self.write("glossary.txt", self.GLOSSARY)
        self.write("cast.txt", "She\txưng tôi\n@ch2 He\txưng ta\n")

    def write(self, name, text):
        (self.dir / name).write_text(text, encoding="utf-8")

    def reuse(self):
        """Run again; the lines that name an outdated chapter."""
        self.assertEqual(self.translate(), 0)
        self.assertEqual(self.fake.sent, [])
        return [line.strip() for line in self.stdout.splitlines() if ": đổi " in line]

    def test_same_setup_says_nothing(self):
        self.translate()
        self.assertEqual(self.reuse(), [])
        self.assertNotIn("[cache]", self.stdout)

    def test_only_the_chapters_a_change_touches_are_listed(self):
        self.translate()
        self.write("glossary.txt", self.GLOSSARY.replace("đêm", "ban đêm"))
        self.assertEqual(self.reuse(), ["1 OEBPS/chap1.xhtml: đổi glossary"])
        self.write("glossary.txt", self.GLOSSARY)
        self.write("cast.txt", "She\txưng tôi\n@ch2 He\txưng tao\n")
        self.assertEqual(self.reuse(), ["2 OEBPS/chap2.xhtml: đổi cast"])

    def test_interrupted_run_remembers_each_setup(self):
        """Stopped after chapter 1, glossary changed, resumed, glossary changed back."""

        class Stops(FakeModel):
            def __call__(self, backend, system, user, **options):
                if "letter" in user:
                    raise KeyboardInterrupt
                return super().__call__(backend, system, user, **options)

        with self.assertRaises(KeyboardInterrupt):
            self.translate(fake=Stops())
        self.write("glossary.txt", "night\tKHÁC\nletter\tKHÁC\n")
        self.assertEqual(self.translate(), 0)
        self.assertIn("1 OEBPS/chap1.xhtml: đổi glossary", self.stdout)
        self.write("glossary.txt", self.GLOSSARY)
        self.assertEqual(self.reuse(), ["2 OEBPS/chap2.xhtml: đổi glossary"])

    def test_another_book_in_the_same_cache_is_noticed(self):
        self.translate()
        make_book(self.book, {"chap1": page("<p>Another story.</p>")})
        self.assertIn("đổi trang nguồn", self.reuse()[0])

    def test_cache_from_an_earlier_version_is_used_and_called_unknown(self):
        self.translate()
        for path in self.cache.glob("*.meta.json"):
            path.unlink()
        write_json(self.cache / "meta.json", {"fingerprint": "x", "config": {}})
        self.assertEqual(self.reuse(), [])
        self.assertIn("2 chương không rõ cấu hình", self.stdout)

    def test_a_chapter_translated_again_is_reviewed_again(self):
        """A report left behind used to pass for a review of the new text."""
        self.translate()
        (self.cache / "OEBPS__chap1.xhtml.html").unlink()
        self.translate()
        self.assertEqual(self.fake.sent.count("QA"), 1)
        self.assertTrue((self.dir / "old-cache" / "run-1" / "OEBPS__chap1.xhtml.qa.json").exists())

    def test_svg_names_lowercased_by_an_earlier_version_are_restored(self):
        make_book(self.book, {"chap1": page('<div><svg viewBox="0 0 1 1"></svg></div><p>Hi.</p>')})
        write_text(self.cache / "OEBPS__chap1.xhtml.html", page('<div><svg viewbox="0 0 1 1"></svg></div><p>Chào.</p>'))
        self.translate()
        self.assertIn("viewBox", self.result())


class TestExitCodes(RunCase):
    def test_failed_chapter_is_named_and_a_page_without_text_is_not(self):
        class Fails(FakeModel):
            def __call__(self, backend, system, user, **options):
                if "BAD" in user:
                    raise model.BackendError("boom")
                return super().__call__(backend, system, user, **options)

        make_book(self.book, {"chap2": page("<p>BAD</p>")})
        self.assertEqual(self.translate("--no-qa", fake=Fails()), 1)
        self.assertIn("OEBPS/chap2.xhtml", self.stderr.splitlines()[-1])
        self.assertIn("Đã dịch 1/2 chương", self.stdout)
        self.assertIn("[VI]", self.result())
        make_book(self.book, {"chap2": page("<img src='x.jpg' alt=''/>")}, {"OEBPS/x.jpg": b"x"})
        self.assertEqual(self.translate(), 0)
        self.assertIn("Đã dịch 1/1 chương", self.stdout)

    def test_failed_review_keeps_the_chapter_and_its_repair(self):
        class NoReview(FakeModel):
            def __call__(self, backend, system, user, **options):
                if user.startswith("SOURCE:"):
                    raise model.BackendError("busy")
                return super().__call__(backend, system, user, **options)

        make_book(self.book, {"chap1": page("<p>Nobody came to the door.</p>")})
        write_text(self.cache / "OEBPS__chap1.xhtml.html", page("<p>Nobody came to the door.</p>"))
        self.assertEqual(self.translate(fake=NoReview()), 0)
        self.assertIn("chưa QA được", self.stderr)
        self.assertIn("[VI] Nobody", self.result())

    def test_lint_fails_on_missing_chapters_and_passes_a_clean_book(self):
        make_book(self.book)
        fine = {
            "chap1": "<h1>Chương Một</h1><p>Đó là một đêm tối và bão. "
            "<i>Gió hú</i> qua rặng thông. Cô thì thào: “Đừng đi.”</p>",
            "chap2": "<h1>Chương Hai</h1><p>Anh mở lá thư bằng đôi tay <b>run rẩy</b> rồi đọc dòng đầu tiên.</p>",
        }
        for name, body in [(None, ""), *fine.items()]:
            if name:
                write_text(self.cache / f"OEBPS__{name}.xhtml.html", page(body))
            code = self.translate("--lint")
            missing = [n for n in fine if not (self.cache / f"OEBPS__{n}.xhtml.html").exists()]
            self.assertEqual(code, 1 if missing else 0, self.stdout)
            for n in missing:
                self.assertRegex(self.stdout, f"THIẾU.*{n}")
        self.assertEqual(self.fake.sent, [])

    def test_manifest_records_the_book_and_no_key(self):
        make_book(self.book)
        with mock.patch.object(model, "api_keys", return_value=["sk-or-secret"]):
            self.translate()
        manifest = read_json(self.cache / "manifest.json")
        self.assertEqual((manifest["input"], manifest["chapters"], manifest["translated"]), ("source.epub", 2, 2))
        self.assertNotIn("sk-or", json.dumps(manifest))


class TestNoWastedCalls(RunCase):
    def many(self):
        make_book(self.book)
        names = [f"x{i}" for i in range(8)]
        opf = read_zip(self.book)["OEBPS/content.opf"].decode()
        opf = opf.replace(
            "</manifest>",
            "".join(f'<item id="{n}" href="{n}.xhtml" media-type="application/xhtml+xml"/>' for n in names)
            + "</manifest>",
        )
        opf = opf.replace("</spine>", "".join(f'<itemref idref="{n}"/>' for n in names) + "</spine>")
        make_book(self.book, {n: page(f"<p>Chapter {n}.</p>") for n in names}, {"OEBPS/content.opf": opf.encode()})

    def test_interrupt_stops_the_queued_chapters(self):
        self.many()

        class Slow(FakeModel):
            def __call__(self, *args, **options):
                threading.Event().wait(0.05)
                return super().__call__(*args, **options)

        def interrupted(futures):
            next(iter(futures)).result()
            raise KeyboardInterrupt

        with mock.patch.object(run, "as_completed", interrupted), self.assertRaises(KeyboardInterrupt):
            self.translate("--parallel", 2, "--no-qa", fake=Slow())
        self.assertLess(len(self.fake.sent), 8)

    def test_no_credit_or_no_host_stops_the_whole_run_at_once(self):
        for code, reason in ((402, "no credit"), (404, "No endpoints found")):
            with self.subTest(code):
                self.stops_after_one_call(code, reason)

    def stops_after_one_call(self, status, reason):
        self.many()
        calls = []

        def broke(request, timeout=None):
            calls.append(1)
            raise urllib.error.HTTPError(
                "u", status, "x", Message(), io.BytesIO(json.dumps({"error": {"message": reason}}).encode())
            )

        with (
            mock.patch.object(urllib.request, "urlopen", broke),
            mock.patch.object(model, "api_keys", return_value=["k"]),
            mock.patch("sys.stdout", io.StringIO()),
            mock.patch("sys.stderr", io.StringIO()) as err,
            mock.patch("time.sleep"),
        ):
            code = run.main([str(self.book), "--out", str(self.out)])
        self.assertEqual((code, len(calls)), (1, 1))
        self.assertEqual(err.getvalue().count(reason), 1)

    def test_a_result_folder_that_cannot_be_written_is_found_before_the_model(self):
        make_book(self.book)
        locked = self.dir / "locked"
        locked.mkdir()
        locked.chmod(0o500)
        self.addCleanup(locked.chmod, 0o700)
        for out, cache in ((locked / "v.epub", self.dir / "c"), (self.dir / "v.epub", locked / "c")):
            self.out, self.cache = out, cache
            self.assertEqual(self.translate(), 1)
            self.assertIn("LỖI", self.stderr)
            self.assertEqual(self.fake.sent, [])

    def test_a_book_without_a_spine_or_without_text_is_not_a_success(self):
        make_book(self.book)
        opf = read_zip(self.book)["OEBPS/content.opf"].decode()
        for change, reason in (
            (lambda s: s[: s.index("<spine>")] + "</package>", "spine"),
            (lambda s: s.replace('<itemref idref="c1"/>', "").replace('<itemref idref="c2"/>', ""), "spine"),
        ):
            make_book(self.book, extra={"OEBPS/content.opf": change(opf).encode()})
            self.assertEqual(self.translate(), 1)
            self.assertIn(reason, self.stderr)
        make_book(
            self.book, {name: page("<img src='x.jpg' alt=''/>") for name in ("chap1", "chap2")}, {"OEBPS/x.jpg": b"x"}
        )
        self.assertEqual(self.translate(), 1)
        self.assertIn("không có chương nào có chữ", self.stderr)

    def test_broken_package_or_support_file_is_reported_before_the_model(self):
        make_book(self.book)
        good = self.book.read_bytes()
        entries = {n: d for n, d in read_zip(self.book).items() if not n.endswith(".css")}
        with zipfile.ZipFile(self.book, "w") as z:
            for name, data in entries.items():
                z.writestr(name, data)
        for flags in ((), ("--dry-run",)):
            self.assertEqual(self.translate(*flags), 1)
            self.assertRegex(self.stderr, "style.css(.|\n)*nori repair")
            self.assertEqual(self.fake.sent, [])
        self.book.write_bytes(good)
        (self.dir / "glossary.txt").write_text("night đêm\n", encoding="utf-8")
        self.assertEqual(self.translate(), 1)
        self.assertEqual(self.fake.sent, [])


if __name__ == "__main__":
    unittest.main()
