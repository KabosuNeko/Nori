"""Liệt kê lời thoại có đại từ của chương đã dịch, cạnh câu gốc, để agent rà xưng hô.

Chỉ liệt kê: không đoán ai nói, không chấm đúng sai. Số trong [ ] là thứ tự khối trong chương.
Lời thoại viết bằng gạch đầu dòng hoặc ngoặc đơn ‘ ’ không được nhận ra.
"""
from __future__ import annotations

import argparse
import re
import unicodedata
from pathlib import Path

from nori.cache import read_chapter
from nori.markup import parse_page
from nori.pronouns import PRONOUNS, speech
from nori.workspace import open_folder, pick

NEAR = 8  # words of narration kept beside speech
# In narration "tôi" and "ta" are ordinary; these are what slips in from speech.
SLIPS = re.compile(r"\b(?:tao|mình|anh(?! (?:ta|ấy)\b))\b", re.IGNORECASE)


def texts(html: str) -> list:
    soup, blocks = parse_page(html)
    for tag in soup.find_all("br"):
        tag.replace_with(" ")
    return [unicodedata.normalize("NFC", " ".join(block.get_text().split())) for block in blocks]


def has_pronoun(text: str) -> bool:
    return any(word in PRONOUNS for word in re.findall(r"\w+", text.lower()))


def head(text: str, count: int = NEAR) -> str:
    words = text.split()
    return " ".join(words[:count]) + (" …" if len(words) > count else "")


def tail(text: str, count: int = NEAR) -> str:
    words = text.split()
    return ("… " if len(words) > count else "") + " ".join(words[-count:])


def shorten(text: str, spans: list) -> str:
    """All of the speech, and only the narration next to it."""
    if not spans:
        return text
    parts, position = [tail(text[:spans[0][0]])], spans[0][0]
    for start, end in spans:
        between = text[position:start]
        parts += [between if len(between.split()) <= 2 * NEAR else f"{head(between)} {tail(between)}", text[start:end]]
        position = end
    return " ".join(" ".join([*parts, head(text[position:])]).split())


def list_chapter(source: list, translation: list) -> tuple:
    """(lines to print, speech with a pronoun, all speech, narration to look at)."""
    paired = len(source) == len(translation)
    spans, source_spans = speech(translation), speech(source)
    listed = [i for i, text in enumerate(translation) if any(has_pronoun(text[a:b]) for a, b in spans[i])
              or paired and source_spans[i] and not spans[i] and has_pronoun(text)]
    lines = [] if paired else [f"KHÔNG GHÉP ĐƯỢC với bản gốc: {len(source)} khối gốc, {len(translation)} khối dịch. "
                               "Mở goc-txt/ để đối chiếu."]
    for i in listed:
        text = translation[i]
        lines += [f"[{i + 1}] " + (shorten(source[i], source_spans[i]) if paired else "(không ghép được câu gốc)"),
                  "    " + shorten(text, spans[i])]
        if not spans[i]:
            lines.append("    (bản dịch không có ngoặc kép)")
        elif not re.search(r"\w", "".join(text[b:c] for b, c in zip([0, *(b for _, b in spans[i])],
                                                                   [*(a for a, _ in spans[i]), len(text)]))):
            near = [tail(translation[i - 1])] if i and i - 1 not in listed else []
            near += [head(translation[i + 1])] if i + 1 < len(translation) and i + 1 not in listed else []
            if near:
                lines.append("    cạnh: " + " / ".join(near))
    slips = {}
    for i, text in enumerate(translation):
        inside = spans[i] or ([(0, len(text))] if i in listed else [])
        for word in SLIPS.finditer(text):
            if not any(start <= word.start() < end for start, end in inside):
                slips.setdefault(i, []).append(f"{tail(text[:word.start()], 4)} {head(text[word.start():], 4)}".strip())
    if slips:
        lines += ["Lời kể có tao, anh, mình:", *(f"[{i + 1}] " + " | ".join(found) for i, found in slips.items())]
    return lines, len(listed), sum(map(bool, spans)), sum(map(len, slips.values()))


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(prog="nori dialogue", description=__doc__)
    parser.add_argument("folder", type=Path, help="books/<tên>")
    parser.add_argument("chapters", nargs="*", metavar="chương", help="số thứ tự trong spine (5 hoặc 5-7); bỏ trống là cả cuốn")
    args = parser.parse_args(argv)
    try:
        job = open_folder(args.folder)
        docs = [doc for text in args.chapters for doc in pick(job.book["spine"], text)] or list(job.configs)
    except (OSError, ValueError) as e:
        parser.error(str(e))
    code = 0
    for doc in dict.fromkeys(docs):
        if doc not in job.configs:
            continue  # a picture page
        html = read_chapter(job.cache_dir, doc)
        if html is None:
            print(f"Chương {job.number(doc)}: chưa dịch")
            code = 1
            continue
        lines, listed, every, slips = list_chapter(texts(job.source(doc)), texts(html))
        print("\n".join([f"## Chương {job.number(doc)}", *lines,
                         f"Chương {job.number(doc)}: {listed} lời thoại có đại từ / {every} lời thoại, {slips} chỗ ở lời kể\n"]))
    return code
