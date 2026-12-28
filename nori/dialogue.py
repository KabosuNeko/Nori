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
from nori.pronouns import CLOSING, PRONOUNS, Spans, speech
from nori.workspace import open_folder, pick

NEAR = 8  # words of narration kept beside speech
PART = 12_000  # characters an agent can read in one call without its tool cutting them
# What slips into narration from speech. "mày" is also an eyebrow, and part of "mày mò".
SLIPS = re.compile(
    r"\btao\b|(?<!lông )(?<!chân )(?<!đôi )(?<!hàng )(?<!cặp )(?<!cau )(?<!chau )(?<!nhíu )(?<!nhướn )(?<!nhướng )"
    r"\bmày\b(?! (?:mò|mặt|râu|cau|chau|nhíu)\b)",
    re.IGNORECASE,
)
# Nearly always right in narration, so shown only when asked for.
COMMON = re.compile(r"\b(?:mình|anh(?! (?:ta|ấy)\b))\b", re.IGNORECASE)


def texts(html: str) -> list[str]:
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
    parts, position = [tail(text[: spans[0][0]])], spans[0][0]
    for start, end in spans:
        between = text[position:start]
        parts += [between if len(between.split()) <= 2 * NEAR else f"{head(between)} {tail(between)}", text[start:end]]
        position = end
    return " ".join(" ".join([*parts, head(text[position:])]).split())


def list_chapter(
    source: list, translation: list, narration: bool = False
) -> tuple[dict[int, str], dict[int, str], list[Spans]]:
    """({block: lines about it}, {block: narration to look at}, blocks holding all speech)."""
    paired = len(source) == len(translation)
    spans, source_spans = speech(translation), speech(source)
    listed = [
        i
        for i, text in enumerate(translation)
        if any(has_pronoun(text[a:b]) for a, b in spans[i])
        or (paired and source_spans[i] and not spans[i] and has_pronoun(text))
    ]
    items, slips = {}, {}
    for i in listed:
        text = translation[i]
        lines = [
            f"[{i + 1}] " + (shorten(source[i], source_spans[i]) if paired else "(không ghép được câu gốc)"),
            "    " + shorten(text, spans[i]),
        ]
        if not spans[i]:
            lines.append("    (bản dịch không có ngoặc kép)")
        elif not re.search(r"\w", outside(text, spans[i])):
            near = [tail(translation[i - 1])] if i and i - 1 not in listed else []
            near += [head(translation[i + 1])] if i + 1 < len(translation) and i + 1 not in listed else []
            if near:
                lines.append("    cạnh: " + " / ".join(near))
        items[i] = "\n".join(lines)
    for i, text in enumerate(translation):
        inside = spans[i] or ([(0, len(text))] if i in items else [])
        found = [
            word.start() for pattern in ((SLIPS, COMMON) if narration else (SLIPS,)) for word in pattern.finditer(text)
        ]
        found = [at for at in sorted(found) if not any(start <= at < end for start, end in inside)]
        if found:
            slips[i] = f"[{i + 1}] " + " | ".join(f"{tail(text[:at], 4)} {head(text[at:], 4)}".strip() for at in found)
    return items, slips, spans


def split(translation: list, spans: list, *shown: dict) -> list[tuple[int, int]]:
    """Block ranges (first, after last) that print at most PART characters, never cutting one speech."""
    ranges, first, size = [], 0, 0
    start = 0  # of the speech, or the single block, being measured
    for i, text in enumerate(translation):
        if (
            i + 1 < len(translation)
            and spans[i]
            and spans[i][-1][1] == len(text)
            and text[-1] not in "".join(CLOSING.values())
            and spans[i + 1]
            and spans[i + 1][0][0] == 0
        ):
            continue  # the speech goes on in the next block
        length = sum(len(lines.get(n, "")) for lines in shown for n in range(start, i + 1))
        if size and size + length > PART:
            ranges.append((first, start))
            first, size = start, 0
        size += length
        start = i + 1
    return [*ranges, (first, len(translation))]


def outside(text: str, spans: list) -> str:
    """The text without what is inside quotes."""
    starts, ends = [0, *(end for _, end in spans)], [*(start for start, _ in spans), len(text)]
    return "".join(text[start:end] for start, end in zip(starts, ends, strict=True))


def show_chapter(number: int, source: list, translation: list, narration: bool) -> list[str]:
    """The parts to print."""
    items, slips, spans = list_chapter(source, translation, narration)
    ranges = split(translation, spans, items, slips)
    parts = []
    for n, (first, last) in enumerate(ranges, 1):
        lines = [f"## Chương {number}, phần {n}/{len(ranges)}, khối {first + 1}-{last}"]
        if len(source) != len(translation):
            lines.append(
                f"KHÔNG GHÉP ĐƯỢC với bản gốc: {len(source)} khối gốc, {len(translation)} khối dịch. "
                "Mở source-txt/ để đối chiếu."
            )
        lines += [items[i] for i in range(first, last) if i in items]
        if any(first <= i < last for i in slips):
            lines += ["Lời kể cần xem:", *(slips[i] for i in range(first, last) if i in slips)]
        parts.append("\n".join(lines))
    parts[-1] += (
        f"\nHết chương {number}: {len(items)} lời thoại có đại từ / {sum(map(bool, spans))} lời thoại, "
        f"{len(slips)} khối lời kể cần xem"
    )
    return parts


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(prog="nori dialogue", description=__doc__)
    parser.add_argument("folder", type=Path, help="books/<tên>")
    parser.add_argument(
        "chapters", nargs="*", metavar="chương", help="số thứ tự trong spine (5 hoặc 5-7); bỏ trống là cả cuốn"
    )
    parser.add_argument("--part", type=int, default=1, metavar="N", help="bắt đầu từ phần N của chương đầu tiên")
    parser.add_argument(
        "--narration", action="store_true", help='lời kể: in cả "mình" và "anh", không chỉ "tao" và "mày"'
    )
    args = parser.parse_args(argv)
    job = open_folder(args.folder)
    try:
        docs = [doc for text in args.chapters for doc in pick(job.book.spine, text)] or list(job.configs)
    except ValueError as e:
        parser.error(str(e))
    numbers = [job.number(doc) for doc in dict.fromkeys(docs) if doc in job.configs]  # the rest are picture pages
    code = printed = 0
    for at, number in enumerate(numbers):
        doc = job.book.spine[number - 1]
        html = read_chapter(job.cache_dir, doc)
        parts = (
            [f"Chương {number}: chưa dịch"]
            if html is None
            else show_chapter(number, texts(job.source(doc)), texts(html), args.narration)
        )
        first = args.part if at == 0 else 1
        if not 1 <= first <= len(parts):
            parser.error(f"chương {number} chỉ có {len(parts)} phần")
        for n in range(first, len(parts) + 1):
            if printed and printed + len(parts[n - 1]) > PART:
                print(
                    f"CÒN NỮA. Phần kế: uv run nori dialogue {args.folder} {name(numbers[at:], job)}"
                    + (f" --part {n}" if n > 1 else "")
                    + (" --narration" if args.narration else "")
                )
                return code
            print(parts[n - 1] + "\n")
            printed += len(parts[n - 1])
        code = 1 if html is None else code
    return code


def name(numbers: list, job) -> str:
    """Short way to ask for these chapters: 5-60 when none with text is left out."""
    between = [n for n in map(job.number, job.configs) if numbers[0] <= n <= numbers[-1]]
    return f"{numbers[0]}-{numbers[-1]}" if len(numbers) > 1 and between == numbers else " ".join(map(str, numbers))
