"""Kiểm tra EPUB, sửa phần đóng gói, so hai bản. Không đụng tới chữ và ảnh.

    python repair.py sach.epub                          # chỉ báo cáo
    python repair.py sach.epub --apply --out moi.epub   # làm phần sửa được
    python repair.py --compare truoc.epub sau.epub      # so chữ và ảnh, lệch thì mã lỗi 1
"""
import argparse
import bisect
import collections
import difflib
import hashlib
import html
import os
import posixpath
import re
import struct
import sys
import tempfile
import xml.etree.ElementTree as ET
import zipfile
from html.parser import HTMLParser

from bs4 import BeautifulSoup
from bs4.dammit import UnicodeDammit

import translate_epub as te

HTML_EXT = (".html", ".htm", ".xhtml")
IMAGE_EXT = (".jpg", ".jpeg", ".png", ".gif", ".webp", ".svg", ".bmp", ".tif", ".tiff", ".avif")
HEADINGS = ("h1", "h2", "h3", "h4", "h5", "h6")
MIN_IMAGE_SIDE = 1072
SHOWN = 5
MAX_DIFFERENCES = 200

Result = collections.namedtuple("Result", "source book renames fixes notes blockers")

_ADDRESS_RE = re.compile(r"\S*(?:@|://|www\.|\.com\b)\S*")
# Heuristics for a person to review; none of them is ever applied.
PROSE_CHECKS = (
    ("khoảng trắng trước dấu câu", re.compile(r"\w[ \u00a0]+[,.;:!?](?![.\w])")),
    ("thiếu khoảng trắng sau dấu câu",
     re.compile(r"[^\W\d_][,;!?][^\W\d_]|[^\W\d_]{2}\.[^\W\d_]{2}")),
    ("nhiều khoảng trắng liền nhau", re.compile(r"\S[ \u00a0]{2,}\S")),
    ("dấu ngoặc thẳng", re.compile(r"\"|(?<!\w)'|'(?!\w)")),
    ("dấu lửng gõ bằng dấu chấm", re.compile(r"\.{2,}")),
    ("từ lặp liền nhau (có thể là từ láy)", re.compile(r"\b([^\W\d_]{2,}) \1\b", re.IGNORECASE)),
)


class _Outline(HTMLParser):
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


def _markup(data: bytes) -> str:
    try:
        return data.decode("utf-8")
    except UnicodeDecodeError:
        return UnicodeDammit(data, is_html=True).unicode_markup or data.decode("latin-1")


def _editable(data: bytes) -> str | None:
    """Decoded text, or None when writing UTF-8 back would corrupt the page."""
    declared = re.search(rb"<\?xml[^>]*encoding\s*=\s*[\"']([^\"']+)|<meta[^>]*charset\s*=\s*[\"']?([\w-]+)",
                         data[:1024], re.IGNORECASE)
    if declared and (declared[1] or declared[2]).lower() not in (b"utf-8", b"utf8"):
        return None
    try:
        return data.decode("utf-8")
    except UnicodeDecodeError:
        return None


def outline(data: bytes) -> tuple:
    parser = _Outline()
    parser.feed(_markup(data))
    parser.close()
    return "".join(parser.text), parser.tags


def spine_text(book: dict) -> list:
    return [outline(book["entries"].get(name, b""))[0] for name in book["spine"]]


def _pages(book: dict) -> list:
    """Spine pages in reading order, then the other HTML files (nav, notes)."""
    names = [n for n in dict.fromkeys(book["spine"]) if n in book["entries"]]
    return names + [n for n in book["entries"] if n.lower().endswith(HTML_EXT) and n not in names]


def _images(entries: dict) -> dict:
    return {n: hashlib.sha256(d).hexdigest() for n, d in entries.items() if n.lower().endswith(IMAGE_EXT)}


