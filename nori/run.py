"""Translate, lint or dry-run a whole book."""

from __future__ import annotations

import argparse
import datetime
import io
import sys
import tempfile
import time
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path

from nori import model
from nori.cache import outdated, read_chapter
from nori.check import high, lint_book
from nori.epub import normalize_encoding, read_epub, write_epub
from nori.files import FILE_ERRORS, refuse_overwrite, sha256, write_json
from nori.localize import localize_book
from nori.markup import normalize_inline_styles, parse_page, restore_svg_case
from nori.model import PROVIDERS, STOP, Backend, BackendError, BackendUnusable
from nori.review import review_chapter
from nori.support import load_support
from nori.translate import LANGS, PROMPT_VERSION, Job, chapter_config, prepare, system_prompt, translate_chapter

SHOWN = 8  # lint findings printed per chapter
CONFIG_NAMES = {
    "source": "trang nguồn",
    "instructions": "instructions",
    "prompt": "prompt của công cụ",
    "hint_once": "--hint-once-per-chunk",
    "src": "ngôn ngữ nguồn",
}


def main(argv=None) -> int:
    p = argparse.ArgumentParser(
        prog="nori translate",
        description="Dịch một EPUB sang tiếng Việt. Chạy lại lệnh cũ "
        "chỉ dịch chương còn thiếu. glossary.txt, cast.txt, instructions.txt để cạnh sách thì tự nạp.",
    )
    p.add_argument("input", nargs="?", type=Path, help="sách .epub")
    p.add_argument("--out", type=Path, help="file kết quả (mặc định: <sách>_vi.epub)")
    p.add_argument("--cache-dir", type=Path, help="mặc định: <sách>_vi_cache")
    p.add_argument("--parallel", type=int, default=1, metavar="N", help="dịch N chương cùng lúc")
    p.add_argument("--dry-run", action="store_true", help="đọc và đóng gói lại, không gọi model")
    p.add_argument(
        "--lint",
        action="store_true",
        help="soi các chương đã dịch, không gọi model; mã 1 nếu có HIGH hoặc thiếu chương",
    )
    p.add_argument("--text", help="dịch một câu rồi thoát, để thử backend")
    p.add_argument("--no-qa", action="store_true", help="không nhờ model soi lại từng chương")
    p.add_argument("--provider", default=model.DEFAULT_PROVIDER, choices=PROVIDERS)
    p.add_argument("--model", default="", help="mặc định theo provider")
    p.add_argument("--no-or-lock", action="store_true", help="cho OpenRouter tự chọn máy chủ")
    p.add_argument(
        "--hint-once-per-chunk",
        action="store_true",
        help="nhắc xưng hô một lần mỗi đoạn gửi, thay vì trước từng lời thoại (rẻ hơn)",
    )
    p.add_argument("--src", help="ngôn ngữ nguồn, khi sách ghi sai: " + ", ".join(LANGS))
    args = p.parse_args(argv)
    STOP.clear()
    # A log file must show progress while the run is going, with errors in their place.
    for stream in (sys.stdout, sys.stderr):
        if isinstance(stream, io.TextIOWrapper):
            stream.reconfigure(line_buffering=True)
    backend = Backend(args.provider, args.model, pin_host=not args.no_or_lock)

    if args.text:
        try:
            print(model.ask(backend, system_prompt(args.src or "en", "", "", json_mode=False), args.text))
            return 0
        except BackendError as e:
            print(f"LỖI: {e}", file=sys.stderr)
            return 1
    if not args.input:
        p.error("cần một file .epub, hoặc --text")

    out = args.out or args.input.with_name(args.input.stem + "_vi.epub")
    cache_dir = args.cache_dir or args.input.with_name(args.input.stem + "_vi_cache")
    try:
        job = open_job(args.input, backend, args.src, cache_dir, args.hint_once_per_chunk)
        refuse_overwrite(out, args.input, *job.support.files)
        for folder in (out.absolute().parent, cache_dir) if not args.lint else ():
            folder.mkdir(parents=True, exist_ok=True)
            tempfile.TemporaryFile(dir=folder).close()  # raises now rather than after paying
    except FILE_ERRORS as e:
        hint = f"\nXem chi tiết: uv run nori repair {args.input}" if "EPUB" in str(e) else ""
        raise ValueError(f"{args.input}: {e}\nChưa gọi model.{hint}") from e
    if job.support.files:
        print("Nạp: " + ", ".join(path.name for path in job.support.files))
    if args.lint:
        return lint(job)
    if args.dry_run:
        return dry_run(job, out)
    return translate_book(job, args.input, out, args.parallel, ask_model=not args.no_qa)


def open_job(path: Path, backend: Backend, src: str | None, cache_dir: Path, hint_once: bool = False) -> Job:
    """Read everything and prove that the book can be written again, before any request is paid for."""
    book = read_epub(path)
    pages = {doc: book["entries"][doc] for doc in book["spine"] if doc in book["entries"]}
    normalize_encoding(book)
    with tempfile.TemporaryDirectory() as tmp:
        write_epub(book, Path(tmp, "check.epub"), {})
    normalize_inline_styles(book)
    job = Job(book, backend, src or book["lang"] or "en", load_support(path), cache_dir, hint_once)
    for doc, source in pages.items():
        if parse_page(job.source(doc), job.src)[1]:
            job.configs[doc] = chapter_config(job, doc, source)
    return job


