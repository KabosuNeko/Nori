"""Vietnamese metadata, table of contents and page direction of the finished book."""
from __future__ import annotations

import os
import re
import xml.etree.ElementTree as ET

from bs4 import BeautifulSoup


def set_epub_lang(book: dict, dst_lang: str) -> None:
    """Best-effort: set <dc:language> in content.opf to the target language."""
    opf = book["entries"].get(book["opf_name"])
    if not opf:
        return
    try:
        ns = "{http://purl.org/dc/elements/1.1/}"
        oroot = ET.fromstring(opf)
        for lang_el in oroot.findall(f".//{ns}language"):
            lang_el.text = dst_lang
        book["entries"][book["opf_name"]] = ET.tostring(oroot, encoding="utf-8", xml_declaration=True)
    except Exception:
        pass


# A Japanese EPUB sets `writing-mode: vertical-rl` (usually on body or a wrapper
# class) and an rtl spine. The translation is Vietnamese — horizontal, ltr — so
# leaving those in makes readers that honor the publisher CSS show the
# translation in vertical columns and turn pages backwards. !important is
# required: the vertical declaration usually sits on a publisher class, whose
# specificity beats a plain element selector.
VERTICAL_CSS_MARKER = "/* ---- vertical -> horizontal (vi output) ---- */"
VERTICAL_CSS = VERTICAL_CSS_MARKER + """
html, body, body * {
  writing-mode: horizontal-tb !important;
  -epub-writing-mode: horizontal-tb !important;
  -webkit-writing-mode: horizontal-tb !important;
  text-combine-upright: none !important;
  -webkit-text-combine: none !important;
}
"""
_RTL_LANGS = ("ar", "he", "fa", "ur")


def _is_vertical_epub(book: dict) -> bool:
    """True when the book declares vertical writing anywhere: a stylesheet or an
    inline style (`writing-mode: vertical-rl` / `tb-rl`)."""
    for name, data in book["entries"].items():
        if not name.lower().endswith((".css", ".xhtml", ".html", ".htm")):
            continue
        if re.search(r"writing-mode\s*:\s*(vertical|tb-rl)",
                     data.decode("utf-8", errors="replace")):
            return True
    return False


def normalize_vertical_layout(book: dict, dst: str) -> tuple:
    """Make a vertical (Japanese) source package horizontal/ltr for an LTR
    target: append the VERTICAL_CSS override to every stylesheet and flip an
    rtl spine to ltr. No-op for a horizontal book (all EN sources) or an RTL
    target language, so nothing changes for the normal path.

    Returns (stylesheets_touched, progression_flipped).

    ponytail: EPUB dọc mà KHÔNG có stylesheet nào (dựng bằng style="" inline)
    -> không còn chỗ nối override; đường nâng cấp là chèn <style> vào từng doc.
    """
    if dst.lower()[:2] in _RTL_LANGS:
        return 0, False

    opf = book["entries"].get(book["opf_name"])
    flipped = False
    if opf:
        try:
            oroot = ET.fromstring(opf)
            spine = oroot.find(".//{*}spine")
            if spine is not None and (spine.get("page-progression-direction") or "").lower() == "rtl":
                spine.set("page-progression-direction", "ltr")
                book["entries"][book["opf_name"]] = ET.tostring(
                    oroot, encoding="utf-8", xml_declaration=True)
                flipped = True
        except Exception:
            pass

    if not (_is_vertical_epub(book) or flipped):
        return 0, flipped

    n = 0
    for name in list(book["entries"]):
        if not name.lower().endswith(".css"):
            continue
        css = book["entries"][name].decode("utf-8", errors="replace")
        if VERTICAL_CSS_MARKER in css:
            continue
        book["entries"][name] = (css.rstrip() + "\n" + VERTICAL_CSS).encode("utf-8")
        n += 1
    return n, flipped


