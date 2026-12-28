"""Chuyển PDF có chữ thành EPUB thô, để format sau.

    uv run nori pdf sach.pdf                  # tạo sach.epub
    uv run nori pdf sach.pdf -o source.epub
    uv run nori pdf thu_muc/ -o truyen.epub   # mỗi PDF trong thư mục là một chương

Không ghi đè file đã có. Cần cài thêm: uv sync --extra pdf
"""

import argparse
import collections
import html
import os
import re
import statistics
import sys
import tempfile
import uuid

from nori.compare import shared_start
from nori.files import replace

try:
    import pymupdf
    from ebooklib import epub
except ModuleNotFoundError as e:
    sys.exit(f"LỖI: thiếu {e.name}. Cài một lần: uv sync --extra pdf")


def natural_key(name: str) -> list:
    """Sort key that puts chapter 2 before chapter 10."""
    return [int(t) if t.isdigit() else t.lower() for t in re.split(r"(\d+)", name)]


def list_pdfs(directory: str) -> list:
    return sorted(
        (os.path.join(directory, f) for f in os.listdir(directory) if f.lower().endswith(".pdf")),
        key=natural_key,
    )


_GENERIC_SERIES_LABELS = {
    "hồi",
    "chương",
    "phần",
    "kết",
    "tập",
    "quyển",
    "chapter",
    "chap",
    "part",
    "volume",
    "vol",
    "book",
}


def _valid_series_label(label: str) -> bool:
    return (
        len(label) >= 2
        and not label.isdigit()
        and label.casefold() not in _GENERIC_SERIES_LABELS
        and bool(re.search(r"[^\W\d_]", label, re.UNICODE))
    )


def common_suffix(names: list) -> str:
    """Shared series label from file stems.

    Prefer a common suffix (e.g. "... - Series"), then fall back to the common
    prefix with its trailing chapter number removed (e.g. "Series 01",
    "Series 02" -> "Series"). Generic chapter words and numeric-only tails are
    ignored; a single name has no shared label.
    """
    if len(names) < 2:
        return ""
    rev = [n[::-1] for n in names]
    suffix = rev[0][: shared_start(*rev)][::-1].strip(" _-–")
    if suffix and _valid_series_label(suffix):
        return suffix
    prefix = names[0][: shared_start(*names)]
    prefix = re.sub(r"[\s_\-–]*\d+\s*$", "", prefix).strip(" _-–")
    return prefix if _valid_series_label(prefix) else ""


def _strip_series_label(text: str, label: str) -> str:
    """Strip label from text only at a non-alphanumeric boundary."""
    if not text or not _valid_series_label(label):
        return text
    if text.endswith(label):
        head = text[: -len(label)]
        if not head or not head[-1].isalnum():
            return head.strip(" _-–")
    if text.startswith(label):
        tail = text[len(label) :]
        if not tail or not tail[0].isalnum():
            return tail.strip(" _-–")
    return text


def _line_from_chars(chars: list) -> str:
    """One line of text from (x0, x1, char).

    Many PDFs, web pages printed to PDF above all, hold no space characters, so a
    gap that is wide for the size of the letters counts as one.
    """
    if not chars:
        return ""
    chars.sort(key=lambda c: c[0])
    widths = [c[1] - c[0] for c in chars if c[1] - c[0] > 0]
    med_w = statistics.median(widths) if widths else 8.0
    thresh = max(1.0, 0.12 * med_w)

    out: list = []
    prev_x1 = None
    last_space = False
    for x0, x1, c in chars:
        if c == " ":
            if not last_space:
                out.append(" ")
                last_space = True
            prev_x1 = x1
            continue
        if prev_x1 is not None and x0 - prev_x1 > thresh and not last_space:
            out.append(" ")
            last_space = True
        out.append(c)
        last_space = False
        prev_x1 = x1
    return "".join(out)


def extract_pages(pdf_path: str) -> list:
    """Text of every page; an empty page stays as "" so bookmarks keep pointing at the right one."""
    pages = []
    with pymupdf.open(pdf_path) as doc:
        for page in doc:
            raw = page.get_text("rawdict")
            blocks_out = []
            for block in raw["blocks"]:
                lines_out = []
                for line in block.get("lines", []):
                    chars = []
                    for span in line["spans"]:
                        for ch in span["chars"]:
                            bbox = ch["bbox"]
                            chars.append((bbox[0], bbox[2], ch["c"]))
                    lines_out.append(_line_from_chars(chars))
                block_text = "\n".join(ln for ln in lines_out if ln.strip())
                if block_text:
                    blocks_out.append(block_text)
            pages.append("\n\n".join(blocks_out).strip())
    return pages