def verify(before: dict, after: dict, renames: dict) -> None:
    """Raise ValueError unless text, structure and images survived unchanged."""
    old = {**before, "entries": {renames.get(n, n): d for n, d in before["entries"].items()}}
    if old["spine"] != after["spine"]:
        raise ValueError("thứ tự spine bị đổi")
    if not "".join(spine_text(old)).strip():
        raise ValueError("không đọc được chữ nào trong spine")
    pages = _pages(old)
    if pages != _pages(after):
        raise ValueError("danh sách trang bị đổi")
    for name in pages:
        (old_text, old_tags), (new_text, new_tags) = outline(old["entries"][name]), outline(after["entries"][name])
        if old_text != new_text:
            raise ValueError(f"chữ bị đổi: {name}")
        if old_tags != new_tags:
            raise ValueError(f"cấu trúc bị đổi: {name}")
    if _images(old["entries"]) != _images(after["entries"]):
        raise ValueError("ảnh bị đổi")


def image_size(data: bytes) -> tuple | None:
    """(width, height) of a PNG, GIF or JPEG; None when it cannot be read."""
    try:
        if data[:8] == b"\x89PNG\r\n\x1a\n":
            return struct.unpack(">II", data[16:24])
        if data[:6] in (b"GIF87a", b"GIF89a"):
            return struct.unpack("<HH", data[6:10])
        if data[:2] != b"\xff\xd8":
            return None
        pos = 2
        while data[pos] == 0xFF:
            marker = data[pos + 1]
            if marker == 0xFF:
                pos += 1
                continue
            if 0xC0 <= marker <= 0xCF and marker not in (0xC4, 0xC8, 0xCC):
                height, width = struct.unpack(">HH", data[pos + 5:pos + 9])
                return width, height
            pos += 2 + struct.unpack(">H", data[pos + 2:pos + 4])[0]
    except (struct.error, IndexError):
        pass
    return None


def _fix_paths(path: str, entries: dict, fixes, blockers: list) -> tuple:
    """Fix mimetype and '..' names; every other structure problem blocks --apply."""
    renames = {}
    for problem in te.epub_structure_problems(path):
        if "mimetype" in problem:
            fixes["mimetype đứng đầu, không nén, đúng nội dung"].append(problem)
            continue
        name = problem.removeprefix("unsafe zip path: ")
        target = posixpath.normpath(name)
        if name == problem or not te._safe_zip_name(target):
            blockers.append(problem)
        elif entries.get(target, entries[name]) != entries[name] or target in renames.values():
            blockers.append(f"{problem} (trùng tên với {target} nhưng khác nội dung)")
        else:
            renames[name] = target
            merged = " (có hai bản giống hệt, giữ một)" if target in entries else ""
            fixes["chuẩn hóa đường dẫn có '..'"].append(f"{name} -> {target}{merged}")
    with zipfile.ZipFile(path) as z:
        first = z.infolist()[0]
    if first.filename == "mimetype" and (first.extra or entries["mimetype"] != b"application/epub+zip"):
        fixes["mimetype đứng đầu, không nén, đúng nội dung"].append("thừa dữ liệu trong mục mimetype")
    fixed = {"mimetype": b"application/epub+zip"}
    fixed.update((renames.get(n, n), d) for n, d in entries.items() if n != "mimetype")
    return fixed, renames


def _fix_opf(text: str, name: str, fixes) -> str:
    text, count = re.subn(r"\s*<((?:\w+:)?guide)\b[^>]*(?:/>|>\s*</\1\s*>)", "", text)
    if count:
        fixes["bỏ <guide> rỗng"].append(name)
    text, count = re.subn(r"(<(?:\w+:)?spine\b[^>]*?)\s+page-map\s*=\s*(?:\"[^\"]*\"|'[^']*')", r"\1", text)
    if count:
        fixes["bỏ thuộc tính page-map"].append(name)
    return text


