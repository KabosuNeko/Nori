"""Every command reports a file it cannot use the same way: one line, code 1, no traceback."""

import os
import subprocess
import sys
import unittest
import zipfile
from unittest import mock

from helpers import BookCase, make_book, page

from nori import __main__, workspace


class TestFileErrors(BookCase):
    def setUp(self):
        super().setUp()
        self.folder = self.dir / "sach"
        self.folder.mkdir()
        self.source = self.folder / "source.epub"

    def nori(self, *argv):
        with mock.patch.object(sys, "argv", ["nori", *map(str, argv)]):
            return self.run_command(lambda _: __main__.main())

    def commands(self):
        yield "status", self.folder
        yield "text", self.folder
        yield "terms", self.folder
        yield "dialogue", self.folder
        yield "retranslate", self.folder, "1"
        yield "translate", self.source
        yield "trial", self.source, "1", self.dir / "t.epub"
        yield "compare", self.source, self.source

    def assert_reported(self, *argv):
        code, _, err = self.nori(*argv)
        self.assertEqual(code, 1, err)
        self.assertEqual(err.count("LỖI: "), 1, err)
        self.assertTrue(err.startswith("LỖI: "), err)
        return err

    def cut_zip(self):
        """A download damaged in the middle: the list of files is fine, one of them does not unpack."""
        make_book(self.source, {"chap1": page("<p>" + os.urandom(3000).hex() + "</p>")})
        with zipfile.ZipFile(self.source) as z:
            entries = {name: z.read(name) for name in z.namelist()}
        with zipfile.ZipFile(self.source, "w", zipfile.ZIP_DEFLATED) as z:
            for name, data in entries.items():
                z.writestr(name, data)
            at = z.getinfo("OEBPS/chap1.xhtml").header_offset
        data = bytearray(self.source.read_bytes())
        data[at + 60 : at + 160] = b"\xff" * 100
        self.source.write_bytes(data)

    def test_missing_and_damaged_books(self):
        def not_a_zip():
            self.source.write_bytes(b"khong phai zip")

        for prepare in (lambda: None, not_a_zip, self.cut_zip):
            prepare()
            for argv in self.commands():
                with self.subTest(argv[0], prepare=prepare):
                    self.assert_reported(*argv)

    def test_other_files_that_cannot_be_read(self):
        (self.dir / "c.html").write_text("<p>“Tôi”</p>", encoding="utf-8")
        (self.dir / "work").mkdir()
        (self.dir / "work" / "a.xhtml").write_bytes("<p>é</p>".encode("latin-1"))
        for argv in (
            ("pronouns", self.dir / "c.html", self.dir / "khong-co.tsv"),
            ("punctuation", self.dir / "work"),
            ("repair", self.dir / "khong-co.epub"),
        ):
            with self.subTest(argv[0]):
                self.assert_reported(*argv)

    def test_the_next_step_is_still_shown(self):
        self.assertIn("\nBước kế: chép sách thành", self.assert_reported("status", self.folder))
        self.source.write_bytes(b"khong phai zip")
        self.assertRegex(self.assert_reported("status", self.folder), r"\nBước kế: .*nori repair")
        self.assertRegex(self.assert_reported("translate", self.source), r"\nChưa gọi model.\n(.*)nori repair")

    def test_pack_finishes_its_report_on_a_package_it_cannot_read(self):
        make_book(self.source)
        with zipfile.ZipFile(self.source) as z:
            z.extractall(self.folder / "work")
        (self.folder / "work" / "OEBPS" / "content.opf").write_text("<package", encoding="utf-8")
        code, out, err = self.nori("pack", self.folder)
        self.assertEqual(code, 1)
        self.assertIn("LỖI: không phải EPUB", err)
        self.assertRegex(out, "TỔNG KẾT\n.*So chữ và ảnh: LỆCH")

    def test_pack_finishes_its_report_on_a_source_it_cannot_read(self):
        make_book(self.source)
        with zipfile.ZipFile(self.source) as z:
            z.extractall(self.folder / "work")
        self.source.write_bytes(b"khong phai zip")
        code, out, err = self.nori("pack", self.folder)
        self.assertEqual((code, err.count("LỖI: không phải EPUB")), (1, 1), err)
        self.assertRegex(
            out, "TỔNG KẾT\n.*So chữ và ảnh: LỆCH.*\n  Bố cục: ĐẠT\n.*EPUBCheck: .*\n.*Bản gốc không đổi: "
        )

    def test_a_wrong_call_is_still_code_2(self):
        make_book(self.source)
        for argv in (("retranslate", self.folder, "9"), ("dialogue", self.folder, "9"), ("pack", self.folder), ("x",)):
            with self.subTest(argv[0]):
                self.assertEqual(self.nori(*argv)[0], 2)

    def test_a_mistake_in_the_code_keeps_its_traceback(self):
        with mock.patch.object(workspace, "open_folder", side_effect=TypeError("bug")), self.assertRaises(TypeError):
            self.nori("status", self.folder)

    def test_the_real_command(self):
        done = subprocess.run(
            [sys.executable, "-m", "nori", "trial", self.source, "1", self.dir / "t.epub"],
            capture_output=True,
            text=True,
        )
        self.assertEqual((done.returncode, done.stderr.count("\n")), (1, 1), done.stderr)


if __name__ == "__main__":
    unittest.main()
