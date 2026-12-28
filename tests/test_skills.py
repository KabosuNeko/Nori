"""The skills stay loadable by both agents and their helper keeps cache names stable."""
import os
import re
import subprocess
import sys
import tempfile
import unittest
import zipfile
from pathlib import Path

import translate_epub as te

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
            te.make_sample(src, "en")
            cmd = [sys.executable, str(SKILLS / "translate-epub" / "trial_epub.py"), src, "1", out]
            subprocess.run(cmd, check=True, capture_output=True)
            self.assertEqual(te.read_epub(out)["spine"], te.read_epub(src)["spine"][:1])
            self.assertNotEqual(subprocess.run(cmd, capture_output=True).returncode, 0)

    def test_check_script_packs_and_fails_on_lost_text(self):
        script = str(SKILLS / "format-epub" / "kiem_tra.py")
        with tempfile.TemporaryDirectory() as tmp:
            src = os.path.join(tmp, "goc.epub")
            te.make_sample(src, "en")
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


if __name__ == "__main__":
    unittest.main()
