"""Đóng gói work/ thành sau.epub rồi chạy trọn vòng kiểm tra trên chính file đó.

    python -m nori pack books/<ten> [--punctuation-fixed] [trang ...]

trang là đường dẫn trong work/, ví dụ OEBPS/ch003.xhtml. Thêm @N để bỏ qua N phần
tử đầu của body và chụp đoạn giữa hoặc cuối chương: OEBPS/ch003.xhtml@40.
--punctuation-fixed: sách đã qua punctuation, so chữ bỏ qua kiểu dấu câu, rồi so
chính xác với bản gốc sau khi chỉ chạy punctuation.
"""
import os
import shutil
import subprocess
import sys
import tempfile
import zipfile
from pathlib import Path

from bs4 import BeautifulSoup

from nori.compare import _markup
from nori.epub import read_epub
from nori.files import refuse_overwrite
from nori.markup import _is_scene_break_block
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
        print(f"  không có trang {name}", flush=True)
        return False
    if skip:
        text = source.read_text(encoding="utf-8")
        hide = f"<style>body > :nth-child(-n+{int(skip)}) {{ display: none; }}</style></head>"
        source = source.with_name("_chup_" + source.name)
        source.write_text(text.replace("</head>", hide, 1), encoding="utf-8")
    with tempfile.TemporaryDirectory() as profile:
        subprocess.run(["firefox", "--headless", "--no-remote", "--profile", profile, f"--window-size={SCREEN}",
                        "--screenshot", str(out), source.as_uri()], capture_output=True, timeout=120)
    if out.is_file() and shutil.which("magick"):
        subprocess.run(["magick", str(out), "-colorspace", "Gray", str(out)], check=True)
    return out.is_file()


def compare(before: Path, after: Path, *options) -> str:
    run = subprocess.run([sys.executable, "-m", "nori", "compare", str(before), str(after), *options], cwd=ROOT)
    return "ĐẠT" if run.returncode == 0 else "LỆCH, đọc từng chỗ ở trên"


def normalized_source(before: Path, out: Path) -> None:
    """The source book after punctuation alone: the only punctuation changes allowed."""
    with zipfile.ZipFile(before) as source, zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED) as z:
        for name in source.namelist():
            data = source.read(name)
            if name.lower().endswith((".xhtml", ".html", ".htm")):
                data = fix_page(_markup(data))[0].encode("utf-8")
            z.writestr(name, data)


def layout_problems(path: Path) -> list:
    """Layout rules a script can count; the rest needs eyes."""
    book = read_epub(str(path))
    pages = {n: BeautifulSoup(book["entries"][n], "html.parser") for n in book["entries"]
             if n.lower().endswith((".xhtml", ".html", ".htm"))}
    toc = " ".join(" ".join(nav.get_text().split()) for soup in pages.values() for nav in soup.find_all("nav"))
    problems = []
    for name in book["spine"]:
        soup = pages.get(name)
        if soup is None or soup.find("nav"):
            continue
        paragraphs = soup.find_all("p")
        breaks = sum(_is_scene_break_block(p) and "br" not in p.get("class", []) for p in paragraphs)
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
    crop = subprocess.run(["magick", str(shot), "-gravity", "East", "-crop", "4x0+0+0", "+repage",
                           "-format", "%[fx:minima]", "info:"], capture_output=True, text=True, check=True)
    return float(crop.stdout) < 0.5


def main(argv=None) -> int:
    argv = sys.argv[1:] if argv is None else argv
    folder, pages = Path(argv[0]).resolve(), argv[1:]
    punctuation = "--punctuation-fixed" in pages
    pages = [p for p in pages if not p.startswith("--")]
    before, after, shots = folder / "goc.epub", folder / "sau.epub", folder / "anh"
    try:
        refuse_overwrite(str(after), str(before))
    except ValueError as e:
        sys.exit(f"LỖI: {e}")
    pack(folder / "work", after)
    # Old screenshots would show a package that no longer exists.
    shutil.rmtree(shots, ignore_errors=True)
    shots.mkdir()
    status = {}

    if punctuation:
        status["So chữ và ảnh (bỏ qua dấu câu)"] = compare(before, after, "--ignore-punctuation")
        # That mode cannot see a flipped quote or lost spacing, so compare exactly
        # with the source as the tool alone would have left it.
        print("\nSO DẤU CÂU CHÍNH XÁC", flush=True)
        with tempfile.TemporaryDirectory() as tmp:
            expected = Path(tmp, "goc-da-chuan.epub")
            normalized_source(before, expected)
            status["So dấu câu chính xác"] = compare(expected, after)
    else:
        status["So chữ và ảnh"] = compare(before, after)

    layout = layout_problems(after)
    print("\n".join(layout), flush=True)
    status["Bố cục"] = "ĐẠT" if not layout else f"CẦN SỬA hoặc giải thích, {len(layout)} chỗ ở trên"

    if shutil.which("epubcheck"):
        check = subprocess.run(["epubcheck", str(after)], capture_output=True, text=True)
        lines = (check.stdout + check.stderr).splitlines()
        problems = [ln for ln in lines if ln.startswith(("FATAL", "ERROR", "WARNING"))]
        print("\n".join(problems[:30]), flush=True)
        clean = check.returncode == 0 and not problems
        status["EPUBCheck"] = "ĐẠT 0/0" if clean else f"CHƯA ĐẠT, {len(problems)} lỗi hoặc cảnh báo"
    else:
        status["EPUBCheck"] = "CHƯA CHẠY, không có lệnh epubcheck"

    recorded = folder / "goc.sha256"
    if recorded.is_file():
        same = subprocess.run(["sha256sum", "--quiet", "-c", str(recorded)], cwd=ROOT).returncode == 0
        status["Bản gốc không đổi"] = "ĐẠT" if same else "CHƯA ĐẠT"
    else:
        status["Bản gốc không đổi"] = "CHƯA KIỂM TRA, thiếu goc.sha256"

    if pages and shutil.which("firefox"):
        with tempfile.TemporaryDirectory(dir=folder) as tmp:
            with zipfile.ZipFile(after) as z:
                z.extractall(tmp)
            done = [shoot(Path(tmp), page, shots / f"{i:02}-{Path(page).name.replace('@', '-')}.png")
                    for i, page in enumerate(pages, 1)]
        status["Chụp trang"] = "ĐẠT" if all(done) else "CHƯA ĐẠT"
    else:
        status["Chụp trang"] = "CHƯA CHỤP"

    print("\nTỔNG KẾT")
    for label, result in status.items():
        print(f"  {label}: {result}")
    for path in sorted(shots.iterdir()):
        warning = " (CÓ THỂ TRÀN LỀ PHẢI)" if touches_right_edge(path) else ""
        print(f"  phải tự mở xem: {os.path.relpath(path, ROOT)}{warning}")
    return 0 if all(v.startswith("ĐẠT") for v in status.values()) else 1
