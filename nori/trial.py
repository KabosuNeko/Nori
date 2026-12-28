"""Cắt spine còn N mục đầu để dịch thử mà vẫn giữ đúng số thứ tự chương.

    python -m nori trial goc.epub N thu.epub
"""
import os
import re
import sys

from nori.epub import read_epub, write_epub


def main(argv=None) -> int:
    argv = sys.argv[1:] if argv is None else argv
    source, keep, out = argv[0], int(argv[1]), argv[2]
    if os.path.lexists(out):
        sys.exit(f"file đã tồn tại: {out}")
    book = read_epub(source)
    if not 1 <= keep <= len(book["spine"]):
        sys.exit(f"N phải từ 1 tới {len(book['spine'])}")
    opf = book["entries"][book["opf_name"]].decode("utf-8")
    refs = list(re.finditer(r"<(?:\w+:)?itemref\b[^>]*?(?:/>|>\s*</(?:\w+:)?itemref\s*>)", opf))
    if len(refs) != len(book["spine"]):
        sys.exit("không đọc được spine")
    for ref in reversed(refs[keep:]):
        opf = opf[:ref.start()] + opf[ref.end():]
    write_epub(book, out, {book["opf_name"]: opf.encode("utf-8")})
    print(f"{out}: giữ {keep}/{len(book['spine'])} mục, tới {book['spine'][keep - 1]}")
    return 0
