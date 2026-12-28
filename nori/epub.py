"""Read, check and write an EPUB package."""

from __future__ import annotations

import os
import posixpath
import re
import tempfile
import xml.etree.ElementTree as ET
import zipfile
from dataclasses import dataclass
from pathlib import Path
from urllib.parse import unquote

from nori.files import FILE_ERRORS, replace

HTML_ENDINGS = (".xhtml", ".html", ".htm")
MIMETYPE = b"application/epub+zip"


def resolve_href(base_dir: str, href: str) -> str:
    """Zip entry name for a link; '..' never climbs above the root."""
    path = posixpath.normpath(posixpath.join("/", base_dir, unquote(href.split("#")[0]).lstrip("/")))
    return path.lstrip("/")


@dataclass
class Book:
    entries: dict[str, bytes]
    spine: list[str]  # names of entries; a broken book may name one it does not have
    opf_name: str = ""
    lang: str = ""
    title: str = ""


def read_epub(path) -> Book:
    """ValueError when it is not an EPUB."""
    try:
        with zipfile.ZipFile(path) as z:
            entries = {name: z.read(name) for name in z.namelist()}
    except OSError:
        raise
    except (*FILE_ERRORS, RuntimeError) as e:  # RuntimeError: a password, or a compression zipfile does not know
        raise ValueError(f"không phải EPUB: file zip hỏng, {e}") from None
    opf_name, package = _package(entries)
    base = posixpath.dirname(opf_name)
    manifest = {item.get("id"): item.get("href") for item in package.iterfind("{*}manifest/{*}item")}
    spine = [
        resolve_href(base, href)
        for ref in package.iterfind("{*}spine/{*}itemref")
        if (href := manifest.get(ref.get("idref")))
    ]

    if not spine:
        raise ValueError("EPUB không có trang nào trong spine")

    def text(name):
        return " ".join((package.findtext(f"{{*}}metadata/{{*}}{name}") or "").split())

    return Book(entries, spine, opf_name, lang=text("language")[:2].lower(), title=text("title"))


def _package(entries: dict) -> tuple[str, ET.Element]:
    """(name, root) of the OPF."""
    try:
        container = ET.fromstring(entries["META-INF/container.xml"])
        rootfile = container.find(".//{*}rootfile")
        if rootfile is None:
            raise ValueError("không phải EPUB: container.xml không trỏ tới file OPF nào")
        name = rootfile.get("full-path", "")
        return name, ET.fromstring(entries[name])
    except KeyError as e:
        raise ValueError(f"không phải EPUB: thiếu {e.args[0]}") from None
    except ET.ParseError as e:
        raise ValueError(f"không phải EPUB: container.xml hoặc OPF hỏng, {e}") from None


# Superset codecs: books labelled gb2312 or shift_jis routinely use characters outside them.
_CODECS = {
    "gb2312": "gb18030",
    "gbk": "gb18030",
    "shift_jis": "cp932",
    "shift-jis": "cp932",
    "sjis": "cp932",
    "utf8": "utf-8",
    "iso-8859-1": "cp1252",
    "us-ascii": "utf-8",
    "ascii": "utf-8",
}
_DECLARED_RE = re.compile(
    r"""(<\?xml\b[^>]*?\bencoding\s*=\s*["'])([\w.:-]+)|(<meta\b[^>]*?\bcharset\s*=\s*["']?)([\w.:-]+)""", re.IGNORECASE
)


def decode_page(data: bytes) -> str:
    """Text of an HTML page in the encoding it declares; ValueError when that is not certain."""
    if data.startswith((b"\xff\xfe", b"\xfe\xff")):
        return data.decode("utf-16")
    for start, codec in ((b"<\0", "utf-16-le"), (b"\0<", "utf-16-be")):
        if data.startswith(start):
            return data.decode(codec)
    declared = _DECLARED_RE.search(data[:2048].decode("latin-1"))
    name = (declared[2] or declared[4]).lower() if declared else "utf-8"
    codec = _CODECS.get(name, name)
    try:
        as_utf8 = data.decode("utf-8")
    except UnicodeDecodeError:
        as_utf8 = None
    if codec == "utf-8":
        if as_utf8 is None:
            raise ValueError(
                "không phải UTF-8" + (" như đã khai báo" if declared else ", và trang không khai báo bảng mã")
            )
        return as_utf8
    try:
        text = data.decode(codec)
    except LookupError, UnicodeDecodeError:
        raise ValueError(f"không đọc được bằng bảng mã đã khai báo {name}") from None
    if as_utf8 is not None and as_utf8 != text and "\x1b" not in as_utf8:
        raise ValueError(f"khai báo {name} nhưng đọc bằng UTF-8 cũng được")
    return text


