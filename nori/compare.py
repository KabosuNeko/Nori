"""Compare the text, spacing and images of two EPUBs."""

from __future__ import annotations

import argparse
import bisect
import collections
import difflib
import hashlib
import itertools
import posixpath
import re
from html.parser import HTMLParser
from pathlib import Path

from bs4.dammit import UnicodeDammit

from nori.epub import read_epub, resolve_href
from nori.markup import INLINE_TAGS

IMAGE_ENDINGS = (".jpg", ".jpeg", ".png", ".gif", ".webp", ".svg", ".bmp", ".tif", ".tiff", ".avif")
MAX_DIFFERENCES = 200


class Outline(HTMLParser):
    """Text and tag sequence of a page, without head, script and style content."""

    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.text, self.tags = [], []
        self.length = 0
        self.skip = None

    def handle_starttag(self, tag, attrs):
        if tag == "body":
            self.skip = None  # an unclosed <head> must not swallow the page
        if self.skip:
            return
        self.tags.append((self.length, tag, tuple(a for a in attrs if a[0] != "style")))
        if tag in ("head", "script", "style"):
            self.skip = tag

    def handle_endtag(self, tag):
        if self.skip and tag != self.skip:
            return
        self.skip = None
        self.tags.append((self.length, "/" + tag, ()))

    def handle_data(self, data):
        if not self.skip:
            self.text.append(data)
            self.length += len(data)

    def unknown_decl(self, data):
        self.handle_data(data)


def decode_loosely(data: bytes) -> str:
    try:
        return data.decode("utf-8")
    except UnicodeDecodeError:
        return UnicodeDammit(data, is_html=True).unicode_markup or data.decode("latin-1")


def outline(data: bytes) -> tuple[str, list[tuple]]:
    parser = Outline()
    parser.feed(decode_loosely(data))
    parser.close()
    return "".join(parser.text), parser.tags


def image_hashes(entries: dict) -> dict[str, str]:
    return {n: hashlib.sha256(d).hexdigest() for n, d in entries.items() if n.lower().endswith(IMAGE_ENDINGS)}


# Tags that do not separate words; anything else counts as a break.
_INLINE = (*INLINE_TAGS, "img", "image", "svg", "wbr", "font")
BREAK = "\x1e"


class Flow(Outline):
    """Prose with block breaks marked, plus image sources; the <nav> list is not prose."""

    def __init__(self):
        super().__init__()
        self.images = []
        self.in_nav = False

    def handle_starttag(self, tag, attrs):
        super().handle_starttag(tag, attrs)
        attrs = dict(attrs)
        self.in_nav = self.in_nav or tag == "nav"
        self._break(tag)
        if tag in ("img", "image"):
            self.images.append(attrs.get("src") or attrs.get("xlink:href") or attrs.get("href") or "")

    def handle_endtag(self, tag):
        super().handle_endtag(tag)
        self.in_nav = self.in_nav and tag != "nav"
        self._break(tag)

    def _break(self, tag):
        if tag not in _INLINE:
            self.text.append(BREAK)

    def handle_data(self, data):
        if not self.in_nav:
            super().handle_data(data)


class Prose:
    """Whole-book prose without whitespace, with the gap before every character kept apart."""

    def __init__(self, path, ignore_punctuation=False):
        book = read_epub(path)
        missing = [n for n in book.spine if n not in book.entries]
        if missing:
            raise ValueError(f"{path}: spine thiếu file {', '.join(missing)}")
        self.hashes: dict[str, str] = {}
        for name, digest in image_hashes(book.entries).items():
            self.hashes.setdefault(digest, name)
        self.shown = set()
        chars, gaps, self.starts, self.names, length = [], [], [], book.spine, 0
        for name in book.spine:
            flow = Flow()
            flow.feed(decode_loosely(book.entries[name]))
            flow.close()
            self.starts.append(length)
            prose = "".join(flow.text)
            if ignore_punctuation:
                prose = re.sub(r"\.{2,}[.…]*|…[.…]*", "…", re.sub("[“”]", '"', re.sub("[‘’]", "'", prose)))
            for space, word in re.findall(r"(\s*)(\S+)", BREAK + prose):
                chars.append(word)
                gaps.append(
                    (BREAK if BREAK in space else "\xa0" if "\xa0" in space else " " if space else "-")
                    + "-" * (len(word) - 1)
                )
                length += len(word)
            for src in flow.images:
                target = resolve_href(posixpath.dirname(name), src)
                if target in book.entries:
                    self.shown.add(hashlib.sha256(book.entries[target]).hexdigest())
        self.chars, self.gaps = "".join(chars), "".join(gaps)
        if not self.chars:
            raise ValueError(f"{path}: không đọc được chữ nào")

    def page(self, pos: int) -> str:
        return self.names[bisect.bisect_right(self.starts, min(pos, len(self.chars) - 1)) - 1]

    def excerpt(self, start: int, end: int, limit: int = 160) -> str:
        start, end = max(0, start), min(end, len(self.chars))
        cut = min(end, start + limit)
        text = "".join(
            ("" if g == "-" else "[nbsp]" if g == "\xa0" else " ") + c
            for c, g in zip(self.chars[start:cut], self.gaps[start:cut], strict=True)
        ).strip()
        return text + ("..." if cut < end else "")


