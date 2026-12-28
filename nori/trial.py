"""Cắt spine còn N mục đầu để dịch thử mà vẫn giữ đúng số thứ tự chương."""

from __future__ import annotations

import argparse
import re
from pathlib import Path

from nori.epub import read_epub, write_epub

_ITEMREF_RE = re.compile(r"<(?:\w+:)?itemref\b[^>]*?(?:/>|>\s*</(?:\w+:)?itemref\s*>)")


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(prog="nori trial", description=__doc__)
    parser.add_argument("source", metavar="source.epub", type=Path)
    parser.add_argument("keep", metavar="N", type=int, help="số mục đầu của spine được giữ")
    parser.add_argument("out", metavar="trial.epub", type=Path, help="file mới")
    args = parser.parse_args(argv)
    if args.out.exists(follow_symlinks=False):
        parser.error(f"file đã tồn tại: {args.out}. Muốn thử lại thì dùng tên khác, ví dụ trial-2.epub")
    book = read_epub(args.source)
    if not 1 <= args.keep <= len(book["spine"]):
        parser.error(f"N phải từ 1 tới {len(book['spine'])}")
    opf = book["entries"][book["opf_name"]].decode("utf-8")
    refs = list(_ITEMREF_RE.finditer(opf))
    if len(refs) != len(book["spine"]):
        parser.error("không đọc được spine")
    for ref in reversed(refs[args.keep :]):
        opf = opf[: ref.start()] + opf[ref.end() :]
    write_epub(book, args.out, {book["opf_name"]: opf.encode("utf-8")})
    print(f"{args.out}: giữ {args.keep}/{len(book['spine'])} mục, tới {book['spine'][args.keep - 1]}")
    return 0
