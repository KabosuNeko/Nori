"""Chuẩn hóa dấu câu trong work/ của sách web hoặc fan dịch, in số chỗ từng loại.

    uv run nori punctuation books/<ten>/work

Chỉ đổi kiểu ngoặc kép, dấu lửng và khoảng trắng quanh dấu câu. Không thêm dấu ngoặc
bị thiếu: các đoạn đó được liệt kê để hỏi. Chạy lại không đổi gì thêm.
"""

import argparse
import collections
import re
from pathlib import Path

from bs4 import BeautifulSoup, NavigableString

from nori.epub import HTML_ENDINGS
from nori.markup import restore_svg_case

BLOCKS = ("p", "h1", "h2", "h3", "h4", "h5", "h6", "li", "td", "th", "dt", "dd", "blockquote", "figcaption", "div")
# Smileys and addresses keep their own spacing.
KEEP = re.compile(r"(?<!\w)[:=;][\]3vDPp()<>|]+|\S*(?:://|www\.|@)\S*")
RULES = (
    ("khoảng trắng cứng, khoảng trắng thừa", re.compile(r"[ \xa0\t\r\n]{2,}|[\xa0\t\r\n]"), " "),
    ("dấu lửng", re.compile(r"…?\.{2,}[.…]*|…[.…]+"), "…"),
    ("khoảng trắng trước dấu câu", re.compile(r"(?<=[\w”’)\]?!]) (?=[,.;:!?…])"), ""),
    ("thiếu khoảng trắng sau dấu câu", re.compile(r"(?<=[^\W\d_][,;:!?])(?=[^\W\d_])|(?<=[^\W\d_]…)(?=[^\W\d_])"), " "),
)
SENTENCE_GLUE = re.compile(r"(?<=[^\W\d_])\.(?=[^\W\d_])")


class Text:
    """Text of a block, edited as one string but written back to its own nodes."""

    def __init__(self, block):
        self.nodes = [n for n in block.find_all(string=True) if type(n) is NavigableString]
        self.chars = [(c, i) for i, n in enumerate(self.nodes) for c in n]

    def __str__(self):
        return "".join(c for c, _ in self.chars)

    def replace(self, start, end, new):
        owner = self.chars[start][1] if start < len(self.chars) else len(self.nodes) - 1
        self.chars[start:end] = [(c, owner) for c in new]

    def strip(self) -> int:
        """Drop the spaces at both ends; how many there were."""
        string = str(self)
        self.chars = self.chars[len(string) - len(string.lstrip(" ")) : len(string.rstrip(" "))]
        return len(string) - len(self.chars)

    def save(self):
        for i, node in enumerate(self.nodes):
            node.replace_with(NavigableString("".join(c for c, owner in self.chars if owner == i)))


def _sub(text, label, pattern, new, counts):
    kept = [m.span() for m in KEEP.finditer(str(text))]
    for m in reversed(list(pattern.finditer(str(text)))):
        # A space in front of a smiley touches its first character.
        if (
            any(a <= m.start() < b or a < m.end() < b or (m.end() == a and m.start() < a) for a, b in kept)
            and label != RULES[0][0]
        ):
            continue
        text.replace(m.start(), m.end(), new)
        counts[label] += 1


def _looks(string, i):
    """'open', 'close' or '' from the characters around a quote mark."""
    before, after = string[:i][-1:], string[i + 1 :][:1]
    opens = before in ("", " ", "(", "[", "“", '"') and after not in ("", " ") and after not in ",.;:!?)…”"
    closes = before not in ("", " ") and (after in ("", " ") or after in ",.;:!?)…”")
    return "" if opens == closes else "open" if opens else "close"


def _pair(string, trust_context):
    """[(position, is_open)] when the marks of a block pair up, else None."""
    marks = [i for i, c in enumerate(string) if c in '"“”']
    plan, depth = [], 0
    for n, i in enumerate(marks):
        c, look = string[i], _looks(string, i)
        if c == "“":
            is_open = True
        elif c == '"':
            is_open = look == "open" if trust_context and look else depth == 0
            if look and is_open != (look == "open"):
                return None
        elif depth > 0:
            is_open = False
        else:
            # A closing mark with nothing open: it opens when it looks so, or when
            # another closing mark still follows (viết.” Vì vậy ... thôi.”).
            is_open = look == "open" or (i > 0 and [string[j] for j in marks[n + 1 : n + 2]] == ["”"])
        depth += 1 if is_open else -1
        if depth < 0:
            return None
        plan.append((i, is_open))
    return None if depth else plan


