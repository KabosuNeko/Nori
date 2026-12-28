"""Where a book in books/<tên>/ stands, worked out from the files that are there."""

from __future__ import annotations

import argparse
import datetime
import os
import re
from pathlib import Path

from nori.cache import LINT, PAGE, REVIEW, chapter_file, outdated, read_chapter, retire
from nori.files import FILE_ERRORS, is_recorded, read_json, sha256, write_text
from nori.markup import parse_page
from nori.model import Backend
from nori.review import high_errors, saved_errors
from nori.run import CONFIG_NAMES, open_job
from nori.translate import Job

# What no file can show, written down the moment it happens: time<TAB>name<TAB>note.
MARKS_FILE = "marks.tsv"
MARKS = {
    "approved": "chủ sách đã duyệt glossary, xưng hô và chương thử",
    "reviewed": "đã đối chiếu báo cáo QA và lint với bản gốc",
    "seen": "đã tự mở xem từng ảnh chụp trang",
}
CACHE = "source_vi_cache"
ADDRESS_FILE = "address.md"  # one table row per checked chapter: |number|speech|mistakes|
SUPPORT = ("glossary.txt", "cast.txt", "instructions.txt")


def marks(folder: Path) -> dict[str, tuple[float, str]]:
    """{name: (seconds since 1970, note)}, the latest of each."""
    path = folder / MARKS_FILE
    found = {}
    for line in path.read_text(encoding="utf-8").splitlines() if path.exists() else []:
        when, name, note = [*line.split("\t", 2), "", ""][:3]
        found[name] = (datetime.datetime.fromisoformat(when).timestamp(), note)
    return found


def mark(argv=None) -> int:
    parser = argparse.ArgumentParser(
        prog="nori mark",
        description="Ghi một mốc mà file không tự cho biết.",
        epilog="; ".join(f"{name}: {text}" for name, text in MARKS.items()),
    )
    parser.add_argument("folder", type=Path, help="books/<tên>")
    parser.add_argument("name", choices=MARKS)
    parser.add_argument("note", nargs="?", default="", help="ví dụ: chủ sách đổi 'mob' thành 'nhân vật quần chúng'")
    args = parser.parse_args(argv)
    if not args.folder.is_dir():
        parser.error(f"không có thư mục {args.folder}")
    now = datetime.datetime.now().astimezone().isoformat(timespec="milliseconds")
    with (args.folder / MARKS_FILE).open("a", encoding="utf-8") as f:
        f.write(f"{now}\t{args.name}\t{' '.join(args.note.split())}\n")
    print(f"Đã ghi mốc: {MARKS[args.name]}.")
    return 0


def open_folder(folder: Path) -> Job:
    return open_job(folder / "source.epub", Backend(), None, folder / CACHE)


def retranslate(argv=None) -> int:
    parser = argparse.ArgumentParser(
        prog="nori retranslate",
        description="Chuyển các chương được chọn cùng mọi báo cáo "
        "của chúng từ cache sang old-cache/, để lần dịch sau dịch lại. Không xóa gì.",
    )
    parser.add_argument("folder", type=Path, help="books/<tên>")
    parser.add_argument(
        "chapters", nargs="+", metavar="chương", help="số thứ tự trong spine (5 hoặc 5-7), hoặc tên file"
    )
    args = parser.parse_args(argv)
    spine = open_folder(args.folder).book.spine
    try:
        docs = [doc for text in args.chapters for doc in pick(spine, text)]
    except ValueError as e:
        parser.error(str(e))
    docs = [doc for doc in dict.fromkeys(docs) if chapter_file(args.folder / CACHE, doc, PAGE).exists()]
    target = retire(args.folder / CACHE, docs)
    if target is None:
        print("Các chương này chưa có trong cache, không có gì để chuyển.")
        return 1
    print(f"Đã chuyển {len(docs)} chương sang {os.path.relpath(target)}. Chạy lại lệnh dịch để dịch chúng.")
    if again := address_checked(args.folder) & {spine.index(doc) + 1 for doc in docs}:
        print(f"Bỏ dòng của chương {brief(sorted(again))} trong {ADDRESS_FILE}: bản dịch mới phải rà xưng hô lại.")
    return 0


def pick(spine: list, text: str) -> list[str]:
    first, _, last = text.partition("-")
    if first.isdigit() and (last or first).isdigit():
        chosen = spine[int(first) - 1 : int(last or first)] if int(first) else []
        if len(chosen) == int(last or first) - int(first) + 1:
            return chosen
    elif text in spine:
        return [text]
    raise ValueError(f"không có chương {text}; spine có {len(spine)} mục")


