"""What the glossary lacks, repeats or never uses."""

import tempfile
import unittest
import zipfile
from pathlib import Path

from helpers import run_nori
from sample import make_sample


class TestTerms(unittest.TestCase):
    def test_repeated_terms_missing_from_the_glossary_are_listed(self):
        body = (
            "<p>Healing magic is rare. "
            + "She studied magic daily. " * 6
            + "The Saintess smiled. " * 5
            + "He saw the Saintess again. " * 5
            + "A mage waved.</p>"
        )
        with tempfile.TemporaryDirectory() as tmp:
            make_sample(Path(tmp, "source.epub"), "en")
            with zipfile.ZipFile(Path(tmp, "source.epub")) as z:
                entries = {n: z.read(n) for n in z.namelist()}
            entries["OEBPS/chap1.xhtml"] = f"<html><body>{body}</body></html>".encode()
            with zipfile.ZipFile(Path(tmp, "source.epub"), "w") as z:
                for name, data in entries.items():
                    z.writestr(name, data)
            glossary = Path(tmp, "glossary.txt")
            glossary.write_text("healing magic\tma pháp trị liệu\n", encoding="utf-8")
            out = run_nori("terms", tmp).stdout
            self.assertRegex(out, r"magic\s+6\b.*healing magic")
            self.assertRegex(out, r"Saintess\s+10\b")
            self.assertNotIn("mage", out)
            glossary.write_text("healing magic\ta\nmagic\tb\nSaintess\tc\n", encoding="utf-8")
            out = run_nori("terms", tmp).stdout
            self.assertNotRegex(out, r"(?m)^\s*(magic|Saintess)\s")

    def test_unused_and_conflicting_glossary_lines_are_listed(self):
        with tempfile.TemporaryDirectory() as tmp:
            make_sample(Path(tmp, "source.epub"), "en")
            Path(tmp, "glossary.txt").write_text(
                "night\tđêm\nnight\tban đêm\nDragonn\tRồng\nwind\tgió|phong\tforbidden\n", encoding="utf-8"
            )
            out = run_nori("terms", tmp, check=True).stdout
        self.assertIn("night: đêm / ban đêm", out)
        self.assertIn("Dragonn", out)
        self.assertNotIn("wind", out)


if __name__ == "__main__":
    unittest.main()
