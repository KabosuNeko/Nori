"""Đóng gói work/ thành formatted.epub rồi chạy trọn vòng kiểm tra trên chính file đó."""

from __future__ import annotations

import argparse
import os
import shutil
import subprocess
import tempfile
import xml.etree.ElementTree as ET
import zipfile
from pathlib import Path

from bs4 import BeautifulSoup

from nori import compare
from nori.__main__ import call
from nori.epub import HTML_ENDINGS, read_epub
from nori.files import is_recorded, refuse_overwrite, sha256, write_json
from nori.markup import is_scene_break
from nori.punctuation import fix_page

ROOT = Path(__file__).resolve().parents[1]
SCREEN = "536,724"  # half of the Poke 6 screen, same ratio


def pack(work: Path, out: Path) -> None:
    files = sorted(p for p in work.rglob("*") if p.is_file() and p.name != "mimetype")
    with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED) as z:
        z.writestr("mimetype", "application/epub+zip", compress_type=zipfile.ZIP_STORED)
        for path in files:
            z.write(path, path.relative_to(work).as_posix())


def shoot(book: Path, page: str, out: Path) -> bool:
    name, _, skip = page.partition("@")
    source = book / name
    if not source.is_file():
        print(f"  không có trang {name}")
        return False
    if skip:
        text = source.read_text(encoding="utf-8")
        hide = f"<style>body > :nth-child(-n+{int(skip)}) {{ display: none; }}</style></head>"
        source = source.with_name("_shot_" + source.name)
        source.write_text(text.replace("</head>", hide, 1), encoding="utf-8")
    with tempfile.TemporaryDirectory() as profile:
        subprocess.run(
            [
                "firefox",
                "--headless",
                "--no-remote",
                "--profile",
                profile,
                f"--window-size={SCREEN}",
                "--screenshot",
                str(out),
                source.as_uri(),
            ],
            capture_output=True,
            timeout=120,
        )
    if out.is_file() and shutil.which("magick"):
        subprocess.run(["magick", str(out), "-colorspace", "Gray", str(out)], check=True)
    return out.is_file()


def compared(before: Path, after: Path, *options) -> str:
    return "LỆCH, đọc từng chỗ ở trên" if call(compare.main, [str(before), str(after), *options]) else "ĐẠT"


def normalized_source(before: Path, out: Path) -> None:
    """The source book after punctuation alone: the only punctuation changes allowed."""
    with zipfile.ZipFile(before) as source, zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED) as z:
        for name in source.namelist():
            data = source.read(name)
            if name.lower().endswith(HTML_ENDINGS):
                data = fix_page(compare.decode_loosely(data))[0].encode("utf-8")
            z.writestr(name, data)


def layout_problems(path: Path) -> list:
    """Layout rules a script can count; the rest needs eyes."""
    book = read_epub(path)
    pages = {
        n: BeautifulSoup(book["entries"][n], "html.parser") for n in book["entries"] if n.lower().endswith(HTML_ENDINGS)
    }
    toc = " ".join(" ".join(nav.get_text().split()) for soup in pages.values() for nav in soup.find_all("nav"))
    problems = []
    for name in book["spine"]:
        soup = pages.get(name)
        if soup is None or soup.find("nav"):
            continue
        paragraphs = soup.find_all("p")
        breaks = sum(is_scene_break(p) and "br" not in p.get_attribute_list("class") for p in paragraphs)
        empty = sum(not p.get_text(strip=True) and not p.find(["img", "svg", "hr"]) for p in paragraphs)
        if breaks:
            problems.append(f"{name}: ngắt cảnh chưa có class br: {breaks}")
        if empty:
            problems.append(f"{name}: đoạn trống: {empty}")
        for heading in soup.find_all(["h1", "h2"]):
            title = " ".join(heading.get_text().split())
            if title and title not in toc:
                problems.append(f"{name}: tiêu đề không có trong mục lục: {title}")
    return problems