def _fix_ncx(text: str, name: str, fixes, notes) -> str:
    attr = re.compile(r"(<[^<>]*\s)playorder(\s*=\s*[\"']([^\"']*)[\"'])")
    values = [m[3] for m in attr.finditer(text)]
    if not values:
        return text
    if len(values) != len(set(values)) or "playOrder" in text:
        notes["playorder sai chữ hoa nhưng số bị trùng"].append(name)
        return text
    fixes["đổi playorder thành playOrder"].append(f"{name}: {len(values)} chỗ")
    return attr.sub(r"\1playOrder\2", text)


def _fix_page(text: str, name: str, epub3: bool, book_title: str, fixes, notes) -> str:
    body = re.search(r"<body\b", text, re.IGNORECASE)
    head, rest = (text[:body.start()], text[body.start():]) if body else (text, "")
    empty = re.search(r"<title\b[^>]*(?:/>|>\s*</title\s*>)", head, re.IGNORECASE)
    if empty:
        headings = (" ".join(h.get_text().split()) for h in BeautifulSoup(rest, "html.parser").find_all(HEADINGS))
        title = next(filter(None, headings), book_title)
        if title:
            head = f"{head[:empty.start()]}<title>{html.escape(title, quote=False)}</title>{head[empty.end():]}"
            fixes["điền <title> trống trong <head>"].append(f"{name}: {title}")
        else:
            notes["<title> trống, không có gì để điền"].append(name)
    doctype = re.search(r"<!DOCTYPE\b[^>\[]*(\[)?[^>]*>", head, re.IGNORECASE)
    if epub3 and doctype and "PUBLIC" in doctype[0].upper():
        if doctype[1] or re.search(r"&(?!(?:amp|lt|gt|quot|apos);)[A-Za-z]\w*;", text):
            notes["DOCTYPE cũ, giữ lại vì trang dùng ký hiệu cần DTD"].append(name)
        else:
            head = head.replace(doctype[0], "<!DOCTYPE html>", 1)
            fixes["đổi DOCTYPE cũ thành <!DOCTYPE html>"].append(name)
    return head + rest


def _note_metadata(opf, notes) -> None:
    meta = {(m.get("name") or m.get("property") or ""): (m.get("content") or m.text or "")
            for m in opf.findall(".//{*}metadata//{*}meta")}
    cover = "cover" in meta or any("cover-image" in (i.get("properties") or "").split()
                                   for i in opf.findall(".//{*}manifest/{*}item"))
    missing = [label for label, found in (
        ("tên sách", (opf.findtext(".//{*}metadata//{*}title") or "").strip()),
        ("tác giả", (opf.findtext(".//{*}metadata//{*}creator") or "").strip()),
        ("bìa", cover),
        ("tên bộ (bỏ qua nếu là truyện lẻ)", "calibre:series" in meta or "belongs-to-collection" in meta),
        ("số tập (bỏ qua nếu là truyện lẻ)", "calibre:series_index" in meta or "group-position" in meta),
    ) if not found]
    if missing:
        notes["thông tin sách còn thiếu"] += missing
    languages = [(e.text or "").strip() for e in opf.findall(".//{*}metadata//{*}language")]
    if languages != ["vi"]:
        notes["ngôn ngữ khác 'vi'"].append(", ".join(languages) or "không ghi")


def _note_page(name: str, data: bytes, in_spine: bool, notes) -> None:
    soup = BeautifulSoup(_markup(data), "html.parser")
    for image in soup.find_all(("img", "image")):
        src = image.get("src") or image.get("xlink:href") or image.get("href") or ""
        if re.match(r"(?:https?:)?//", src):
            notes["ảnh trên mạng, không có trong sách"].append(f"{name}: {src}")
    if not in_spine:
        return
    empty = sum(1 for p in soup.find_all("p") if not p.get_text(strip=True)
                and not p.find([t for t in te.ATOMIC_TAGS if t not in ("br", "wbr")]))
    if empty:
        notes["đoạn trống"].append(f"{name}: {empty} đoạn")
    if soup.body and soup.body.get_text(strip=True) and not soup.find(HEADINGS):
        notes["trang có chữ nhưng không có tiêu đề h1-h6"].append(name)
    for block in te.iter_blocks(soup):
        text = _ADDRESS_RE.sub("#", block.get_text())
        for label, pattern in PROSE_CHECKS:
            for m in pattern.finditer(text):
                around = " ".join(text[max(0, m.start() - 20):m.end() + 20].split())
                notes[label].append(f"{name}: {around}")


