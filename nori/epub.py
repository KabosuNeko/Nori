"""Read, check and write an EPUB package."""
from __future__ import annotations

import os
import re
import tempfile
import xml.etree.ElementTree as ET
import zipfile
from urllib.parse import unquote

from nori.files import _fsync_dir, _replace_retry


def resolve_href(base_dir: str, href: str) -> str:
    """Resolve an OPF-relative href (with #fragment, ./, ../) to a zip entry name."""
    href = unquote(href.split("#")[0]).lstrip("/")
    parts = (base_dir.split("/") if base_dir else []) + href.split("/")
    out = []
    for p in parts:
        if p in ("", "."):
            continue
        if p == "..":
            if out:
                out.pop()
        else:
            out.append(p)
    return "/".join(out)


def read_epub(path: str) -> dict:
    """Read an EPUB into memory.

    Returns {entries: {zip_name: bytes}, spine: [zip_name, ...], opf_name,
    lang: dc:language or None}.
    """
    with zipfile.ZipFile(path) as z:
        entries = {n: z.read(n) for n in z.namelist()}

    container = entries.get("META-INF/container.xml")
    if container is None:
        raise ValueError("Not a valid EPUB: missing META-INF/container.xml")
    croot = ET.fromstring(container)
    rootfile = croot.find(".//{urn:oasis:names:tc:opendocument:xmlns:container}rootfile")
    if rootfile is None:
        rootfile = croot.find(".//rootfile")
    if rootfile is None:
        raise ValueError("Not a valid EPUB: container.xml has no rootfile")
    opf_name = rootfile.get("full-path")
    opf = entries.get(opf_name)
    if opf is None:
        raise ValueError(f"Not a valid EPUB: missing OPF {opf_name}")

    oroot = ET.fromstring(opf)
    base_dir = os.path.dirname(opf_name)

    manifest = {}
    for item in oroot.findall(".//{*}manifest/{*}item"):
        manifest[item.get("id")] = item.get("href")

    spine_names = []
    for ref in oroot.findall(".//{*}spine/{*}itemref"):
        href = manifest.get(ref.get("idref"))
        if href:
            spine_names.append(resolve_href(base_dir, href))

    lang = None
    lang_el = oroot.find(".//{*}metadata/{*}language")
    if lang_el is not None and (lang_el.text or "").strip():
        lang = lang_el.text.strip()[:2]

    return {"entries": entries, "spine": spine_names, "opf_name": opf_name, "lang": lang}


# Superset codecs: books labelled gb2312 or shift_jis routinely use characters outside them.
_CODECS = {"gb2312": "gb18030", "gbk": "gb18030", "shift_jis": "cp932", "shift-jis": "cp932", "sjis": "cp932",
           "utf8": "utf-8", "iso-8859-1": "cp1252", "us-ascii": "utf-8", "ascii": "utf-8"}
_DECLARED_RE = re.compile(r"""(<\?xml\b[^>]*?\bencoding\s*=\s*["'])([\w.:-]+)|(<meta\b[^>]*?\bcharset\s*=\s*["']?)([\w.:-]+)""",
                          re.IGNORECASE)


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
            raise ValueError("không phải UTF-8" + (" như đã khai báo" if declared else ", và trang không khai báo bảng mã"))
        return as_utf8
    try:
        text = data.decode(codec)
    except (LookupError, UnicodeDecodeError):
        raise ValueError(f"không đọc được bằng bảng mã đã khai báo {name}") from None
    if as_utf8 is not None and as_utf8 != text and "\x1b" not in as_utf8:
        raise ValueError(f"khai báo {name} nhưng đọc bằng UTF-8 cũng được")
    return text


def normalize_encoding(book: dict) -> None:
    """Turn every HTML page into UTF-8 in memory; ValueError names the pages that are uncertain.

    Everything after this decodes UTF-8 with replacement, which would silently
    drop or garble a page in another encoding.
    """
    uncertain = []
    for name in dict.fromkeys([*book["spine"], *book["entries"]]):
        data = book["entries"].get(name)
        if data is None or not (name in book["spine"] or name.lower().endswith((".xhtml", ".html", ".htm"))):
            continue
        try:
            text = decode_page(data)
        except ValueError as e:
            uncertain.append(f"{name}: {e}")
            continue
        # A UTF-8 page keeps its bytes; any other label would be wrong once the page is Vietnamese.
        head = _DECLARED_RE.sub(
            lambda m: m[0] if (m[2] or m[4]).lower() == "utf-8" else (m[1] or m[3]) + "utf-8", text[:2048])
        converted = (head + text[2048:]).encode("utf-8")
        if converted != data:
            book["entries"][name] = converted
    if uncertain:
        raise ValueError("không chắc bảng mã, sửa khai báo encoding trong bản chép rồi chạy lại: " + "; ".join(uncertain))


