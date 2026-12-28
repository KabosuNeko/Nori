"""Translate, lint or dry-run a whole book."""
from __future__ import annotations

import argparse
import datetime
import os
import sys
import tempfile
import threading
import time
import xml.etree.ElementTree as ET
import zipfile
from concurrent.futures import ThreadPoolExecutor, as_completed

from bs4 import BeautifulSoup

from nori import model as llm
from nori.cache import chapter_config, print_stale, PROMPT_VERSION, stale_chapters
from nori.check import lint_book, lint_high
from nori.epub import normalize_encoding, read_epub, write_epub
from nori.files import _read_clean, _sha256_file, _write_json, refuse_overwrite
from nori.localize import localize_meta, normalize_vertical_layout, set_epub_lang
from nori.markup import _parse_chapter_blocks, build_chunks, iter_blocks, normalize_inline_styles, restore_svg_case
from nori.model import (
    BackendRequest, BackendUnusable, DEFAULT_DEEPSEEK_MODEL, DEFAULT_OPENROUTER_MODEL, DEFAULT_PROVIDER,
    is_deepseek_peak, OPENROUTER_LOCK, PROVIDERS, ServerError, STOP, USAGE, usage_summary,
)
from nori.review import review_chapter
from nori.support import cast_dynamic_for_chapter, cast_for_chapter, load_sidecars, parse_cast, SIDECAR_KINDS
from nori.translate import lang_name, system_prompt, translate_document


def build_run_manifest(args, src: str, dst: str, input_path: str, out_path: str,
                       documents: int, total: int) -> dict:
    """Provenance for one run, without secrets/endpoints. Stored next to cache."""
    usage = {key: USAGE[key] for key in
             ("requests", "input", "cached", "output", "cost")}
    return {
        "version": 1,
        "created": datetime.datetime.now(datetime.timezone.utc).isoformat(timespec="seconds"),
        "input": os.path.basename(input_path),
        "input_sha256": _sha256_file(input_path),
        "output": os.path.basename(out_path),
        "src": src,
        "dst": dst,
        "provider": getattr(args, "provider", DEFAULT_PROVIDER),
        "model": getattr(args, "model", ""),
        "prompt_version": PROMPT_VERSION,
        "documents": {"spine": total, "translated_or_cached": documents},
        "qa": {
            "enabled": bool(getattr(args, "qa_chapter", True)),
            "model": getattr(args, "qa_model", None) or getattr(args, "model", ""),
        },
        "usage": usage,
    }


# Measured settings, not options: see docs/providers.md before changing one.
FIXED = {"dst": "vi", "temperature": 0.38, "max_tokens": 12000, "timeout": 600, "retries": 3, "chunk_size": 16000,
         "openrouter_delay": 1, "deepseek_delay": 0, "qa_model": None, "no_cache": False,
         "glossary": None, "cast": None, "instructions": None}