def text(argv=None) -> int:
    parser = argparse.ArgumentParser(
        prog="nori text",
        description="Tách chữ bản gốc ra source-txt/, mỗi mục spine một file đánh số như @ch trong cast.txt.",
    )
    parser.add_argument("folder", type=Path, help="books/<tên>")
    folder = parser.parse_args(argv).folder
    job = open_folder(folder)
    for doc in job.configs:
        content = parse_page(job.source(doc))[0].get_text("\n", strip=True)
        path = folder / "source-txt" / f"{job.number(doc):03}.txt"
        write_text(path, content + "\n")
        print(f"{path}  {doc}  {len(content.split())} từ")
    return 0


def address_checked(folder: Path) -> set[int]:
    """Numbers of the chapters that have a row in address.md."""
    path = folder / ADDRESS_FILE
    rows = path.read_text(encoding="utf-8") if path.exists() else ""
    return {int(number) for number in re.findall(r"^\|\s*(\d+)\s*\|", rows, re.MULTILINE)}


def status(argv=None) -> int:
    parser = argparse.ArgumentParser(prog="nori status", description=__doc__)
    parser.add_argument("folder", type=Path, help="books/<tên>")
    folder = parser.parse_args(argv).folder
    try:
        job = open_folder(folder)
    except FILE_ERRORS as e:
        source = folder / "source.epub"
        step = f"uv run nori repair {source}" if source.exists() else f"chép sách thành {source}"
        raise ValueError(f"{e}\nBước kế: {step}") from e
    print(f"{job.book.title or folder.name}: nguồn {job.src}, {len(job.book.spine)} mục, {len(job.configs)} mục có chữ")
    steps = [original_step(folder)]
    # Many Vietnamese books say "en", so files decide, not the language.
    if any((folder / name).exists() for name in (CACHE, "translated.epub", "context.md", *SUPPORT)):
        steps += translation_steps(folder, job)
    if (folder / "work").is_dir() or (len(steps) == 1 and job.src == "vi"):
        steps += format_steps(folder)
    if len(steps) == 1:
        steps.append(
            (
                "bắt đầu làm",
                "chưa có file nào cho biết là dịch hay chỉ format",
                "dịch thì bước 2-3 của skill translate-epub; chỉ format thì bước 2 của skill format-epub",
            )
        )
    todo = None
    for name, problem, following in steps:
        print(f"  [{' ' if problem else 'x'}] {name}" + (f": {problem}" if problem else ""))
        if problem and not todo:
            todo = following
    print(f"Bước kế: {todo or 'không còn bước nào máy biết; làm mục Xong của skill'}")
    return 0


Step = tuple[str, str, str]  # (name, what is missing or '', what to do about it)


def original_step(folder: Path) -> Step:
    recorded = folder / "source.sha256"
    name = "bản gốc nguyên vẹn"
    if not recorded.exists():
        return name, "chưa có source.sha256", f"ghi sha256sum của file nguồn và source.epub vào {recorded}"
    if not is_recorded(folder / "source.epub", recorded):
        return name, "source.epub khác mã đã ghi", "dừng và báo: bản gốc đã bị đổi"
    return name, "", ""