NCX_NS = "http://www.daisy.org/z3986/2005/ncx/"
# Genre-NEUTRAL nav labels (book furniture, not series terms): used only as a
# fallback when no translated TOC page exists to borrow the labels from.
FALLBACK_VI_LABELS = {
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
    # Chinese (simplified/traditional) nav labels, same book-furniture role.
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


def localize_title(title: str) -> str:
    """Localize only the volume marker of a book title, keeping the series name.

    Genre-agnostic: only handles the universal volume phrasing
    ("Volume N" / "Vol. N" in EN, "第N巻" in JA, "第N卷" in ZH -> "Tập N");
    everything else is left untouched because a series name must never be
    rewritten by a rules table.
    """
    t = re.sub(r"\b(?:Volume|Vol\.?)\s+(\d+)\b", r"Tập \1", title, flags=re.IGNORECASE)
    t = re.sub(r"第\s*(\d+)\s*[巻卷]", r"Tập \1", t)
    return t


# CJK chapter labels use Chinese numerals ("第一章" = chapter 1) which a digit
# regex cannot map; this converts the numeral between 第 and 章 (1..9999).
_CN_NUMERALS = {"零": 0, "一": 1, "二": 2, "两": 2, "三": 3, "四": 4, "五": 5,
                "六": 6, "七": 7, "八": 8, "九": 9}
_CN_UNITS = {"十": 10, "百": 100, "千": 1000}


def _cn_numeral_to_arabic(s: str) -> str | None:
    total = 0
    cur = 0
    for ch in s:
        if ch in _CN_NUMERALS:
            cur = _CN_NUMERALS[ch]
        elif ch in _CN_UNITS:
            total += (cur or 1) * _CN_UNITS[ch]
            cur = 0
        else:
            return None
    return str(total + cur) if s else None


def _ncx_label_text(label: str, en2vi: dict, dst: str) -> str:
    """Translate one toc.ncx navLabel.

    Exact match wins, then "Chapter N" / "第N章" (Latin or Chinese numerals)
    is matched by its number against the translated TOC labels (covers
    EN/NCX label mismatches like the community rename of a character), then
    "Chương N" plus the untranslated chapter title, then the static
    genre-neutral table. Labels that still can't be translated are kept
    unchanged rather than invented.
    """
    if label in en2vi:
        return en2vi[label]
    title = ""
    m = re.match(r"^第\s*([零一二三四五六七八九十百千两]+)\s*章", label)
    if m and _cn_numeral_to_arabic(m.group(1)) is not None:
        title = label[m.end():]
        label = "第" + _cn_numeral_to_arabic(m.group(1)) + "章"
    m = re.match(r"^(?:Chapter|Chương)\s+(\d+)", label, re.IGNORECASE)
    if not m:
        m = re.match(r"^第\s*(\d+)\s*章", label)
    if m:
        num = m.group(1)
        for en, vi in en2vi.items():
            em = re.match(r"^(?:Chapter|Chương)\s+(\d+)", en, re.IGNORECASE)
            if em and em.group(1) == num:
                return vi
        if dst.lower().startswith("vi"):
            # "Chapter 1.5" is its own chapter, not chapter 1 titled "5".
            part, title = re.match(r"((?:[.-]\d+)?)[\s:：.、\-–—]*(.*)",
                                   title or label[m.end():], re.DOTALL).groups()
            return f"Chương {num}{part}" + (f": {title}" if title else "")
    if dst.lower().startswith("vi"):
        return FALLBACK_VI_LABELS.get(label, label)
    return label


def _toc_label_pairs(book: dict, changed: dict) -> tuple:
    """Return (en_labels, vi_labels) from the translated TOC page, if any.

    The TOC is a usual-spine page, so when translated its label list lines up
    positionally with the original; using it keeps every genre consistent
    (the model settled the labels once, the NCX reuses them).
    """
    for name in book["spine"]:
        if "toc" not in os.path.basename(name).lower():
            continue
        if name not in book["entries"] or name not in changed:
            continue
        en_html = book["entries"][name].decode("utf-8", errors="replace")
        vi_html = changed[name]
        if isinstance(vi_html, bytes):
            vi_html = vi_html.decode("utf-8", errors="replace")
        en_li = [li.get_text(" ", strip=True) for li in BeautifulSoup(en_html, "html.parser").find_all("li")]
        vi_li = [li.get_text(" ", strip=True) for li in BeautifulSoup(vi_html, "html.parser").find_all("li")]
        if en_li and len(en_li) == len(vi_li):
            return en_li, vi_li
    return [], []


def localize_meta(book: dict, changed: dict, dst: str) -> None:
    """Translate the sidecar metadata files (toc.ncx labels, OPF title) too.

    Runs right before the output is written so almost every file shipped in
    the EPUB is in the target language, not only the spine content: the nav
    labels borrow the already-translated TOC page (exact + chapter-number
    matching), the <dc:title>/<docTitle> only gets volume markers localized.
    """
    en_labels, vi_labels = _toc_label_pairs(book, changed)
    en2vi = dict(zip(en_labels, vi_labels)) if en_labels else {}

    opf = book["entries"].get(book["opf_name"])
    if opf:
        try:
            ns = "{http://purl.org/dc/elements/1.1/}"
            oroot = ET.fromstring(opf)
            for title_el in oroot.findall(f".//{ns}title"):
                if title_el.text:
                    title_el.text = localize_title(title_el.text)
            book["entries"][book["opf_name"]] = ET.tostring(oroot, encoding="utf-8", xml_declaration=True)
        except Exception:
            pass

    ncx_name = next((n for n in book["entries"] if n.lower().endswith(".ncx")), None)
    if ncx_name:
        try:
            nroot = ET.fromstring(book["entries"][ncx_name])
            for nav_label in nroot.iter(f"{{{NCX_NS}}}navLabel"):
                text_el = nav_label.find(f"{{{NCX_NS}}}text")
                if text_el is not None and text_el.text:
                    text_el.text = _ncx_label_text(text_el.text, en2vi, dst)
            doc_title = nroot.find(f"{{{NCX_NS}}}docTitle/{{{NCX_NS}}}text")
            if doc_title is not None and doc_title.text:
                doc_title.text = localize_title(doc_title.text)
            book["entries"][ncx_name] = ET.tostring(nroot, encoding="utf-8", xml_declaration=True)
        except Exception:
            pass

    _localize_nav(book, changed, en2vi, dst)


def _is_nav_doc(data) -> bool:
    """True when the entry looks like an EPUB3 nav document (epub:type="toc"),
    single- or double-quoted."""
    text = data.decode("utf-8", errors="replace") if isinstance(data, bytes) else data
    return bool(re.search(r"""epub:type\s*=\s*["']toc["']""", text))


def _localize_nav(book: dict, changed: dict, en2vi: dict, dst: str) -> None:
    """Localize the EPUB3 nav document (nav.xhtml) that some publishers use
    INSTEAD of toc.ncx; readers navigate via its <a> labels, so the labels
    must be translated and their hrefs kept. Nav documents in the spine were
    already translated as content by translate_document, so they are skipped.
    """
    for name, data in list(book["entries"].items()):
        if name in changed:
            continue
        lower = name.lower()
        if not lower.endswith((".xhtml", ".html", ".htm")):
            continue
        if not _is_nav_doc(data):
            continue
        try:
            soup = BeautifulSoup(data.decode("utf-8", errors="replace"), "html.parser")
            nav = soup.find("nav", attrs={"epub:type": "toc"}) or soup.find("nav", id="toc")
            if nav is None:
                continue
            for li in nav.find_all("li"):
                a = li.find("a")
                if a and a.get_text(" ", strip=True):
                    a.string = _ncx_label_text(a.get_text(" ", strip=True), en2vi, dst)
            book["entries"][name] = str(soup).encode("utf-8")
        except Exception:
            pass
