"""The skills stay loadable by both agents and their helper keeps cache names stable."""
import os
import re
import subprocess
import sys
import tempfile
import unittest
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


if __name__ == "__main__":
    unittest.main()
