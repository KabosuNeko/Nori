"""status, mark, retranslate and text on a folder in books/."""

import hashlib
import os
import unittest
import zipfile
from unittest import mock

from helpers import BookCase, FakeModel, make_book

from nori import pack, run, workspace
from nori.cache import retire
from nori.files import write_json, write_text


class TestRetire(BookCase):
    def test_every_file_of_the_chapter_moves_and_nothing_else(self):
        cache = self.dir / "source_vi_cache"
        mine = {"a.x" + e for e in (".html", ".qa.json", ".lint.json", ".qa_state.json", ".pre-fix.html", ".meta.json")}
        others = {"a.x.html.html", "b.html", "manifest.json"}
        for name in mine | others:
            write_text(cache / name, name)
        for round_ in ("run-1", "run-2"):
            write_text(cache / "a.x.html", round_)
            self.assertEqual(retire(cache, ["a.x"]), self.dir / "old-cache" / round_)
            self.assertEqual({p.name for p in cache.iterdir()}, others)
        self.assertEqual({p.name for p in (self.dir / "old-cache" / "run-1").iterdir()}, mine)
        self.assertIsNone(retire(cache, ["a.x"]))


class FolderCase(BookCase):
    def setUp(self):
        super().setUp()
        self.folder = self.dir / "sach"
        self.folder.mkdir()
        make_book(self.folder / "source.epub")
        (self.folder / "source.sha256").write_text(
            hashlib.sha256((self.folder / "source.epub").read_bytes()).hexdigest() + "  source.epub\n"
        )

    def write(self, *names, text=""):
        for name in names:
            (self.folder / name).write_text(text, encoding="utf-8")

    def translate(self):
        self.fake = FakeModel()
        self.assertEqual(
            self.run_command(
                run.main, self.folder / "source.epub", "--out", self.folder / "translated.epub", fake=self.fake
            )[0],
            0,
        )

    def next_step(self):
        """Last line of status."""
        code, out, _ = self.run_command(workspace.status, self.folder)
        self.assertEqual(code, 0)
        self.shown = out
        return out.splitlines()[-1]


class TestStatus(FolderCase):
    def test_a_translation_from_the_first_file_to_the_format_folder(self):
        # Nothing yet says whether this book is to be translated or only formatted.
        self.assertRegex(self.next_step(), "translate-epub.*format-epub")
        self.write("context.md", "glossary.txt", "cast.txt", "instructions.txt")
        self.assertIn("dịch thử", self.next_step())
        write_text(self.folder / "source_vi_cache" / "OEBPS__chap1.xhtml.html", "<p>Chào.</p>")
        self.assertIn("mark", self.next_step())
        self.assertIn("không rõ cấu hình", self.shown)
        self.run_command(workspace.mark, self.folder, "approved", "đổi  mob")
        self.assertIn("bước 6", self.next_step())
        self.assertIn("(đổi mob)", self.shown)
        self.assertIn("còn 1 chương: 2", self.shown)
        self.translate()
        self.assertIn("nori dialogue", self.next_step())
        self.assertIn("address.md chưa có chương 1, 2", self.shown)
        self.write(
            "address.md", text="# Xưng hô\n\n|Chương|Lời thoại|Chỗ sai|\n|---|---|---|\n|1|0||\n2 chỗ chưa chắc\n"
        )
        self.next_step()
        self.assertIn("address.md chưa có chương 2\n", self.shown)
        self.write("address.md", text="|1|0||\n| 2 | 3 | [4] tôi -> tao |\n")
        self.assertIn("reviewed", self.next_step())
        self.run_command(workspace.mark, self.folder, "reviewed")
        self.assertIn("bước 8", self.next_step())
        (self.dir / "sach-format").mkdir()
        self.assertIn("không còn bước nào", self.next_step())

    def test_what_changed_afterwards_reopens_a_step(self):
        self.test_a_translation_from_the_first_file_to_the_format_folder()
        later = (self.folder / "translated.epub").stat().st_mtime + 5
        os.utime(self.folder / "source_vi_cache" / "OEBPS__chap1.xhtml.html", (later, later))
        self.assertIn("dựng lại từ cache", self.next_step())
        self.write("glossary.txt", text="letter\tlá thư\n")
        later = workspace.marks(self.folder)["approved"][0] + 5
        os.utime(self.folder / "glossary.txt", (later, later))
        self.assertIn("hỏi lần một", self.next_step())
        self.assertIn("cũ: chương 2, đổi glossary", self.shown)
        with (self.folder / "source.epub").open("ab") as f:
            f.write(b" ")
        self.assertIn("bản gốc đã bị đổi", self.next_step())

    def test_a_vietnamese_book_shows_the_format_steps(self):
        with zipfile.ZipFile(self.folder / "source.epub") as z:
            opf = z.read("OEBPS/content.opf").replace(b">en<", b">vi<")
            z.extractall(self.folder / "x")
        make_book(self.folder / "source.epub", extra={"OEBPS/content.opf": opf})
        self.write("source.sha256", text=hashlib.sha256((self.folder / "source.epub").read_bytes()).hexdigest())
        self.assertIn("format-epub", self.next_step())
        with zipfile.ZipFile(self.folder / "source.epub") as z:
            z.extractall(self.folder / "work")
        self.assertIn("nori pack", self.next_step())
        self.run_command(pack.main, self.folder)
        self.assertNotIn("chưa chạy", self.next_step())
        page = self.folder / "work" / "OEBPS" / "chap1.xhtml"
        later = (self.folder / "formatted.epub").stat().st_mtime + 5
        os.utime(page, (later, later))
        self.next_step()
        self.assertIn("work/ sửa sau lần kiểm tra cuối", self.shown)
        write_json(
            self.folder / "check.json",
            {
                "formatted_sha256": hashlib.sha256((self.folder / "formatted.epub").read_bytes()).hexdigest(),
                "results": {"A": "ĐẠT"},
            },
        )
        os.utime(self.folder / "formatted.epub", (later, later))
        self.assertIn("mở từng ảnh", self.next_step())

    def test_pack_and_status_agree_on_the_original(self):
        """The download was filed away after its sum was recorded; that is not damage to source.epub."""
        with zipfile.ZipFile(self.folder / "source.epub") as z:
            z.extractall(self.folder / "work")
        mine = (self.folder / "source.sha256").read_text(encoding="utf-8")
        moved = "0" * 64 + "  books/khong-con/Sách tải về.epub\n"
        for recorded, result in (
            (mine, "Bản gốc không đổi: ĐẠT\n"),
            (moved + mine, "Bản gốc không đổi: ĐẠT, đã dời đi: books/khong-con/Sách tải về.epub\n"),
            (moved, "Bản gốc không đổi: CHƯA ĐẠT, source.epub khác mã đã ghi\n"),
        ):
            with self.subTest(recorded):
                self.write("source.sha256", text=recorded)
                with mock.patch("shutil.which", return_value=None):  # epubcheck has nothing to say here
                    self.assertIn(result, self.run_command(pack.main, self.folder)[1])
                self.next_step()
                self.assertEqual("source.epub khác mã đã ghi" in self.shown, "CHƯA ĐẠT" in result)

    def test_a_format_folder_is_known_by_its_files_when_the_language_is_wrong(self):
        with zipfile.ZipFile(self.folder / "source.epub") as z:
            z.extractall(self.folder / "work")
        self.assertIn("nori pack", self.next_step())
        self.assertNotIn("glossary", self.shown)

    def test_no_book_yet(self):
        code, _, err = self.run_command(workspace.status, self.dir / "khong-co")
        self.assertEqual(code, 1)
        self.assertIn("chép sách thành", err)
        (self.folder / "source.epub").write_bytes(b"khong phai zip")
        code, _, err = self.run_command(workspace.status, self.folder)
        self.assertEqual(code, 1)
        self.assertIn("nori repair", err)


