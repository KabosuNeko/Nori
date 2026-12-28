"""Cắt spine còn N mục đầu để dịch thử mà vẫn giữ đúng số thứ tự chương.

    python trial_epub.py goc.epub N thu.epub
"""
import os
import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[3]))
import translate_epub as te  # noqa: E402

source, keep, out = sys.argv[1], int(sys.argv[2]), sys.argv[3]
if os.path.lexists(out):
    sys.exit(f"file đã tồn tại: {out}")
book = te.read_epub(source)
if not 1 <= keep <= len(book["spine"]):
    sys.exit(f"N phải từ 1 tới {len(book['spine'])}")
opf = book["entries"][book["opf_name"]].decode("utf-8")
refs = list(re.finditer(r"<(?:\w+:)?itemref\b[^>]*?(?:/>|>\s*</(?:\w+:)?itemref\s*>)", opf))
if len(refs) != len(book["spine"]):
    sys.exit("không đọc được spine")
for ref in reversed(refs[keep:]):
    opf = opf[:ref.start()] + opf[ref.end():]
te.write_epub(book, out, {book["opf_name"]: opf.encode("utf-8")})
print(f"{out}: giữ {keep}/{len(book['spine'])} mục, tới {book['spine'][keep - 1]}")