def print_outdated(job: Job) -> None:
    changed, unknown = outdated(job.cache_dir, job.configs)
    if changed:
        print(f"[cache] {len(changed)} chương dịch bằng cấu hình khác, vẫn dùng lại:")
        for doc, names in changed.items():
            print(f"  {job.number(doc)} {doc}: đổi {', '.join(CONFIG_NAMES.get(n, n) for n in names)}")
    if unknown:
        print(
            f"[cache] {len(unknown)} chương không rõ cấu hình (cache cũ), vẫn dùng lại: "
            + ", ".join(str(job.number(doc)) for doc in unknown)
        )


def lint(job: Job) -> int:
    results = lint_book(job.book, job.cache_dir, job.src, job.support.glossary)
    total = 0
    for doc, findings in results.items():
        serious = high(findings)
        total += len(serious)
        print(f"{job.number(doc)} {doc}: {len(serious)} HIGH, {len(findings) - len(serious)} LOW")
        for finding in sorted(findings, key=lambda f: f.severity)[:SHOWN]:
            print(f"  [{finding.severity} {finding.type}] {finding.detail}")
        if len(findings) > SHOWN:
            print(f"  ... và {len(findings) - SHOWN} chỗ nữa, xem file .lint.json")
    missing = [doc for doc in job.configs if doc not in results]
    print(f"Đã soi {len(results)} chương: {total} HIGH.")
    if missing:
        print(f"THIẾU {len(missing)} chương chưa có trong {job.cache_dir}: {', '.join(missing)}")
    return 1 if total or missing else 0


def dry_run(job: Job, out: Path) -> int:
    print(f"{job.book['title']}: {len(job.book['spine'])} mục, {len(job.configs)} mục có chữ, nguồn {job.src}")
    for doc in job.configs:
        chunks = prepare(job, doc)[1]
        print(f"  {job.number(doc)} {doc}: {sum(len(c.blocks) for c in chunks)} khối, {len(chunks)} lượt gọi")
    write_epub(job.book, out, {})
    print(f"Đọc và đóng gói được. Đã ghi {out}, chưa dịch.")
    return 0


def translate_book(job: Job, source: Path, out: Path, parallel: int, ask_model: bool) -> int:
    if not job.configs:
        print("LỖI: không có chương nào có chữ để dịch, sách chỉ có ảnh?", file=sys.stderr)
        return 1
    print(f"Dịch {source}: {len(job.configs)} chương có chữ, model {job.backend.model}")
    if job.backend.provider == "deepseek" and model.is_deepseek_peak():
        print(
            "[giá] DeepSeek đang giờ cao điểm, đắt gấp đôi: "
            "08:00-11:00 và 13:00-17:00 giờ Việt Nam, thứ Hai tới thứ Sáu."
        )
    print_outdated(job)

    def one(doc: str) -> str | None:
        started, label = time.time(), f"  [{job.number(doc)}/{len(job.book['spine'])}] {doc}"
        try:
            html = translate_chapter(job, doc)
        except BackendError as e:
            if not STOP.is_set():
                print(f"{label}: LỖI, {e}", file=sys.stderr)
            if isinstance(e, BackendUnusable):
                STOP.set()
            return None
        if html is None:  # job.configs lists only pages with text
            return None
        notes = []
        try:
            html, notes = review_chapter(job, doc, html, ask_model)
        except BackendError as e:  # the chapter itself is translated and saved, perhaps already repaired
            print(f"{label}: chưa QA được, {e}", file=sys.stderr)
            html = read_chapter(job.cache_dir, doc)
        print(f"{label}: xong ({time.time() - started:.0f}s)" + "".join(f", {note}" for note in notes))
        return html

    pages = {}
    with ThreadPoolExecutor(max_workers=max(1, parallel)) as pool:
        waiting = {pool.submit(one, doc): doc for doc in job.configs}
        try:
            for done in as_completed(waiting):
                if (html := done.result()) is not None:
                    pages[waiting[done]] = restore_svg_case(html, job.source(waiting[done]))
        except BaseException:
            STOP.set()
            pool.shutdown(cancel_futures=True)
            raise

    localize_book(job.book, pages)
    write_epub(job.book, out, {doc: html.encode("utf-8") for doc, html in pages.items()})
    write_json(
        job.cache_dir / "manifest.json",
        {
            "created": datetime.datetime.now(datetime.UTC).isoformat(timespec="seconds"),
            "input": source.name,
            "input_sha256": sha256(source.read_bytes()),
            "output": out.name,
            "src": job.src,
            "provider": job.backend.provider,
            "model": job.backend.model,
            "prompt": PROMPT_VERSION,
            "chapters": len(job.configs),
            "translated": len(pages),
            "usage": dict(model.USAGE),
        },
    )
    print(f"Đã dịch {len(pages)}/{len(job.configs)} chương. Đã ghi {out}.")
    if model.usage_summary():
        print(model.usage_summary())
    failed = [doc for doc in job.configs if doc not in pages]
    if failed:
        print(
            f"LỖI: {len(failed)} chương chưa dịch, chạy lại lệnh này để dịch tiếp: {', '.join(failed)}", file=sys.stderr
        )
        return 1
    return 0