def _safe_zip_name(name: str) -> bool:
    return bool(name) and not name.startswith("/") and "\\" not in name \
        and ".." not in name.split("/")


def epub_structure_problems(path: str) -> list:
    """Lightweight EPUB packaging validator (no external EPUBCheck needed).

    Checks mimetype placement/compression, duplicate/unsafe zip paths, the
    container rootfile, OPF manifest references and spine idrefs. Returns a
    list of human-readable problems ([] when valid).
    """
    problems = []
    try:
        with zipfile.ZipFile(path) as z:
            bad = z.testzip()
            if bad is not None:
                return [f"corrupt zip entry: {bad}"]
            infos = z.infolist()
            names = [i.filename for i in infos]
            if not names:
                return ["empty zip"]
            if len(names) != len(set(names)):
                problems.append("duplicate zip entries")
            for name in names:
                if not _safe_zip_name(name):
                    problems.append(f"unsafe zip path: {name}")
            first = infos[0]
            if first.filename != "mimetype":
                problems.append("mimetype is not the first zip entry")
            elif first.compress_type != zipfile.ZIP_STORED:
                problems.append("mimetype must be stored uncompressed")
            if "mimetype" not in names:
                problems.append("missing mimetype")
            elif z.read("mimetype").strip() != b"application/epub+zip":
                problems.append("invalid mimetype content")
            entries = {n: z.read(n) for n in names}
    except (OSError, zipfile.BadZipFile) as e:
        return [f"unreadable zip: {e}"]

    container = entries.get("META-INF/container.xml")
    if container is None:
        problems.append("missing META-INF/container.xml")
        return problems
    try:
        croot = ET.fromstring(container)
        rootfile = croot.find(".//{urn:oasis:names:tc:opendocument:xmlns:container}rootfile")
        if rootfile is None:
            rootfile = croot.find(".//rootfile")
        opf_name = rootfile.get("full-path") if rootfile is not None else None
    except ET.ParseError as e:
        problems.append(f"invalid container.xml: {e}")
        return problems
    if not opf_name:
        problems.append("container.xml has no rootfile")
        return problems
    opf = entries.get(opf_name)
    if opf is None:
        problems.append(f"missing OPF: {opf_name}")
        return problems
    try:
        oroot = ET.fromstring(opf)
    except ET.ParseError as e:
        problems.append(f"invalid OPF {opf_name}: {e}")
        return problems
    base_dir = os.path.dirname(opf_name)
    manifest = {}
    for item in oroot.findall(".//{*}manifest/{*}item"):
        item_id = item.get("id")
        href = item.get("href") or ""
        if not item_id:
            continue
        manifest[item_id] = href
        if not href or re.match(r"^[a-zA-Z][a-zA-Z0-9+.-]*://", href) or href.startswith("data:"):
            continue
        target = resolve_href(base_dir, href)
        if target not in entries:
            problems.append(f"manifest item missing from archive: {href}")
    for ref in oroot.findall(".//{*}spine/{*}itemref"):
        idref = ref.get("idref")
        if idref not in manifest:
            problems.append(f"spine references missing manifest id: {idref}")
            continue
        href = manifest[idref]
        target = resolve_href(base_dir, href)
        if target not in entries:
            problems.append(f"spine item missing from archive: {href}")
    return problems


def write_epub(book: dict, out_path: str, changed: dict[str, bytes]) -> None:
    """Write a new EPUB atomically, replacing changed entries, then validate it."""
    names = list(book["entries"].keys())
    mimetype_name = "mimetype" if "mimetype" in book["entries"] else None
    folder = os.path.dirname(os.path.abspath(out_path)) or "."
    os.makedirs(folder, exist_ok=True)
    fd, tmp = tempfile.mkstemp(prefix=".tmp-epub-", suffix=".epub", dir=folder)
    os.close(fd)

    def writestr(zf, name: str, data: bytes, force_store: bool):
        zi = zipfile.ZipInfo(name, (1980, 1, 1, 0, 0, 0))
        zf.writestr(zi, data, compress_type=zipfile.ZIP_STORED if force_store else zipfile.ZIP_DEFLATED)

    try:
        with zipfile.ZipFile(tmp, "w") as z:
            if mimetype_name:
                writestr(z, mimetype_name, book["entries"][mimetype_name], force_store=True)
            for name in names:
                if name == mimetype_name:
                    continue
                writestr(z, name, changed.get(name, book["entries"][name]), force_store=False)
        problems = epub_structure_problems(tmp)
        if problems:
            raise RuntimeError("output EPUB failed structure check: " + "; ".join(problems))
        _replace_retry(tmp, out_path)
        _fsync_dir(folder)
    except BaseException:
        try:
            os.unlink(tmp)
        except OSError:
            pass
        raise