def inspect_epub(path: str) -> Result:
    """Work out every fix and finding for `path` in memory; writes nothing."""
    fixes, notes, blockers = (collections.defaultdict(list), collections.defaultdict(list), [])
    source = te.read_epub(path)
    entries, renames = _fix_paths(path, source["entries"], fixes, blockers)
    opf = ET.fromstring(source["entries"][source["opf_name"]])
    epub3 = (opf.get("version") or "").startswith("3")
    book_title = " ".join((opf.findtext(".//{*}metadata//{*}title") or "").split())
    book = {**source, "entries": entries, "opf_name": renames.get(source["opf_name"], source["opf_name"])}
    pages = _pages(book)
    for name in list(entries):
        is_opf, is_ncx = name == book["opf_name"], name.lower().endswith(".ncx")
        if not (is_opf or is_ncx or name in pages):
            continue
        text = _editable(entries[name])
        if text is None:
            notes["không phải UTF-8, không tự sửa"].append(name)
            continue
        if is_opf:
            text = _fix_opf(text, name, fixes)
        elif is_ncx:
            text = _fix_ncx(text, name, fixes, notes)
        else:
            text = _fix_page(text, name, epub3, book_title, fixes, notes)
        entries[name] = text.encode("utf-8")

    _note_metadata(opf, notes)
    if "META-INF/encryption.xml" in entries:
        notes["có META-INF/encryption.xml (font hoặc nội dung bị mã hóa)"].append("META-INF/encryption.xml")
    for name in pages:
        _note_page(name, entries[name], name in book["spine"], notes)
    for name, data in entries.items():
        if name.lower().endswith(IMAGE_EXT) and not name.lower().endswith(".svg"):
            size = image_size(data)
            if size is None:
                notes["không đọc được kích thước ảnh"].append(name)
            elif min(size) < MIN_IMAGE_SIDE:
                notes[f"ảnh có cạnh ngắn dưới {MIN_IMAGE_SIDE} px (cần nhìn, không phải kết luận)"].append(
                    f"{name}: {size[0]}x{size[1]}")
    return Result(source, book, renames, fixes, notes, blockers)


# Tags that do not separate words; anything else counts as a break.
_INLINE = te.INLINE_TAGS + ("img", "image", "svg", "wbr", "small", "big", "font", "s", "strike", "del", "ins",
                            "q", "cite", "mark", "abbr", "dfn", "kbd", "samp", "var", "tt", "time", "bdi", "bdo")
_BREAK = "\x1e"


class _Flow(_Outline):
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
            self.text.append(_BREAK)

    def handle_data(self, data):
        if not self.in_nav:
            super().handle_data(data)


