"""The skills stay loadable by both agents and their helper keeps cache names stable."""
import collections
import importlib.util
import os
import re
import subprocess
import sys
import tempfile
import unittest
import zipfile
from pathlib import Path

import translate_epub as te
from sample import make_sample

ROOT = Path(__file__).resolve().parents[1]
SKILLS = ROOT / ".agents" / "skills"


class TestSkills(unittest.TestCase):
    def test_both_locations_names_and_links(self):
        for name in ("format-epub", "translate-epub"):
            skill = SKILLS / name / "SKILL.md"
            self.assertTrue(skill.samefile(ROOT / ".claude" / "skills" / name / "SKILL.md"))
            text = skill.read_text(encoding="utf-8")
            self.assertRegex(text, rf"\A---\nname: {name}\ndescription: \S")
            for link in re.findall(r"\]\((?!http)([^)#]+)\)", text):
                self.assertTrue((skill.parent / link).exists(), link)

    def test_trial_epub_keeps_the_first_chapters_and_their_names(self):
        with tempfile.TemporaryDirectory() as tmp:
            src, out = os.path.join(tmp, "a.epub"), os.path.join(tmp, "b.epub")
            make_sample(src, "en")
            cmd = [sys.executable, str(SKILLS / "translate-epub" / "trial_epub.py"), src, "1", out]
            subprocess.run(cmd, check=True, capture_output=True)
            self.assertEqual(te.read_epub(out)["spine"], te.read_epub(src)["spine"][:1])
            self.assertNotEqual(subprocess.run(cmd, capture_output=True).returncode, 0)

    def test_check_script_packs_and_fails_on_lost_text(self):
        script = str(SKILLS / "format-epub" / "kiem_tra.py")
        with tempfile.TemporaryDirectory() as tmp:
            src = os.path.join(tmp, "goc.epub")
            make_sample(src, "en")
            with zipfile.ZipFile(src) as z:
                z.extractall(os.path.join(tmp, "work"))
            os.mkdir(os.path.join(tmp, "anh"))
            old_shot = os.path.join(tmp, "anh", "01-cu.png")
            open(old_shot, "w").close()
            env = {**os.environ, "PATH": ""}  # no epubcheck: must not count as passed
            run = subprocess.run([sys.executable, script, tmp], capture_output=True, text=True, env=env)
            self.assertNotEqual(run.returncode, 0)
            self.assertIn("KHỚP", run.stdout)
            self.assertIn("EPUBCheck: CHƯA CHẠY", run.stdout)
            self.assertFalse(os.path.exists(old_shot))
            with zipfile.ZipFile(os.path.join(tmp, "sau.epub")) as z:
                first = z.infolist()[0]
            self.assertEqual((first.filename, first.compress_type), ("mimetype", zipfile.ZIP_STORED))
            self.assertIn("Bố cục: ĐẠT", run.stdout)
            chapter = Path(tmp, "work", "OEBPS", "chap1.xhtml")
            chapter.write_text(chapter.read_text(encoding="utf-8").replace("stormy ", "").replace(
                "</h1>", " khác</h1><p>* * *</p><p class='br'>* * *</p><p>&#160;</p>"), encoding="utf-8")
            run = subprocess.run([sys.executable, script, tmp], capture_output=True, text=True, env=env)
            self.assertIn("LỆCH", run.stdout)
            self.assertIn("ngắt cảnh chưa có class br: 1", run.stdout)
            self.assertIn("đoạn trống: 1", run.stdout)
            self.assertIn("tiêu đề không có trong mục lục: Chapter One khác", run.stdout)

    def test_exact_punctuation_step(self):
        """After dau_cau.py, only that tool's own changes may separate the book from its source."""
        script = str(SKILLS / "format-epub" / "kiem_tra.py")
        head = "<h4>1. Mở đầu</h4><p>Cậu nói:\"Thật à ? \" rồi đi...</p>"
        good = "<h1>1. Mở đầu</h1><p>Cậu nói: “Thật à?” rồi đi…</p>"
        exact = "So dấu câu chính xác: "
        cases = ((good, "ĐẠT", "ĐẠT"),
                 (good.replace("à?", "à"), "LỆCH", "LỆCH"),
                 (good.replace("1. Mở", "1 Mở"), "LỆCH", "LỆCH"),
                 # Only the exact step sees these.
                 (good.replace("“Thật", "”Thật"), "ĐẠT", "LỆCH"),
                 (good.replace("nói: “", "nói:“"), "ĐẠT", "LỆCH"),
                 (good.replace("đi…", "đi.."), "ĐẠT", "LỆCH"))
        with tempfile.TemporaryDirectory() as tmp:
            src = os.path.join(tmp, "goc.epub")
            make_sample(src, "en")
            with zipfile.ZipFile(src) as z:
                entries = {n: z.read(n) for n in z.namelist()}
            page = entries["OEBPS/chap1.xhtml"].decode()
            start, end = page.index("<body>") + 6, page.index("</body>")

            def with_body(body):
                return {**entries, "OEBPS/chap1.xhtml": (page[:start] + body + page[end:]).encode(),
                        # The untouched chapter would need the tool's own changes too.
                        "OEBPS/chap2.xhtml": page.encode()[:start] + b"<p>Xong.</p>" + page.encode()[end:]}
            with zipfile.ZipFile(src, "w") as z:
                for name, data in with_body(head).items():
                    z.writestr(name, data)
            for body, loose, strict in cases:
                with self.subTest(body):
                    for name, data in with_body(body).items():
                        path = Path(tmp, "work", name)
                        path.parent.mkdir(parents=True, exist_ok=True)
                        path.write_bytes(data)
                    run = subprocess.run([sys.executable, script, tmp, "--da-chuan-dau-cau"],
                                         capture_output=True, text=True, env={**os.environ, "PATH": ""})
                    self.assertIn(f"(bỏ qua dấu câu): {loose}", run.stdout)
                    self.assertIn(exact + strict, run.stdout)

    def test_punctuation_script(self):
        spec = importlib.util.spec_from_file_location("dau_cau", SKILLS / "format-epub" / "dau_cau.py")
        tool = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(tool)
        cases = {
            '"Ừ ... đi , nhé." Rồi thôi.': "“Ừ… đi, nhé.” Rồi thôi.",
            'Anh nói:"Ừ."Rồi\xa0 thôi. ': "Anh nói: “Ừ.” Rồi thôi.",
            '"Đi đi. " cậu nói': "“Đi đi.” cậu nói",
            'cô viết.” Vì vậy, đi thôi.”': "cô viết. “Vì vậy, đi thôi.”",
            'cô nói ”Đi”, rồi về.': "cô nói “Đi”, rồi về.",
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
                soup = tool.BeautifulSoup(f"<p>{before}</p>", "html.parser")
                self.assertTrue(tool.fix_block(soup.p, collections.Counter()))
                self.assertEqual(soup.p.get_text(), after)
                counts = collections.Counter()
                tool.fix_block(soup.p, counts)
                self.assertEqual(counts, {})
        soup = tool.BeautifulSoup('<p><b>áo:</b>là "<i>áo</i> "</p>', "html.parser")
        tool.fix_block(soup.p, collections.Counter())
        self.assertEqual(str(soup.p), "<p><b>áo:</b> là “<i>áo</i>”</p>")
        # A quote mark the translator lost is reported, never invented.
        soup = tool.BeautifulSoup("<p>Đi thôi.”</p>", "html.parser")
        self.assertFalse(tool.fix_block(soup.p, collections.Counter()))
        self.assertEqual(soup.p.get_text(), "Đi thôi.”")
        # A narration glued to a closing mark reads as an opening one: ask, do not guess.
        soup = tool.BeautifulSoup('<p>"Lạnh lùng, "Cậu cười.</p>', "html.parser")
        self.assertFalse(tool.fix_block(soup.p, collections.Counter()))
        soup = tool.BeautifulSoup('<p>"Đi", cô nói. "Về đi</p>', "html.parser")
        self.assertFalse(tool.fix_block(soup.p, collections.Counter()))
        self.assertEqual(soup.p.get_text(), "“Đi”, cô nói. “Về đi")

    def run_script(self, name, *args):
        return subprocess.run([sys.executable, str(SKILLS / "translate-epub" / name), *map(str, args)],
                              capture_output=True, text=True)

    def test_address_fix_touches_only_pronouns_inside_quotes(self):
        page = ("<html><body><p>Tôi đáp, “Nhà tôi <i>xa</i> lắm.” Và giờ tôi lại thấy đói.</p>"
                "<p><i>Tôi mệt.</i></p></body></html>")
        cases = (
            ("“Nhà tôi", "“Nhà tao", 0, "Nhà tao <i>xa</i> lắm.” Và giờ tôi"),
            # The whole paragraph was replaced and the narration went with it.
            ("“Nhà tôi <i>xa</i> lắm.” Và giờ tôi", "“Nhà tao <i>xa</i> lắm.” Và giờ tao", 1, "ngoài ngoặc kép"),
            ("<i>Tôi mệt.", "<i>Tao mệt.", 1, "ngoài ngoặc kép"),
            ("Nhà tôi <i>xa</i>", "Căn nhà tao <i>xa</i>", 1, "không phải đại từ"),
            ("Nhà tôi <i>xa</i>", "Nhà tao xa", 1, "thẻ"),
            ("không có câu này", "x", 1, "không tìm thấy"),
        )
        with tempfile.TemporaryDirectory() as tmp:
            cache, fixes = Path(tmp, "c.html"), Path(tmp, "sua.tsv")
            for old, new, code, expected in cases:
                with self.subTest(new):
                    cache.write_text(page, encoding="utf-8")
                    fixes.write_text(f"{old}\t{new}\n", encoding="utf-8")
                    run = self.run_script("sua_xung_ho.py", cache, fixes)
                    self.assertEqual(run.returncode, code, run.stdout + run.stderr)
                    after = cache.read_text(encoding="utf-8")
                    if code:
                        self.assertEqual(after, page)
                        self.assertIn(expected, run.stdout + run.stderr)
                    else:
                        self.assertIn(expected, after)

    def test_repeated_terms_missing_from_the_glossary_are_listed(self):
        body = ("<p>Healing magic is rare. " + "She studied magic daily. " * 6 + "The Saintess smiled. " * 5
                + "He saw the Saintess again. " * 5 + "A mage waved.</p>")
        with tempfile.TemporaryDirectory() as tmp:
            make_sample(os.path.join(tmp, "goc.epub"), "en")
            with zipfile.ZipFile(os.path.join(tmp, "goc.epub")) as z:
                entries = {n: z.read(n) for n in z.namelist()}
            entries["OEBPS/chap1.xhtml"] = f"<html><body>{body}</body></html>".encode()
            with zipfile.ZipFile(os.path.join(tmp, "goc.epub"), "w") as z:
                for name, data in entries.items():
                    z.writestr(name, data)
            glossary = Path(tmp, "glossary.txt")
            glossary.write_text("healing magic\tma pháp trị liệu\n", encoding="utf-8")
            out = self.run_script("dem_thuat_ngu.py", tmp).stdout
            self.assertRegex(out, r"magic\s+6\b.*healing magic")
            self.assertRegex(out, r"Saintess\s+10\b")
            self.assertNotIn("mage", out)
            glossary.write_text("healing magic\ta\nmagic\tb\nSaintess\tc\n", encoding="utf-8")
            out = self.run_script("dem_thuat_ngu.py", tmp).stdout
            self.assertNotRegex(out, r"(?m)^\s*(magic|Saintess)\s")

    def test_unused_and_conflicting_glossary_lines_are_listed(self):
        script = str(SKILLS / "translate-epub" / "dem_thuat_ngu.py")
        with tempfile.TemporaryDirectory() as tmp:
            make_sample(os.path.join(tmp, "goc.epub"), "en")
            Path(tmp, "glossary.txt").write_text(
                "night\tđêm\nnight\tban đêm\nDragonn\tRồng\nwind\tgió|phong\tforbidden\n", encoding="utf-8")
            out = subprocess.run([sys.executable, script, tmp], capture_output=True, text=True, check=True).stdout
        self.assertIn("night: đêm / ban đêm", out)
        self.assertIn("Dragonn", out)
        self.assertNotIn("wind", out)


if __name__ == "__main__":
    unittest.main()
