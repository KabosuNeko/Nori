"""The skills stay loadable by both agents and their helper keeps cache names stable."""

import collections
import os
import re
import subprocess
import sys
import tempfile
import unittest
import zipfile
from pathlib import Path

from sample import make_sample

from nori import epub, punctuation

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

    def test_every_command_in_the_guides_exists(self):
        guides = [ROOT / "AGENTS.md", ROOT / "README.md", *ROOT.glob("docs/*.md"), *SKILLS.glob("*/*.md")]
        guides += [ROOT / "tests" / "eval_model.py", *ROOT.glob("nori/*.py")]  # they also tell the agent what to run
        used = {}
        for guide in guides:
            text = guide.read_text(encoding="utf-8")
            self.assertNotRegex(text, r"-m nori|\.venv/bin|pip install", guide)
            for name, rest in re.findall(r"(?:uv run nori|`nori) ([a-z]+)([^\n`]*)", text):
                used.setdefault(name, set()).update(re.findall(r"--[a-z-]+", rest))
        self.assertGreater(len(used), 8)
        for name, flags in used.items():
            done = subprocess.run(
                [sys.executable, "-m", "nori", name, "--help"],
                capture_output=True,
                text=True,
                env={**os.environ, "COLUMNS": "200"},
            )
            if name == "pdf" and "pymupdf" in done.stderr:
                continue  # its packages are optional
            self.assertEqual(done.returncode, 0, name)
            help_text = done.stdout
            for flag in flags:
                self.assertRegex(help_text, rf"{flag}\b", name)

    def test_trial_epub_keeps_the_first_chapters_and_their_names(self):
        with tempfile.TemporaryDirectory() as tmp:
            src, out = os.path.join(tmp, "a.epub"), os.path.join(tmp, "b.epub")
            make_sample(src, "en")
            cmd = [sys.executable, "-m", "nori", "trial", src, "1", out]
            subprocess.run(cmd, check=True, capture_output=True)
            self.assertEqual(epub.read_epub(out)["spine"], epub.read_epub(src)["spine"][:1])
            self.assertNotEqual(subprocess.run(cmd, capture_output=True).returncode, 0)

    def test_check_script_packs_and_fails_on_lost_text(self):
        with tempfile.TemporaryDirectory() as tmp:
            src = os.path.join(tmp, "source.epub")
            make_sample(src, "en")
            with zipfile.ZipFile(src) as z:
                z.extractall(os.path.join(tmp, "work"))
            os.mkdir(os.path.join(tmp, "screenshots"))
            old_shot = os.path.join(tmp, "screenshots", "01-cu.png")
            open(old_shot, "w").close()
            env = {**os.environ, "PATH": ""}  # no epubcheck: must not count as passed
            done = subprocess.run([sys.executable, "-m", "nori", "pack", tmp], capture_output=True, text=True, env=env)
            self.assertNotEqual(done.returncode, 0)
            self.assertIn("KHỚP", done.stdout)
            self.assertIn("EPUBCheck: CHƯA CHẠY", done.stdout)
            self.assertFalse(os.path.exists(old_shot))
            with zipfile.ZipFile(os.path.join(tmp, "formatted.epub")) as z:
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
            done = subprocess.run([sys.executable, "-m", "nori", "pack", tmp], capture_output=True, text=True, env=env)
            self.assertIn("LỆCH", done.stdout)
            self.assertIn("ngắt cảnh chưa có class br: 1", done.stdout)
            self.assertIn("đoạn trống: 1", done.stdout)
            self.assertIn("tiêu đề không có trong mục lục: Chapter One khác", done.stdout)
            self.assertNotEqual(before, Path(tmp, "formatted.epub").read_bytes())
            done = subprocess.run(
                [sys.executable, "-m", "nori", "pack", tmp, "--accept-layout", "OEBPS/a.xhtml"],
                capture_output=True,
                text=True,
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
            src = os.path.join(tmp, "source.epub")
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
                    done = subprocess.run(
                        [sys.executable, "-m", "nori", "pack", tmp, "--punctuation-fixed"],
                        capture_output=True,
                        text=True,
                        env={**os.environ, "PATH": ""},
                    )
                    self.assertIn(f"(bỏ qua dấu câu): {loose}", done.stdout)
                    self.assertIn(exact + strict, done.stdout)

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

    def run_script(self, name, *args):
        return subprocess.run([sys.executable, "-m", "nori", name, *map(str, args)], capture_output=True, text=True)

    def test_address_fix_touches_only_pronouns_inside_quotes(self):
        page = (
            "<html><body><p>Tôi đáp, “Nhà tôi <i>xa</i> lắm.” Và giờ tôi lại thấy đói.</p>"
            "<p><i>Tôi mệt.</i></p></body></html>"
        )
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
            cache, fixes = Path(tmp, "c.html"), Path(tmp, "fixes.tsv")
            for old, new, code, expected in cases:
                with self.subTest(new):
                    cache.write_text(page, encoding="utf-8")
                    fixes.write_text(f"{old}\t{new}\n", encoding="utf-8")
                    done = self.run_script("pronouns", cache, fixes)
                    self.assertEqual(done.returncode, code, done.stdout + done.stderr)
                    after = cache.read_text(encoding="utf-8")
                    if code:
                        self.assertEqual(after, page)
                        self.assertIn(expected, done.stdout + done.stderr)
                    else:
                        self.assertIn(expected, after)

    def test_repeated_terms_missing_from_the_glossary_are_listed(self):
        body = (
            "<p>Healing magic is rare. "
            + "She studied magic daily. " * 6
            + "The Saintess smiled. " * 5
            + "He saw the Saintess again. " * 5
            + "A mage waved.</p>"
        )
        with tempfile.TemporaryDirectory() as tmp:
            make_sample(os.path.join(tmp, "source.epub"), "en")
            with zipfile.ZipFile(os.path.join(tmp, "source.epub")) as z:
                entries = {n: z.read(n) for n in z.namelist()}
            entries["OEBPS/chap1.xhtml"] = f"<html><body>{body}</body></html>".encode()
            with zipfile.ZipFile(os.path.join(tmp, "source.epub"), "w") as z:
                for name, data in entries.items():
                    z.writestr(name, data)
            glossary = Path(tmp, "glossary.txt")
            glossary.write_text("healing magic\tma pháp trị liệu\n", encoding="utf-8")
            out = self.run_script("terms", tmp).stdout
            self.assertRegex(out, r"magic\s+6\b.*healing magic")
            self.assertRegex(out, r"Saintess\s+10\b")
            self.assertNotIn("mage", out)
            glossary.write_text("healing magic\ta\nmagic\tb\nSaintess\tc\n", encoding="utf-8")
            out = self.run_script("terms", tmp).stdout
            self.assertNotRegex(out, r"(?m)^\s*(magic|Saintess)\s")

    def test_unused_and_conflicting_glossary_lines_are_listed(self):
        with tempfile.TemporaryDirectory() as tmp:
            make_sample(os.path.join(tmp, "source.epub"), "en")
            Path(tmp, "glossary.txt").write_text(
                "night\tđêm\nnight\tban đêm\nDragonn\tRồng\nwind\tgió|phong\tforbidden\n", encoding="utf-8"
            )
            out = subprocess.run(
                [sys.executable, "-m", "nori", "terms", tmp], capture_output=True, text=True, check=True
            ).stdout
        self.assertIn("night: đêm / ban đêm", out)
        self.assertIn("Dragonn", out)
        self.assertNotIn("wind", out)


if __name__ == "__main__":
    unittest.main()