def normalize_encoding(book: Book) -> None:
    """Turn every HTML page into UTF-8 in memory; ValueError names the pages that are uncertain.

    Everything after this decodes UTF-8 with replacement, which would silently
    drop or garble a page in another encoding.
    """
    uncertain = []
    for name in dict.fromkeys([*book.spine, *book.entries]):
        data = book.entries.get(name)
        if data is None or not (name in book.spine or name.lower().endswith(HTML_ENDINGS)):
            continue
        try:
            text = decode_page(data)
        except ValueError as e:
            uncertain.append(f"{name}: {e}")
            continue
        # A UTF-8 page keeps its bytes; any other label would be wrong once the page is Vietnamese.
        head = _DECLARED_RE.sub(
            lambda m: m[0] if (m[2] or m[4]).lower() == "utf-8" else (m[1] or m[3]) + "utf-8", text[:2048]
        )
        converted = (head + text[2048:]).encode("utf-8")
        if converted != data:
            book.entries[name] = converted
    if uncertain:
        raise ValueError(
            "không chắc bảng mã, sửa khai báo encoding trong bản chép rồi chạy lại: " + "; ".join(uncertain)
        )


def is_safe_name(name: str) -> bool:
    return bool(name) and not name.startswith("/") and "\\" not in name and ".." not in name.split("/")


def structure_problems(path) -> list[str]:
    """What makes the package unreadable; EPUBCheck covers the rest."""
    try:
        with zipfile.ZipFile(path) as z:
            infos = z.infolist()
            entries = {info.filename: z.read(info) for info in infos}
    except (*FILE_ERRORS, RuntimeError) as e:
        return [f"không đọc được file zip: {e}"]
    if not infos:
        return ["file zip trống"]
    problems = [f"unsafe zip path: {name}" for name in entries if not is_safe_name(name)]
    if len(entries) != len(infos):
        problems.append("có hai mục trùng tên trong file zip")
    if entries.get("mimetype", b"").strip() != MIMETYPE:
        problems.append("mimetype thiếu hoặc sai nội dung")
    elif infos[0].filename != "mimetype" or infos[0].compress_type != zipfile.ZIP_STORED:
        problems.append("mimetype phải đứng đầu và không nén")
    try:
        opf_name, package = _package(entries)
    except ValueError as e:
        return [*problems, str(e)]
    base = posixpath.dirname(opf_name)
    manifest = {item.get("id"): item.get("href") or "" for item in package.iterfind("{*}manifest/{*}item")}
    problems += [
        f"manifest ghi {href} nhưng sách không có file đó"
        for href in manifest.values()
        if not re.match(r"[a-zA-Z][a-zA-Z0-9+.-]*:", href) and resolve_href(base, href) not in entries
    ]
    problems += [
        f"spine trỏ tới id không có trong manifest: {ref.get('idref')}"
        for ref in package.iterfind("{*}spine/{*}itemref")
        if ref.get("idref") not in manifest
    ]
    return problems


def write_epub(book: Book, out, changed: dict) -> None:
    """Write beside `out`, check the result, then move it into place."""
    folder = Path(out).absolute().parent
    folder.mkdir(parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(prefix=".tmp-epub-", suffix=".epub", dir=folder)
    os.close(fd)
    try:
        with zipfile.ZipFile(tmp, "w", zipfile.ZIP_DEFLATED) as z:
            for name in sorted(book.entries, key=lambda name: name != "mimetype"):
                # A fixed date: the same book gives the same file.
                z.writestr(
                    zipfile.ZipInfo(name, (1980, 1, 1, 0, 0, 0)),
                    changed.get(name, book.entries[name]),
                    compress_type=zipfile.ZIP_STORED if name == "mimetype" else zipfile.ZIP_DEFLATED,
                )
        problems = structure_problems(tmp)
        if problems:
            raise ValueError("gói EPUB hỏng: " + "; ".join(problems))
        replace(tmp, out)
    except BaseException:
        Path(tmp).unlink(missing_ok=True)
        raise