class _Book:
    """Whole-book prose without whitespace, with the gap before every character kept apart."""

    def __init__(self, path, ignore_punctuation=False):
        book = te.read_epub(path)
        missing = [n for n in book["spine"] if n not in book["entries"]]
        if missing:
            raise ValueError(f"{path}: spine thiếu file {', '.join(missing)}")
        self.hashes = {}
        for name, digest in _images(book["entries"]).items():
            self.hashes.setdefault(digest, name)
        self.shown = set()
        chars, gaps, self.starts, self.names, length = [], [], [], book["spine"], 0
        for name in book["spine"]:
            flow = _Flow()
            flow.feed(_markup(book["entries"][name]))
            flow.close()
            self.starts.append(length)
            prose = "".join(flow.text)
            if ignore_punctuation:
                prose = re.sub(r"\.{2,}[.…]*|…[.…]*", "…", re.sub("[“”]", '"', re.sub("[‘’]", "'", prose)))
            for space, word in re.findall(r"(\s*)(\S+)", _BREAK + prose):
                chars.append(word)
                gaps.append((_BREAK if _BREAK in space else "\xa0" if "\xa0" in space else " " if space else "-") + "-" * (len(word) - 1))
                length += len(word)
            for src in flow.images:
                target = te.resolve_href(posixpath.dirname(name), src)
                if target in book["entries"]:
                    self.shown.add(hashlib.sha256(book["entries"][target]).hexdigest())
        self.chars, self.gaps = "".join(chars), "".join(gaps)
        if not self.chars:
            raise ValueError(f"{path}: không đọc được chữ nào")

    def page(self, pos: int) -> str:
        return self.names[bisect.bisect_right(self.starts, min(pos, len(self.chars) - 1)) - 1]

    def excerpt(self, start: int, end: int, limit: int = 160) -> str:
        start, end = max(0, start), min(end, len(self.chars))
        cut = min(end, start + limit)
        text = "".join(("" if g == "-" else "[nbsp]" if g == "\xa0" else " ") + c
                       for c, g in zip(self.chars[start:cut], self.gaps[start:cut])).strip()
        return text + ("..." if cut < end else "")


def _sentences(chars: str) -> tuple:
    """Split on closing punctuation only, so layout never moves a boundary."""
    parts = re.findall(r"[^.!?…]+[.!?…]*|[.!?…]+", chars)
    starts = [0]
    for part in parts:
        starts.append(starts[-1] + len(part))
    return parts, starts


def compare_epubs(before: str, after: str, ignore_punctuation: bool = False) -> dict:
    """Differences in prose, word spacing and images; {} when the books match.

    Splitting or joining blocks and pages is layout and passes. Losing a gap
    between words, gaining one inside a block, or changing a visible no-break
    space is a text change. ignore_punctuation accepts other quote and ellipsis
    styles and any spacing that does not glue or split a word.
    """
    a, b = _Book(before, ignore_punctuation), _Book(after, ignore_punctuation)
    found = collections.defaultdict(list)
    (a_parts, a_starts), (b_parts, b_starts) = _sentences(a.chars), _sentences(b.chars)
    for op, i, i2, j, j2 in difflib.SequenceMatcher(None, a_parts, b_parts).get_opcodes():
        i, i2, j, j2 = a_starts[i], a_starts[i2], b_starts[j], b_starts[j2]
        if op != "equal":
            # Narrow to the characters that differ, then show some context.
            same = len(os.path.commonprefix([a.chars[i:i2], b.chars[j:j2]]))
            i, j = i + same, j + same
            same = len(os.path.commonprefix([a.chars[i:i2][::-1], b.chars[j:j2][::-1]]))
            i2, j2 = i2 - same, j2 - same
            label = "chữ thêm vào" if i == i2 else "chữ bị mất" if j == j2 else "chữ bị đổi"
            found[label].append(f"{a.page(i)} -> {b.page(j)}\n        trước: {a.excerpt(i - 20, i2 + 20)}"
                                f"\n        sau:   {b.excerpt(j - 20, j2 + 20)}")
            continue
        for k, (old, new) in enumerate(zip(a.gaps[i:i2], b.gaps[j:j2])):
            if ignore_punctuation and not ((old == "-") != (new == "-") and k and b.chars[j + k].isalnum()
                                           and b.chars[j + k - 1].isalnum()):
                continue
            if old != new and new != _BREAK and (old != _BREAK or new == "-"):
                found["khoảng trắng giữa chữ bị đổi"].append(
                    f"{a.page(i + k)} -> {b.page(j + k)}\n        trước: {a.excerpt(i + k - 20, i + k + 20)}"
                    f"\n        sau:   {b.excerpt(j + k - 20, j + k + 20)}")
    for label, digests, names in (
            ("ảnh bị mất hoặc bị đổi", a.hashes.keys() - b.hashes.keys(), a.hashes),
            ("ảnh mới, không có trong bản trước", b.hashes.keys() - a.hashes.keys(), b.hashes),
            ("ảnh còn trong file nhưng không còn hiện trên trang", (a.shown - b.shown) & b.hashes.keys(), a.hashes)):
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


