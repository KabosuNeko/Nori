"""A fix of address changes pronouns inside quotes and nothing else."""

import tempfile
import unittest
from pathlib import Path

from helpers import run_nori


class TestPronouns(unittest.TestCase):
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
                    done = run_nori("pronouns", cache, fixes)
                    self.assertEqual(done.returncode, code, done.stdout + done.stderr)
                    after = cache.read_text(encoding="utf-8")
                    if code:
                        self.assertEqual(after, page)
                        self.assertIn(expected, done.stdout + done.stderr)
                    else:
                        self.assertIn(expected, after)


if __name__ == "__main__":
    unittest.main()