def strip_repeated_lines(pages: list) -> list:
    """Drop headers and footers: lines seen at the edge of many pages.

    Only the first and last two lines of a page count. A short file needs just two
    pages to agree, and a short reply inside the pages would be lost.
    """

    def edge_rows(lines: list) -> set:
        rows = [i for i, ln in enumerate(lines) if ln.strip()]
        return set(rows[:2] + rows[-2:])

    split = [text.splitlines() for text in pages]
    edges = [edge_rows(lines) for lines in split]
    counts = collections.Counter()
    for lines, rows in zip(split, edges, strict=True):
        counts.update({lines[i] for i in rows})
    threshold = max(2, int(len(pages) * 0.3))
    repeated = {line for line, n in counts.items() if n >= threshold}
    if not repeated:
        return pages
    return [
        "\n".join(ln for i, ln in enumerate(lines) if i not in rows or ln not in repeated)
        for lines, rows in zip(split, edges, strict=True)
    ]


def split_by_toc(toc: list, pages: list) -> list:
    """[(title, pages)] by top-level bookmark; [] when there is none.

    Pages before the first bookmark become a part of their own instead of being lost.
    A bookmark that leads nowhere has page -1 and counts as the first page.
    """
    starts = [(name, max(0, page_no - 1)) for level, name, page_no in toc if level == 1]
    if not starts:
        return []
    starts.sort(key=lambda s: s[1])
    chapters = []
    if any(pages[: starts[0][1]]):
        chapters.append(("Mở đầu", pages[: starts[0][1]]))
    for i, (name, start) in enumerate(starts):
        end = starts[i + 1][1] if i + 1 < len(starts) else len(pages)
        chapters.append((name, pages[start:end]))
    return chapters


def pdf_metadata(pdf_path: str) -> dict:
    with pymupdf.open(pdf_path) as doc:
        meta = doc.metadata or {}
    return {
        "title": (meta.get("title") or "").strip() or os.path.splitext(os.path.basename(pdf_path))[0],
        "author": (meta.get("author") or "").strip(),
    }


def render_cover(pdf_path: str) -> bytes | None:
    """The first page as PNG; a book without a cover is better than no book."""
    try:
        with pymupdf.open(pdf_path) as doc:
            return doc[0].get_pixmap(dpi=150).tobytes("png")
    except Exception as e:
        print(f"CẢNH BÁO: không lấy được ảnh bìa: {e}")
        return None


def html_body(text: str) -> str:
    paragraphs = []
    for block in re.split(r"\n\s*\n", text):
        lines = [ln.strip() for ln in block.splitlines() if ln.strip()]
        if lines:
            paragraphs.append("<p>" + html.escape(" ".join(lines)) + "</p>")
    return "\n".join(paragraphs)