def _sentences(chars: str) -> tuple[list[str], list[int]]:
    """Split on closing punctuation only, so layout never moves a boundary."""
    parts = re.findall(r"[^.!?…]+[.!?…]*|[.!?…]+", chars)
    starts = [0]
    for part in parts:
        starts.append(starts[-1] + len(part))
    return parts, starts


def shared_start(*texts: str) -> int:
    """How many characters all of them begin with."""
    alike = itertools.takewhile(lambda same: len(set(same)) == 1, zip(*texts, strict=False))
    return sum(1 for _ in alike)


def compare_epubs(before: Path, after: Path, ignore_punctuation: bool = False) -> dict[str, list[str]]:
    """Differences in prose, word spacing and images; {} when the books match.

    Splitting or joining blocks and pages is layout and passes. Losing a gap
    between words, gaining one inside a block, or changing a visible no-break
    space is a text change. ignore_punctuation accepts other quote and ellipsis
    styles and any spacing that does not glue or split a word.
    """
    a, b = Prose(before, ignore_punctuation), Prose(after, ignore_punctuation)
    found = collections.defaultdict(list)
    (a_parts, a_starts), (b_parts, b_starts) = _sentences(a.chars), _sentences(b.chars)
    for op, i, i2, j, j2 in difflib.SequenceMatcher(None, a_parts, b_parts).get_opcodes():
        i, i2, j, j2 = a_starts[i], a_starts[i2], b_starts[j], b_starts[j2]
        if op != "equal":
            # Narrow to the characters that differ, then show some context.
            same = shared_start(a.chars[i:i2], b.chars[j:j2])
            i, j = i + same, j + same
            same = shared_start(a.chars[i:i2][::-1], b.chars[j:j2][::-1])
            i2, j2 = i2 - same, j2 - same
            label = "chữ thêm vào" if i == i2 else "chữ bị mất" if j == j2 else "chữ bị đổi"
            found[label].append(
                f"{a.page(i)} -> {b.page(j)}\n        trước: {a.excerpt(i - 20, i2 + 20)}"
                f"\n        sau:   {b.excerpt(j - 20, j2 + 20)}"
            )
            continue
        for k, (old, new) in enumerate(zip(a.gaps[i:i2], b.gaps[j:j2], strict=True)):
            if ignore_punctuation and not (
                (old == "-") != (new == "-") and k and b.chars[j + k].isalnum() and b.chars[j + k - 1].isalnum()
            ):
                continue
            if old != new and new != BREAK and (old != BREAK or new == "-"):
                found["khoảng trắng giữa chữ bị đổi"].append(
                    f"{a.page(i + k)} -> {b.page(j + k)}\n        trước: {a.excerpt(i + k - 20, i + k + 20)}"
                    f"\n        sau:   {b.excerpt(j + k - 20, j + k + 20)}"
                )
    for label, digests, names in (
        ("ảnh bị mất hoặc bị đổi", a.hashes.keys() - b.hashes.keys(), a.hashes),
        ("ảnh mới, không có trong bản trước", b.hashes.keys() - a.hashes.keys(), b.hashes),
        ("ảnh còn trong file nhưng không còn hiện trên trang", (a.shown - b.shown) & b.hashes.keys(), a.hashes),
    ):
        if digests:
            found[label] = sorted(names[d] for d in digests)
    return found


def print_comparison(found: dict) -> None:
    for label, places in found.items():
        print(f"\n{label}: {len(places)}")
        for place in places[:MAX_DIFFERENCES]:
            print(f"    - {place}")
        if len(places) > MAX_DIFFERENCES:
            print(f"    ... và {len(places) - MAX_DIFFERENCES} chỗ nữa")
    print("\nLỆCH" if found else "KHỚP: chữ và ảnh giống nhau.")


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(prog="nori compare", description="So chữ và ảnh của hai bản; mã lỗi 1 nếu lệch.")
    parser.add_argument("before", metavar="before.epub", type=Path)
    parser.add_argument("after", metavar="after.epub", type=Path)
    parser.add_argument(
        "--ignore-punctuation", action="store_true", help="bỏ qua kiểu ngoặc, dấu lửng và khoảng trắng quanh dấu câu"
    )
    args = parser.parse_args(argv)
    found = compare_epubs(args.before, args.after, args.ignore_punctuation)
    print_comparison(found)
    return 1 if found else 0