class TestRetranslate(FolderCase):
    def test_chosen_chapters_are_translated_and_reviewed_again(self):
        self.write("glossary.txt")
        self.translate()
        self.write("address.md", text="|1|0||\n|2|3||\n")
        code, out, _ = self.run_command(workspace.retranslate, self.folder, "2")
        self.assertEqual(code, 0)
        self.assertIn("Bỏ dòng của chương 2 trong address.md", out)
        self.assertTrue((self.folder / "old-cache" / "run-1" / "OEBPS__chap2.xhtml.qa.json").exists())
        self.translate()
        self.assertEqual(self.fake.sent.count("QA"), 1)
        self.assertTrue(all("Chapter One" not in text for text in self.fake.sent))

    def test_a_chapter_named_twice_moves_once(self):
        write_text(self.folder / "source_vi_cache" / "OEBPS__chap1.xhtml.html", "<p>Một.</p>")
        code, out, _ = self.run_command(workspace.retranslate, self.folder, "1", "1-2", "OEBPS/chap1.xhtml")
        self.assertEqual(code, 0)
        self.assertIn("Đã chuyển 1 chương", out)

    def test_ways_to_name_a_chapter(self):
        spine = ["a", "b", "c"]
        self.assertEqual([workspace.pick(spine, t) for t in ("2", "1-3", "c")], [["b"], spine, ["c"]])
        for wrong in ("0", "4", "2-9", "3-1", "x", "-1", ""):
            with self.assertRaises(ValueError, msg=wrong):
                workspace.pick(spine, wrong)

    def test_nothing_to_move_is_reported(self):
        self.assertEqual(self.run_command(workspace.retranslate, self.folder, "1")[0], 1)


class TestText(FolderCase):
    def test_files_carry_the_spine_number(self):
        self.assertEqual(self.run_command(workspace.text, self.folder)[0], 0)
        self.assertEqual(sorted(p.name for p in (self.folder / "source-txt").iterdir()), ["001.txt", "002.txt"])
        self.assertIn("He opened the letter", (self.folder / "source-txt" / "002.txt").read_text(encoding="utf-8"))


if __name__ == "__main__":
    unittest.main()