def _curl_obvious(text, counts):
    """Style only, for a block whose quotes do not pair: curl when every one is clear."""
    string = str(text)
    looks = [(m.start(), _looks(string, m.start())) for m in re.finditer('"', string)]
    if any(not look for _, look in looks):
        return
    for i, look in looks:
        text.replace(i, i + 1, "“" if look == "open" else "”")
        counts["ngoặc kép"] += 1


def _quotes(text, counts):
    """Curl and space the double quotes; False when they do not pair up."""
    string = str(text)
    plan = _pair(string, True)
    if plan is None:
        plan = _pair(string, False)
    if plan is None:
        return False
    closing = {i for i, is_open in plan if not is_open}
    for i, is_open in reversed(plan):
        new = "“" if is_open else "”"
        if string[i] != new:
            text.replace(i, i + 1, new)
            counts["ngoặc kép"] += 1
        now = str(text)
        before, after = now[i - 1 : i], now[i + 1 : i + 2]
        if is_open:
            if after == " ":
                text.replace(i + 1, i + 2, "")
                counts["khoảng trắng quanh ngoặc kép"] += 1
            if before and (before.isalnum() or before in ".,;:!?…" or i - 1 in closing):
                text.replace(i, i, " ")
                counts["khoảng trắng quanh ngoặc kép"] += 1
        else:
            if after.isalnum():
                text.replace(i + 1, i + 1, " ")
                counts["khoảng trắng quanh ngoặc kép"] += 1
            if before == " ":
                text.replace(i - 1, i, "")
                counts["khoảng trắng quanh ngoặc kép"] += 1
    return True


def fix_block(block, counts) -> bool:
    text = Text(block)
    if not str(text):
        return True
    for label, pattern, new in RULES:
        _sub(text, label, pattern, new, counts)
    kept = [m.span() for m in KEEP.finditer(str(text))]
    for m in reversed(list(SENTENCE_GLUE.finditer(str(text)))):
        around = str(text)
        if (
            around[m.start() - 1].islower()
            and around[m.end()].isupper()
            and not any(a <= m.start() < b for a, b in kept)
        ):
            text.replace(m.end(), m.end(), " ")
            counts["thiếu khoảng trắng sau dấu câu"] += 1
    for m in re.finditer(r"(?<=\w)'(?=\w)", str(text)):
        text.replace(m.start(), m.end(), "’")
        counts["dấu nháy đơn"] += 1
    paired = _quotes(text, counts)
    if not paired:
        _curl_obvious(text, counts)
    if cut := text.strip():
        counts["khoảng trắng đầu, cuối đoạn"] += cut
    text.save()
    return paired


def fix_page(markup: str) -> tuple[str, collections.Counter[str], list[str]]:
    """(new markup, counts, blocks whose quotes do not pair)."""
    counts, unpaired = collections.Counter(), []
    soup = BeautifulSoup(markup, "html.parser")
    before = str(soup)
    for block in soup.find_all(BLOCKS):
        if not block.find(BLOCKS) and not fix_block(block, counts):
            unpaired.append(block.get_text())
    return (restore_svg_case(str(soup), markup) if str(soup) != before else markup), counts, unpaired


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(prog="nori punctuation", description=__doc__.splitlines()[0])
    parser.add_argument("work", type=Path, help="thư mục work/ của sách")
    work = parser.parse_args(argv).work
    if not work.is_dir():
        parser.error(f"không có thư mục {work}")
    counts, unpaired = collections.Counter(), []
    for path in sorted(p for p in work.rglob("*") if p.name.lower().endswith(HTML_ENDINGS)):
        old = path.read_text(encoding="utf-8")
        new, page_counts, page_unpaired = fix_page(old)
        counts += page_counts
        unpaired += [f"{path.name}: {text}" for text in page_unpaired]
        if new != old:
            path.write_text(new, encoding="utf-8")
    for label, count in counts.most_common():
        print(f"{label}: {count}")
    print(f"\nNGOẶC KÉP KHÔNG KHỚP CẶP, giữ nguyên, cần hỏi: {len(unpaired)}")
    for line in unpaired:
        print(f"  - {line}")
    return 0