def translation_steps(folder: Path, job: Job) -> list[Step]:
    done = marks(folder)
    cached = {
        doc: chapter_file(job.cache_dir, doc, PAGE).stat().st_mtime
        for doc in job.configs
        if read_chapter(job.cache_dir, doc) is not None
    }
    missing_files = [name for name in ("context.md", *SUPPORT) if not (folder / name).exists()]
    approved, note = done.get("approved", (0, ""))
    edited = [
        name for name in SUPPORT if approved and (folder / name).exists() and (folder / name).stat().st_mtime > approved
    ]
    missing = [job.number(doc) for doc in job.configs if doc not in cached]

    errors = {doc: saved_errors(job.cache_dir, doc) for doc in cached}
    unreviewed = [job.number(doc) for doc, found in errors.items() if found is None]
    count = sum(len(high_errors(found or [])) for found in errors.values())
    lint = sum((read_json(chapter_file(job.cache_dir, doc, LINT)) or {}).get("high", 0) for doc in cached)
    unread = sorted({job.number(doc) for doc in cached} - address_checked(folder))
    newest_report = max(
        (path.stat().st_mtime for doc in cached if (path := chapter_file(job.cache_dir, doc, REVIEW)).exists()),
        default=0,
    )
    checked = done.get("reviewed", (0, ""))[0]
    result = folder / "translated.epub"
    stale = result.exists() and max(cached.values(), default=0) > result.stat().st_mtime

    print_cache(job)
    return [
        (
            "hiểu truyện, soạn file hỗ trợ",
            f"thiếu {', '.join(missing_files)}" if missing_files else "",
            "bước 2-3 của skill translate-epub",
        ),
        ("dịch thử một chương", "" if cached else "cache chưa có chương nào", "bước 4: dịch thử"),
        (
            "chủ sách duyệt" + (f" ({note})" if note else ""),
            f"{', '.join(edited)} sửa sau khi duyệt" if edited else "" if approved else "chưa có mốc approved",
            f"bước 5: hỏi lần một; được duyệt thì chạy: uv run nori mark {folder} approved",
        ),
        (
            "dịch cả cuốn",
            f"còn {len(missing)} chương: {brief(missing)}" if missing else "",
            "bước 6: chạy lại lệnh dịch",
        ),
        (
            "QA từng chương",
            f"chưa QA chương {brief(unreviewed)}" if unreviewed else "" if cached else "chưa có chương nào",
            "chạy lại lệnh dịch để QA bổ sung",
        ),
        (
            "rà xưng hô từng lời thoại",
            f"{ADDRESS_FILE} chưa có chương {brief(unread)}" if unread else "" if cached else "chưa có chương nào",
            f"bước 7, mục rà xưng hô: uv run nori dialogue {folder} <số chương>",
        ),
        (
            f"đối chiếu báo cáo ({count} QA HIGH, {lint} lint HIGH)",
            ""
            if checked > newest_report and not missing
            else "báo cáo mới hơn mốc reviewed"
            if checked
            else "chưa có mốc reviewed",
            f"bước 7; xong thì chạy: uv run nori mark {folder} reviewed",
        ),
        (
            "translated.epub mới nhất",
            "chưa có" if not result.exists() else "cache mới hơn file này" if stale else "",
            "chạy lại lệnh dịch ở bước 6 để dựng lại từ cache",
        ),
        (
            "format",
            "" if folder.with_name(folder.name + "-format").is_dir() else f"chưa có {folder.name}-format/",
            "bước 8",
        ),
    ]


def format_steps(folder: Path) -> list[Step]:
    work, result = folder / "work", folder / "formatted.epub"
    checked = read_json(folder / "check.json") or {}
    if not work.is_dir():
        return [("giải nén ra work/", "chưa có", "bước 2 của skill format-epub")]
    newest = max((path.stat().st_mtime for path in work.rglob("*") if path.is_file()), default=0)
    if not result.exists() or checked.get("formatted_sha256") != sha256(result.read_bytes()):
        problem = "chưa chạy, hoặc formatted.epub đã đổi từ lần kiểm tra cuối"
    elif newest > result.stat().st_mtime:
        problem = "work/ sửa sau lần kiểm tra cuối"
    else:
        problem = "; ".join(
            f"{name}: {found}" for name, found in checked["results"].items() if not found.startswith("ĐẠT")
        )
    seen = marks(folder).get("seen", (0, ""))[0] > (result.stat().st_mtime if result.exists() else 0)
    return [
        (
            "đóng gói và kiểm tra",
            problem,
            f"sửa work/ rồi chạy: uv run nori pack {folder} <trang>. Chỉ còn lệch chữ ở chỗ skill cho phép thì đi tiếp",
        ),
        (
            "xem ảnh chụp trang",
            "" if seen else "chưa có mốc seen cho bản này",
            f"mở từng ảnh trong {folder}/screenshots/, rồi chạy: uv run nori mark {folder} seen",
        ),
    ]


def brief(numbers: list) -> str:
    return ", ".join(map(str, numbers[:12])) + (f" và {len(numbers) - 12} chương nữa" if len(numbers) > 12 else "")


def print_cache(job: Job) -> None:
    """Chapters made with another glossary, cast or prompt. The model is left out: it is a choice of the run."""
    changed, unknown = outdated(
        job.cache_dir,
        {
            doc: {
                name: value for name, value in config.items() if name not in ("provider", "model", "hint_once", "src")
            }
            for doc, config in job.configs.items()
        },
    )
    for doc, names in changed.items():
        print(f"  cũ: chương {job.number(doc)}, đổi {', '.join(CONFIG_NAMES.get(n, n) for n in names)}")
    if unknown:
        print(f"  không rõ cấu hình (cache cũ): chương {brief([job.number(doc) for doc in unknown])}")
    if changed or unknown:
        print(f"  Muốn dịch lại chương nào: uv run nori retranslate {job.cache_dir.parent} <số chương>")