def build_epub(title: str, author: str, chapters, cover: bytes | None, out_path: str) -> None:
    """`chapters` holds (title, pages). No CSS: the format step brings its own."""
    book = epub.EpubBook()
    book.set_identifier(str(uuid.uuid4()))
    book.set_title(title)
    book.set_language("vi")
    if author:
        book.add_author(author)

    epub_items = []
    toc = []

    if cover:
        book.set_cover("cover.png", cover)
        toc.append(epub.Link("cover.xhtml", "Bìa", "cover"))

    title_item = epub.EpubHtml(title="Tựa đề", file_name="titlepage.xhtml", lang="vi")
    author_html = f"<p>{html.escape(author)}</p>" if author else ""
    title_item.content = f"<h1>{html.escape(title)}</h1>{author_html}"
    book.add_item(title_item)
    epub_items.append(title_item)
    toc.append(epub.Link("titlepage.xhtml", "Tựa đề", "titlepage"))

    for idx, (chap_title, pages) in enumerate(chapters, start=1):
        uid = f"chap_{idx:03d}"
        item = epub.EpubHtml(
            title=chap_title,
            file_name=f"{uid}.xhtml",
            lang="vi",
        )
        body = "\n".join(html_body(p) for p in pages)
        item.content = f"<h1>{html.escape(chap_title)}</h1>\n{body}"
        book.add_item(item)
        epub_items.append(item)
        toc.append(epub.Link(f"{uid}.xhtml", chap_title, uid))

    book.toc = tuple(toc)
    book.add_item(epub.EpubNcx())
    book.add_item(epub.EpubNav())

    spine = ["nav"]
    if cover:
        spine.insert(0, "cover")
    spine += epub_items  # the items themselves, so ebooklib writes the ids of the manifest
    book.spine = spine

    folder = os.path.dirname(os.path.abspath(out_path))
    os.makedirs(folder, exist_ok=True)
    fd, tmp = tempfile.mkstemp(prefix=".tmp-epub-", suffix=".epub", dir=folder)
    os.close(fd)
    try:
        epub.write_epub(tmp, book, {})
        replace(tmp, out_path)
    except BaseException:
        if os.path.exists(tmp):
            os.unlink(tmp)
        raise


def convert_single(pdf_path: str, out_path: str) -> None:
    meta = pdf_metadata(pdf_path)
    pages = strip_repeated_lines(extract_pages(pdf_path))
    if not any(pages):
        sys.exit(f"LỖI: '{pdf_path}' không có văn bản trích xuất được (có thể là bản scan, cần OCR).")

    with pymupdf.open(pdf_path) as doc:
        chapters = split_by_toc(doc.get_toc(), pages)
    if not chapters:
        chunk = 20
        chapters = [(f"Phần {i // chunk + 1}", pages[i : i + chunk]) for i in range(0, len(pages), chunk)]

    build_epub(meta["title"], meta["author"], chapters, render_cover(pdf_path), out_path)
    print(f"Đã tạo: {out_path} ({len(chapters)} mục lục, {sum(1 for p in pages if p)} trang văn bản)")


def convert_batch(directory: str, out_path: str) -> None:
    pdfs = list_pdfs(directory)
    if not pdfs:
        sys.exit(f"LỖI: Không tìm thấy file PDF nào trong '{directory}'.")

    stems = [os.path.splitext(os.path.basename(p))[0] for p in pdfs]
    suffix = common_suffix(stems)
    first_meta = pdf_metadata(pdfs[0])
    title = suffix if len(suffix) >= 4 else first_meta["title"]

    chapters = []
    for pdf_path, stem in zip(pdfs, stems, strict=True):
        pages = [p for p in strip_repeated_lines(extract_pages(pdf_path)) if p]
        if not pages:
            print(f"CẢNH BÁO: bỏ qua '{os.path.basename(pdf_path)}' (không có văn bản, cần OCR)")
            continue
        name = _strip_series_label(stem, suffix) or stem
        name = re.sub(r"_\s+", ": ", name)
        chapters.append((name, pages))
        print(f"  + {os.path.basename(pdf_path)} ({len(pages)} trang)")

    if not chapters:
        sys.exit("LỖI: Không có file nào trích xuất được văn bản.")

    build_epub(title, first_meta["author"], chapters, render_cover(pdfs[0]), out_path)
    print(f"Đã tạo: {out_path} ({len(chapters)} chương)")


def main(argv=None) -> None:
    parser = argparse.ArgumentParser(prog="nori pdf", description=__doc__.splitlines()[0])
    parser.add_argument("input", help="file PDF, hoặc thư mục chứa PDF để gộp thành một sách")
    parser.add_argument("-o", "--out", help="EPUB kết quả; bỏ trống thì cùng tên với file PDF")
    args = parser.parse_args(argv)
    folder = os.path.isdir(args.input)
    if not folder and not (os.path.isfile(args.input) and args.input.lower().endswith(".pdf")):
        parser.error(f"{args.input} không phải file PDF hay thư mục")
    if folder and not args.out:
        parser.error("chuyển cả thư mục thì cần -o <file.epub>")
    out = args.out or os.path.splitext(args.input)[0] + ".epub"
    if os.path.lexists(out):
        parser.error(f"file đã tồn tại: {out}. Chọn tên khác bằng -o")
    (convert_batch if folder else convert_single)(args.input, out)