def touches_right_edge(shot: Path) -> bool:
    """Ink in the last 4 px, inside the page margin: overflow, or a full-width picture."""
    if not shutil.which("magick"):
        return False
    crop = subprocess.run(
        ["magick", str(shot), "-gravity", "East", "-crop", "4x0+0+0", "+repage", "-format", "%[fx:minima]", "info:"],
        capture_output=True,
        text=True,
        check=True,
    )
    return float(crop.stdout) < 0.5


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(prog="nori pack", description=__doc__)
    parser.add_argument("folder", type=Path, help="books/<tên>, có source.epub, source.sha256 và work/")
    parser.add_argument(
        "pages",
        nargs="*",
        metavar="trang",
        help="trang cần chụp, tính từ work/, ví dụ OEBPS/ch003.xhtml; "
        "thêm @40 để bỏ qua 40 phần tử đầu và chụp giữa hoặc cuối chương",
    )
    parser.add_argument(
        "--punctuation-fixed",
        action="store_true",
        help="work/ đã qua lệnh punctuation: so chữ bỏ qua "
        "dấu câu, rồi so chính xác với bản gốc sau khi chỉ chạy punctuation",
    )
    parser.add_argument(
        "--accept-layout",
        action="store_true",
        help="đã xem và giải thích được mọi chỗ bố cục được liệt kê ở lần chạy trước",
    )
    args = parser.parse_intermixed_args(argv)  # flags may stand before the pages
    folder, pages = args.folder.resolve(), args.pages
    before, after, shots = folder / "source.epub", folder / "formatted.epub", folder / "screenshots"
    if not (folder / "work").is_dir() or not before.is_file():
        parser.error(f"{args.folder} cần có source.epub và thư mục work/")
    refuse_overwrite(after, before)
    pack(folder / "work", after)
    # Old screenshots would show a package that no longer exists.
    shutil.rmtree(shots, ignore_errors=True)
    shots.mkdir()
    status = {}

    if args.punctuation_fixed:
        status["So chữ và ảnh (bỏ qua dấu câu)"] = compared(before, after, "--ignore-punctuation")
        # That mode cannot see a flipped quote or lost spacing, so compare exactly
        # with the source as the tool alone would have left it.
        print("\nSO DẤU CÂU CHÍNH XÁC")
        with tempfile.TemporaryDirectory() as tmp:
            expected = Path(tmp, "source-normalized.epub")
            normalized_source(before, expected)
            status["So dấu câu chính xác"] = compared(expected, after)
    else:
        status["So chữ và ảnh"] = compared(before, after)

    try:
        layout = layout_problems(after)
    except (ValueError, ET.ParseError) as e:
        layout = [f"không đọc được formatted.epub: {e}"]
    print("\n".join(layout))
    status["Bố cục"] = (
        "ĐẠT"
        if not layout
        else f"ĐẠT, {len(layout)} chỗ đã giải thích"
        if args.accept_layout
        else f"CẦN SỬA, hoặc giải thích được rồi thêm --accept-layout, {len(layout)} chỗ ở trên"
    )

    if shutil.which("epubcheck"):
        check = subprocess.run(["epubcheck", str(after)], capture_output=True, text=True)
        lines = (check.stdout + check.stderr).splitlines()
        problems = [ln for ln in lines if ln.startswith(("FATAL", "ERROR", "WARNING"))]
        print("\n".join(problems[:30]))
        clean = check.returncode == 0 and not problems
        status["EPUBCheck"] = "ĐẠT 0/0" if clean else f"CHƯA ĐẠT, {len(problems)} lỗi hoặc cảnh báo"
    else:
        status["EPUBCheck"] = "CHƯA CHẠY, không có lệnh epubcheck"

    recorded = folder / "source.sha256"
    if not recorded.is_file():
        status["Bản gốc không đổi"] = "CHƯA KIỂM TRA, thiếu source.sha256"
    elif is_recorded(before, recorded):
        names = [line[66:] for line in recorded.read_text(encoding="utf-8").splitlines()]
        moved = [name for name in names if not (ROOT / name).exists() and not (folder / name).exists()]
        status["Bản gốc không đổi"] = "ĐẠT" + (f", đã dời đi: {', '.join(moved)}" if moved else "")
    else:
        status["Bản gốc không đổi"] = "CHƯA ĐẠT, source.epub khác mã đã ghi"

    if pages and shutil.which("firefox"):
        with tempfile.TemporaryDirectory(dir=folder) as tmp:
            with zipfile.ZipFile(after) as z:
                z.extractall(tmp)
            done = [
                shoot(Path(tmp), page, shots / f"{i:02}-{Path(page).name.replace('@', '-')}.png")
                for i, page in enumerate(pages, 1)
            ]
        status["Chụp trang"] = "ĐẠT" if all(done) else "CHƯA ĐẠT"
    else:
        status["Chụp trang"] = "CHƯA CHỤP"

    # `status` reads this, so an edit made after the last check shows up.
    write_json(folder / "check.json", {"formatted_sha256": sha256(after.read_bytes()), "results": status})
    print("\nTỔNG KẾT")
    for label, result in status.items():
        print(f"  {label}: {result}")
    for path in sorted(shots.iterdir()):
        warning = " (CÓ THỂ TRÀN LỀ PHẢI)" if touches_right_edge(path) else ""
        print(f"  phải tự mở xem: {os.path.relpath(path, ROOT)}{warning}")
    return 0 if all(v.startswith("ĐẠT") for v in status.values()) else 1
