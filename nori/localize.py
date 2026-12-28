"""Everything of the finished book outside the story: language, titles, table of contents, page direction."""

from __future__ import annotations

import posixpath
import re
import sys
import xml.etree.ElementTree as ET

from bs4 import BeautifulSoup

from nori.epub import Book

NCX = "{http://www.daisy.org/z3986/2005/ncx/}"
DC = "{http://purl.org/dc/elements/1.1/}"
# A Japanese book is set in vertical columns and turns pages from the right. !important, because
# the publisher puts the rule on a class, which beats a plain element selector.
VERTICAL_CSS_MARKER = "/* ---- vertical -> horizontal (vi output) ---- */"
VERTICAL_CSS = (
    VERTICAL_CSS_MARKER
    + """
html, body, body * {
  writing-mode: horizontal-tb !important;
  -epub-writing-mode: horizontal-tb !important;
  -webkit-writing-mode: horizontal-tb !important;
  text-combine-upright: none !important;
  -webkit-text-combine: none !important;
}
"""
)
_VERTICAL_RE = re.compile(rb"writing-mode\s*:\s*(?:vertical|tb-rl)")

# Book furniture only, never words of one series.
LABELS = {
    "Cover": "Bìa",
    "Title": "Bìa",
    "Table of Contents": "Mục lục",
    "Contents": "Mục lục",
    "Prologue": "Mở đầu",
    "Epilogue": "Lời kết",
    "Afterword": "Lời bạt",
    "Author's Afterword": "Lời bạt của tác giả",
    "Illustrations": "Minh hoạ",
    "Color Illustration(s)": "Minh hoạ màu",
    "Map": "Bản đồ",
    "Copyright": "Bản quyền",
    "Sign-Up": "Trang đăng ký",
    "Sign-up": "Trang đăng ký",
    "Sign up": "Trang đăng ký",
    "封面": "Bìa",
    "目录": "Mục lục",
    "目錄": "Mục lục",
    "序章": "Mở đầu",
    "尾声": "Lời kết",
    "尾聲": "Lời kết",
    "后记": "Lời bạt",
    "後記": "Lời bạt",
    "插图": "Minh hoạ",
    "插圖": "Minh hoạ",
    "彩插": "Minh hoạ màu",
    "版权": "Bản quyền",
    "版權": "Bản quyền",
}
_DIGITS = {"零": 0, "一": 1, "二": 2, "两": 2, "三": 3, "四": 4, "五": 5, "六": 6, "七": 7, "八": 8, "九": 9}
_UNITS = {"十": 10, "百": 100, "千": 1000}
_CHAPTER_RE = re.compile(
    r"^(?:(?:Chapter|Chương)\s+(\d+(?:[.-]\d+)?)|第\s*(\d+|[零一二三四五六七八九十百千两]+)\s*章)[\s:：.、\-–—]*",
    re.IGNORECASE,
)


def localize_book(book: Book, translated: dict) -> None:
    """Edit the package in memory. `translated` holds the finished spine pages as {name: html}."""
    labels = _toc_labels(book, translated)
    package = ET.fromstring(book.entries[book.opf_name])
    for element in package.iter(DC + "language"):
        element.text = "vi"
    for element in package.iter(DC + "title"):
        element.text = localize_title(element.text or "")
    from_right = False
    for spine in package.iterfind("{*}spine"):
        if (spine.get("page-progression-direction") or "").lower() == "rtl":
            spine.set("page-progression-direction", "ltr")
            from_right = True
    book.entries[book.opf_name] = _xml(package)
    if from_right or any(
        _VERTICAL_RE.search(data)
        for name, data in book.entries.items()
        if name.lower().endswith((".css", ".xhtml", ".html", ".htm"))
    ):
        _make_horizontal(book)

    for name, data in book.entries.items():
        lower = name.lower()
        if lower.endswith(".ncx"):
            book.entries[name] = _localize_ncx(name, data, labels)
        # A contents page in the spine was translated with the story.
        elif lower.endswith((".xhtml", ".html", ".htm")) and name not in translated:
            book.entries[name] = _localize_nav(data, labels)


def _xml(root) -> bytes:
    return ET.tostring(root, encoding="utf-8", xml_declaration=True)


def _make_horizontal(book: Book) -> None:
    """shortcut: a vertical book without any stylesheet keeps its inline styles; add a <style> to each page
    if one turns up."""
    for name, data in book.entries.items():
        if name.lower().endswith(".css") and VERTICAL_CSS_MARKER.encode() not in data:
            book.entries[name] = data.rstrip() + b"\n" + VERTICAL_CSS.encode()


def localize_title(title: str) -> str:
    """Only the volume number; a series name is never rewritten by rule."""
    title = re.sub(r"\b(?:Volume|Vol\.?)\s+(\d+)\b", r"Tập \1", title, flags=re.IGNORECASE)
    return re.sub(r"第\s*(\d+)\s*[巻卷]", r"Tập \1", title)


def _arabic(number: str) -> str:
    """'二十一' -> '21'; other numbers unchanged."""
    if number[0] not in _DIGITS and number[0] not in _UNITS:
        return number
    total = digit = 0
    for char in number:
        if char in _DIGITS:
            digit = _DIGITS[char]
        else:
            total += (digit or 1) * _UNITS[char]
            digit = 0
    return str(total + digit)


def _chapter_number(label: str) -> str | None:
    m = _CHAPTER_RE.match(label)
    return _arabic(m[1] or m[2]) if m else None


def localize_label(label: str, labels: dict) -> str:
    """The wording of the translated contents page, by exact text then by chapter number; otherwise
    'Chương N: <untranslated title>', a known label, or the label as it is."""
    if label in labels:
        return labels[label]
    number = _chapter_number(label)
    if number is None:
        return LABELS.get(label, label)
    for original, translated in labels.items():
        if _chapter_number(original) == number:
            return translated
    title = _CHAPTER_RE.sub("", label)
    return f"Chương {number}" + (f": {title}" if title else "")


def _toc_labels(book: Book, translated: dict) -> dict[str, str]:
    """{original: translation} from a contents page in the spine; its lists line up by position."""
    for name in book.spine:
        if "toc" in posixpath.basename(name).lower() and name in translated:
            before, after = (
                [li.get_text(" ", strip=True) for li in BeautifulSoup(page, "html.parser").find_all("li")]
                for page in (book.entries[name], translated[name])
            )
            if before and len(before) == len(after):
                return dict(zip(before, after, strict=True))
    return {}


def _localize_ncx(name: str, data: bytes, labels: dict) -> bytes:
    try:
        root = ET.fromstring(data)
    except ET.ParseError as e:
        print(f"  [cảnh báo] giữ nguyên mục lục {name}: {e}", file=sys.stderr)
        return data
    for element in root.iterfind(f".//{NCX}navLabel/{NCX}text"):
        if element.text:
            element.text = localize_label(element.text, labels)
    for element in root.iterfind(f"{NCX}docTitle/{NCX}text"):
        element.text = localize_title(element.text or "")
    return _xml(root)


def _localize_nav(data: bytes, labels: dict) -> bytes:
    """Labels of an EPUB 3 contents page; links stay."""
    if not re.search(rb"""epub:type\s*=\s*["']toc["']""", data):
        return data
    soup = BeautifulSoup(data, "html.parser")
    nav = soup.find("nav", attrs={"epub:type": "toc"})
    if nav is None:
        return data
    for link in nav.select("li > a"):
        if link.get_text(strip=True):
            link.string = localize_label(link.get_text(" ", strip=True), labels)
    return str(soup).encode("utf-8")
