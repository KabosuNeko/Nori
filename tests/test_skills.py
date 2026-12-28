"""The skills stay loadable by both agents and their helper keeps cache names stable."""

import os
import re
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

from sample import make_sample

from nori import epub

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
            src, out = Path(tmp, "a.epub"), Path(tmp, "b.epub")
            make_sample(src, "en")
            cmd = [sys.executable, "-m", "nori", "trial", src, "1", out]
            subprocess.run(cmd, check=True, capture_output=True)
            self.assertEqual(epub.read_epub(out).spine, epub.read_epub(src).spine[:1])
            self.assertNotEqual(subprocess.run(cmd, capture_output=True).returncode, 0)


if __name__ == "__main__":
    unittest.main()
