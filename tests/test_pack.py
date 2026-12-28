"""The packed book is checked against its source, and lost text is never passed."""

import os
import tempfile
import unittest
import zipfile
from pathlib import Path

from helpers import run_nori
from sample import make_sample


class TestPack(unittest.TestCase):
    def test_check_script_packs_and_fails_on_lost_text(self):
        with tempfile.TemporaryDirectory() as tmp:
            src = Path(tmp, "source.epub")
            make_sample(src, "en")
            with zipfile.ZipFile(src) as z:
                z.extractall(Path(tmp, "work"))
            Path(tmp, "screenshots").mkdir()
            old_shot = Path(tmp, "screenshots", "01-cu.png")
            old_shot.touch()
            env = {**os.environ, "PATH": ""}  # no epubcheck: must not count as passed
            done = run_nori("pack", tmp, env=env)
            self.assertNotEqual(done.returncode, 0)
            self.assertIn("KHỚP", done.stdout)
            self.assertIn("EPUBCheck: CHƯA CHẠY", done.stdout)
            self.assertFalse(old_shot.exists())
            with zipfile.ZipFile(Path(tmp, "formatted.epub")) as z:
                first = z.infolist()[0]
            self.assertEqual((first.filename, first.compress_type), ("mimetype", zipfile.ZIP_STORED))
            self.assertIn("Bố cục: ĐẠT", done.stdout)
            before = Path(tmp, "formatted.epub").read_bytes()
            chapter = Path(tmp, "work", "OEBPS", "chap1.xhtml")
            chapter.write_text(
                chapter.read_text(encoding="utf-8")
                .replace("stormy ", "")
                .replace("</h1>", " khác</h1><p>* * *</p><p class='br'>* * *</p><p>&#160;</p>"),
                encoding="utf-8",
            )
            done = run_nori("pack", tmp, env=env)
            self.assertIn("LỆCH", done.stdout)
            self.assertIn("ngắt cảnh chưa có class br: 1", done.stdout)
            self.assertIn("đoạn trống: 1", done.stdout)
            self.assertIn("tiêu đề không có trong mục lục: Chapter One khác", done.stdout)
            self.assertNotEqual(before, Path(tmp, "formatted.epub").read_bytes())
            done = run_nori(
                "pack",
                tmp,
                "--accept-layout",
                "OEBPS/a.xhtml",
                env=env,
            )
            self.assertIn("Bố cục: ĐẠT, 3 chỗ đã giải thích", done.stdout)
            self.assertIn("LỆCH", done.stdout)

    def test_exact_punctuation_step(self):
        """After punctuation, only that tool's own changes may separate the book from its source."""
        head = '<h4>1. Mở đầu</h4><p>Cậu nói:"Thật à ? " rồi đi...</p>'
        good = "<h1>1. Mở đầu</h1><p>Cậu nói: “Thật à?” rồi đi…</p>"
        exact = "So dấu câu chính xác: "
        cases = (
            (good, "ĐẠT", "ĐẠT"),
            (good.replace("à?", "à"), "LỆCH", "LỆCH"),
            (good.replace("1. Mở", "1 Mở"), "LỆCH", "LỆCH"),
            # Only the exact step sees these.
            (good.replace("“Thật", "”Thật"), "ĐẠT", "LỆCH"),
            (good.replace("nói: “", "nói:“"), "ĐẠT", "LỆCH"),
            (good.replace("đi…", "đi.."), "ĐẠT", "LỆCH"),
        )
        with tempfile.TemporaryDirectory() as tmp:
            src = Path(tmp, "source.epub")
            make_sample(src, "en")
            with zipfile.ZipFile(src) as z:
                entries = {n: z.read(n) for n in z.namelist()}
            page = entries["OEBPS/chap1.xhtml"].decode()
            start, end = page.index("<body>") + 6, page.index("</body>")

            def with_body(body):
                return {
                    **entries,
                    "OEBPS/chap1.xhtml": (page[:start] + body + page[end:]).encode(),
                    # The untouched chapter would need the tool's own changes too.
                    "OEBPS/chap2.xhtml": page.encode()[:start] + b"<p>Xong.</p>" + page.encode()[end:],
                }

            with zipfile.ZipFile(src, "w") as z:
                for name, data in with_body(head).items():
                    z.writestr(name, data)
            for body, loose, strict in cases:
                with self.subTest(body):
                    for name, data in with_body(body).items():
                        path = Path(tmp, "work", name)
                        path.parent.mkdir(parents=True, exist_ok=True)
                        path.write_bytes(data)
                    done = run_nori(
                        "pack",
                        tmp,
                        "--punctuation-fixed",
                        env={**os.environ, "PATH": ""},
                    )
                    self.assertIn(f"(bỏ qua dấu câu): {loose}", done.stdout)
                    self.assertIn(exact + strict, done.stdout)


if __name__ == "__main__":
    unittest.main()