def print_report(path: str, result: Result) -> None:
    print(f"Sách: {path}")
    for heading, groups in (("SỬA ĐƯỢC (nhóm A)", result.fixes), ("CHỈ BÁO CÁO, không tự sửa", result.notes),
                            ("CHẶN --apply", {b: [] for b in result.blockers})):
        if not groups and heading.startswith("CHẶN"):
            continue
        print(f"\n{heading}")
        if not groups:
            print("  không có")
        for label, places in groups.items():
            print(f"  - {label}" + (f": {len(places)}" if places else ""))
            for place in places[:SHOWN]:
                print(f"      {place}")
            if len(places) > SHOWN:
                print(f"      ... và {len(places) - SHOWN} chỗ nữa")
    print("\nCSS và font: công cụ này không kiểm tra.")


def apply_fixes(path: str, result: Result, out: str) -> None:
    """Write beside `out`, check what was really written, then move it in place."""
    if result.blockers:
        raise ValueError("sách có lỗi đóng gói không tự sửa được: " + "; ".join(result.blockers))
    folder = os.path.dirname(os.path.abspath(out))
    os.makedirs(folder, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix=".repair-", dir=folder) as tmp:
        written = os.path.join(tmp, "out.epub")
        te.write_epub(result.book, written, {})
        verify(result.source, te.read_epub(written), result.renames)
        again = inspect_epub(written).fixes
        if again:
            raise ValueError("chạy lần hai vẫn còn thay đổi: " + "; ".join(again))
        if os.path.lexists(out):
            raise ValueError(f"file đã tồn tại: {out}")
        te._replace_retry(written, out)


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description="Báo cáo và sửa phần đóng gói EPUB, giữ nguyên chữ và ảnh.")
    parser.add_argument("epub", nargs="?")
    parser.add_argument("--compare", nargs=2, metavar=("TRUOC", "SAU"),
                        help="so chữ và ảnh của hai bản; mã lỗi 1 nếu lệch")
    parser.add_argument("--apply", action="store_true", help="ghi bản đã sửa ra --out")
    parser.add_argument("--out", help="file mới; không được trùng file gốc hoặc đã tồn tại")
    parser.add_argument("--ignore-punctuation", action="store_true",
                        help="với --compare: bỏ qua kiểu ngoặc, dấu lửng và khoảng trắng quanh dấu câu")
    args = parser.parse_args(argv)
    if bool(args.epub) == bool(args.compare) or (args.compare and (args.apply or args.out)):
        parser.error("dùng một file EPUB, hoặc --compare với đúng hai file")
    if args.apply != bool(args.out):
        parser.error("--apply và --out phải đi cùng nhau")
    try:
        if args.compare:
            found = compare_epubs(*args.compare, args.ignore_punctuation)
            print_comparison(found)
            return 1 if found else 0
        if args.out and os.path.lexists(args.out):
            raise ValueError(f"file đã tồn tại: {args.out}")
        result = inspect_epub(args.epub)
        print_report(args.epub, result)
        if args.apply and not (result.fixes or result.blockers):
            print("\nKhông có gì để sửa, không ghi file.")
        elif args.apply:
            apply_fixes(args.epub, result, args.out)
            print(f"\nĐã ghi: {args.out}\nChữ, cấu trúc và ảnh khớp bản gốc. LƯU Ý: chưa chạy EPUBCheck.")
    except (OSError, ValueError, RuntimeError, ET.ParseError, zipfile.BadZipFile) as e:
        print(f"LỖI: {e}. Không ghi file.", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