def main(argv=None):
    p = argparse.ArgumentParser(prog="nori translate", description="Translate an EPUB novel with an LLM backend.")
    p.add_argument("input", nargs="?", help="input .epub file")
    p.add_argument("--text", help="translate a single string to stdout and exit")
    p.add_argument("--src", default=None, help="source language code (default: from EPUB metadata, or 'en')")
    p.add_argument("--model", default=None, help=f"model name (default: {DEFAULT_OPENROUTER_MODEL} for openrouter, {DEFAULT_DEEPSEEK_MODEL} for deepseek)")
    p.add_argument("--provider", default=DEFAULT_PROVIDER, choices=PROVIDERS,
                   help="backend: openrouter (default), deepseek (official API); keys from .env")
    p.add_argument("--out", default=None, help="output EPUB path (default: <input_stem>_<dst>.epub)")
    p.add_argument("--parallel", type=int, default=1,
                   help="translate at most N chapters concurrently (default: 1; each chapter has its own cache file so threads never collide)")
    p.add_argument("--no-or-lock", action="store_true",
                   help="disable the OpenRouter endpoint-provider lock (allow fallback between hosts)")
    p.add_argument("--no-qa", action="store_false", dest="qa_chapter", default=True,
                   help="skip the per-chapter LLM QA review (default: after each translated chapter, the same model reviews the fresh cache file and writes <doc>.qa.json next to it)")
    p.add_argument("--hint-once-per-chunk", action="store_true", dest="hint_once_per_chunk",
                   help="send the cast/address-term hint once per chunk instead of before every dialogue block (cheaper; default keeps it next to each dialogue block)")
    p.add_argument("--cache-dir", default=None, help="cache directory (default: <input_stem>_cache)")
    p.add_argument("--lint", action="store_true",
                   help="run deterministic zero-token lint on cached chapters (writes <doc>.lint.json), print a summary and exit; no API calls")
    p.add_argument("--dry-run", action="store_true", help="parse and rebuild EPUB without translating")
    p.set_defaults(**FIXED)
    args = p.parse_args(argv)
    STOP.clear()
    # A log file must show progress while the run is going, with errors in their place.
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(line_buffering=True)

    if args.model is None:
        if args.provider == "deepseek":
            args.model = DEFAULT_DEEPSEEK_MODEL
        else:
            args.model = DEFAULT_OPENROUTER_MODEL
    # DeepSeek caps an answer at 8192 tokens, which leaves less room for Vietnamese.
    args.chunk_words = 2000 if args.provider == "deepseek" else 2500

    # The provider lock is a fixed config set once before any thread starts;
    # worker threads only read this dict, so no _KEY_LOCK is needed here.
    OPENROUTER_LOCK["enabled"] = not args.no_or_lock

    if args.text:
        sys.exit(translate_text(args.text, args.src or "en", args.dst, args.model,
                                 args.temperature, args.max_tokens, args.timeout,
                                 args.glossary, args.cast,
                                 args.provider, openrouter_delay=args.openrouter_delay,
                                 deepseek_delay=args.deepseek_delay,
                                 instructions=args.instructions))

    if not args.input:
        p.error("need an input .epub (or --text)")
    if not os.path.exists(args.input):
        p.error(f"input not found: {args.input}")

    try:
        book = read_epub(args.input)
        raw_pages = {doc: book["entries"][doc] for doc in book["spine"] if doc in book["entries"]}
        normalize_encoding(book)
        with tempfile.TemporaryDirectory() as tmp:
            write_epub(book, os.path.join(tmp, "check.epub"), {})
    except (zipfile.BadZipFile, ValueError, RuntimeError, ET.ParseError) as e:
        p.error(f"không dùng được {args.input}: {e}. Xem chi tiết: python -m nori repair {args.input}")

    normalize_inline_styles(book)
    src = args.src or book.get("lang") or "en"
    dst = args.dst or "vi"
    args.src, args.dst = src, dst

    # Pick up cast/glossary/instructions sitting next to the book, so a series
    # does not need three flags retyped on every run (explicit flags win).
    load_sidecars(args)

    out = args.out or f"{os.path.splitext(args.input)[0]}_{dst}.epub"
    try:
        refuse_overwrite(out, args.input, *(getattr(args, kind) for kind in SIDECAR_KINDS))
    except ValueError as e:
        p.error(str(e))
    if not args.cache_dir and not args.no_cache:
        args.cache_dir = f"{os.path.splitext(args.input)[0]}_{dst}_cache"

    glossary_text = _read_clean(args.glossary) if args.glossary else ""

    cast_always, cast_phases, cast_povs = [], [], []
    if args.cast:
        with open(args.cast, encoding="utf-8") as f:
            cast_always, cast_phases, cast_povs = parse_cast(f.read())

    instructions_text = _read_clean(args.instructions) if args.instructions else ""

    if args.lint:
        if args.no_cache or not args.cache_dir:
            p.error("--lint needs chapter cache (do not use --no-cache)")
        results = lint_book(book, args, src, dst, glossary_text)
        missing = [doc for doc in book["spine"] if doc in book["entries"] and doc not in results
                   and _parse_chapter_blocks(book["entries"][doc].decode("utf-8", errors="replace"))[1]]
        total_high = 0
        for doc, findings in results.items():
            high = len(lint_high(findings))
            low = sum(1 for f in findings if str(f.get("severity", "")).upper() == "LOW")
            total_high += high
            print(f"LINT {doc}: {high} HIGH, {low} LOW")
            for f in findings[:8]:
                print(f"  [{f.get('severity')}/{f.get('type')}] {f.get('detail')}")
        print(f"Lint complete: {len(results)} chapter(s), {total_high} HIGH finding(s).")
        if missing:
            print(f"THIẾU {len(missing)} chương chưa dịch trong {args.cache_dir}: {', '.join(missing)}")
        if total_high or missing:
            sys.exit(1)
        return

    print(f"Book: {args.input} ({len(book['spine'])} documents), {lang_name(src)} -> {lang_name(dst)}, model {args.model}")
    if args.provider == "deepseek" and is_deepseek_peak():
        print("[note] DeepSeek is in its PEAK price window right now (tokens cost 2x). "
              "Off-peak = every other hour incl. weekends: 01:00-04:00 and 06:00-10:00 UTC "
              "Mon-Fri are peak, i.e. 08:00-11:00 and 13:00-17:00 Vietnam time.")

    if args.dry_run:
        for doc in book["spine"]:
            try:
                soup = BeautifulSoup(book["entries"][doc].decode("utf-8", errors="replace"), "html.parser")
                blocks = list(iter_blocks(soup))
                print(f"  [dry] {doc}: {len(blocks)} blocks, {len(build_chunks(blocks, args.chunk_size, args.chunk_words, soup))} chunks")
            except Exception as e:
                print(f"  [dry] {doc}: ERROR {e}")
        normalize_vertical_layout(book, args.dst)
        write_epub(book, out, {})
        print(f"Dry-run OK. Wrote {out} (untranslated, structure preserved).")
        return

    book["config"] = {}
    for i, doc in enumerate(book["spine"], 1):
        if doc not in raw_pages:
            continue
        _soup, blocks = _parse_chapter_blocks(book["entries"][doc].decode("utf-8", errors="replace"), src)
        if blocks:
            book["config"][doc] = chapter_config(
                args, raw_pages[doc], " ".join(b.get_text(" ") for b in blocks), glossary_text,
                cast_for_chapter(cast_always, cast_phases, i, cast_povs)[0], instructions_text)
    if args.cache_dir and not args.no_cache:
        print_stale(*stale_chapters(args.cache_dir, book["config"]))

    t0 = time.time()
    changed = {}
    ok_docs = 0
    total = len(book["spine"])
    print_lock = threading.Lock()

    def _translate_one(doc, i):
        tb = time.time()
        try:
            cast_text, cast_hint = cast_for_chapter(cast_always, cast_phases, i, cast_povs)
            cast_static = "\n".join(cast_always)
            dynamic_cast = cast_dynamic_for_chapter(cast_phases, cast_povs, i)
            new_html = translate_document(
                book, doc, args, glossary_text, cast_static, cast_hint,
                instructions_text,
                chapter_context=dynamic_cast)
        except Exception as e:
            with print_lock:
                if not STOP.is_set():
                    print(f"  [{i}/{total}] {doc}: FAILED ({e})", file=sys.stderr)
                if isinstance(e, BackendUnusable):
                    STOP.set()
            return doc, None
        new_html, note, err = review_chapter(book, doc, new_html, args, glossary_text,
                                                 cast_text, cast_hint, instructions_text)
        if err:
            with print_lock:
                print(f"  [{i}/{total}] {doc}: QA failed ({err})", file=sys.stderr)
        elif note:
            with print_lock:
                print(f"  [{i}/{total}] {doc}: {note} ({(time.time()-tb):.1f}s)")
        with print_lock:
            print(f"  [{i}/{total}] {doc}: done ({(time.time()-tb):.1f}s)")
        return doc, new_html

    if args.parallel > 1:
        with ThreadPoolExecutor(max_workers=args.parallel) as ex:
            futures = [ex.submit(_translate_one, doc, i)
                       for i, doc in enumerate(book["spine"], 1)]
            try:
                for fut in as_completed(futures):
                    doc, new_html = fut.result()
                    if new_html is not None:
                        changed[doc] = new_html.encode("utf-8")
                        ok_docs += 1
            except BaseException:
                STOP.set()
                ex.shutdown(cancel_futures=True)
                raise
    else:
        for i, doc in enumerate(book["spine"], 1):
            doc, new_html = _translate_one(doc, i)
            if new_html is not None:
                changed[doc] = new_html.encode("utf-8")
                ok_docs += 1
    print(f"Translated {ok_docs}/{total} documents in {(time.time()-t0)/60:.1f} min.")
    # Pages without text are never in `changed` either; only count real chapters.
    failed = [doc for doc in book["spine"] if doc not in changed and _parse_chapter_blocks(
        book["entries"].get(doc, b"").decode("utf-8", errors="replace"))[1]]

    for doc, html in changed.items():
        source = book["entries"][doc].decode("utf-8", errors="replace")
        changed[doc] = restore_svg_case(html.decode("utf-8"), source).encode("utf-8")

    try:
        set_epub_lang(book, dst)
        n_vert, _flipped = normalize_vertical_layout(book, dst)
        localize_meta(book, changed, dst)
        write_epub(book, out, changed)
        manifest_path = (os.path.join(args.cache_dir, "manifest.json")
                         if args.cache_dir and not args.no_cache
                         else os.path.splitext(out)[0] + ".manifest.json")
        try:
            _write_json(manifest_path, build_run_manifest(
                args, src, dst, args.input, out, ok_docs, total))
        except OSError as e:
            print(f"[warn] could not write run manifest {manifest_path}: {e}", file=sys.stderr)
        vert_note = f", normalized {n_vert} vertical stylesheet(s)" if (n_vert or _flipped) else ""
        print(f"Wrote {out} ({len(changed)} translated documents){vert_note}.")
        summary = usage_summary()
        if summary:
            print(summary)
    except Exception as e:
        print(f"ERROR writing output EPUB: {e}", file=sys.stderr)
        sys.exit(1)
    if failed:
        print(f"ERROR: {len(failed)} chapter(s) left untranslated, run again to retry: "
              + ", ".join(failed), file=sys.stderr)
        sys.exit(1)


def translate_text(text, src, dst, model, temperature, max_tokens, timeout, glossary, cast, provider=DEFAULT_PROVIDER, openrouter_delay=0.0, deepseek_delay=0.0, instructions=None):
    gl = _read_clean(glossary) if glossary else ""
    ct = ""
    if cast:
        with open(cast, encoding="utf-8") as f:
            ct = "\n".join(parse_cast(f.read())[0])
    ins = _read_clean(instructions) if instructions else ""
    try:
        print(llm.translate(model=model, system=system_prompt(src, dst, gl, ct, json_mode=False, instructions=ins),
                        user=text, temperature=temperature, max_tokens=max_tokens,
                        timeout=timeout, provider=provider,
                        openrouter_delay=openrouter_delay, deepseek_delay=deepseek_delay))
        return 0
    except (ServerError, BackendRequest, RuntimeError) as e:
        sys.stderr.write(f"Remote API failed: {e}\n")
        return 2
