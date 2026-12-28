"""The chapter cache: which setup made each file, and moving a chapter out."""
from __future__ import annotations

import hashlib
import itertools
import os

from nori.files import _read_json, _sha256_text
from nori.support import format_glossary_entries, glossary_for_chunk, parse_glossary


def _read_cache_html(path: str):
    try:
        if os.path.getsize(path) == 0:
            return None
        with open(path, encoding="utf-8") as f:
            html = f.read()
        return html if html.strip() else None
    except (OSError, UnicodeDecodeError):
        return None


PROMPT_VERSION = 3


def chapter_config(args, source: bytes, chapter_text: str, glossary_text: str, cast_text: str,
                   instructions_text: str) -> dict:
    """What shaped one chapter's translation, by hash: only the glossary lines it contains count."""
    glossary = format_glossary_entries(glossary_for_chunk(parse_glossary(glossary_text), chapter_text))
    return {
        "source": hashlib.sha256(source).hexdigest(),
        "glossary": _sha256_text(glossary),
        "cast": _sha256_text(cast_text),
        "instructions": _sha256_text(instructions_text),
        "prompt_version": PROMPT_VERSION,
        **{key: getattr(args, key) for key in (
            "model", "provider", "src", "dst", "temperature", "max_tokens", "chunk_size", "chunk_words",
            "hint_once_per_chunk")},
    }


def stale_chapters(cache_dir: str, configs: dict) -> tuple:
    """({chapter: what changed}, [chapters cached before configs were recorded])."""
    stale, unknown = {}, []
    for doc, config in configs.items():
        if _read_cache_html(_doc_cache_path(cache_dir, doc)) is None:
            continue
        saved = _read_json(_chapter_file(cache_dir, doc, ".meta.json"))
        if not isinstance(saved, dict):
            unknown.append(doc)
            continue
        changed = [key for key in config if saved.get(key) != config[key]]
        if changed:
            stale[doc] = ["trang nguồn" if key == "source" else key for key in changed]
    return stale, unknown


def print_stale(stale: dict, unknown: list) -> None:
    if stale:
        print(f"[cache] {len(stale)} chương dịch bằng cấu hình khác, vẫn dùng lại:")
        for doc, changed in stale.items():
            print(f"  {doc}: đổi {', '.join(changed)}")
    if unknown:
        print(f"[cache] {len(unknown)} chương không rõ cấu hình (cache cũ), vẫn dùng lại: {', '.join(unknown)}")


CHAPTER_FILES = (".html", ".meta.json", ".lint.json", ".qa.json", ".qa.md", ".qa_state.json",
                 ".pre-fix.html", ".pre-polish.html")


def _chapter_file(cache_dir: str, doc: str, ending: str) -> str:
    return os.path.join(cache_dir or "", doc.replace("/", "__") + ending)


def _doc_cache_path(cache_dir: str, doc: str) -> str:
    return _chapter_file(cache_dir, doc, ".html")


def retire_chapters(cache_dir: str, docs: list) -> str | None:
    """Move every cached file of these chapters to a new cache-cu/lan-N beside the cache.

    A report left behind would pass for a review of the next translation.
    """
    files = [path for doc in docs for ending in CHAPTER_FILES
             if os.path.exists(path := _chapter_file(cache_dir, doc, ending))]
    if not files:
        return None
    parent = os.path.join(os.path.dirname(os.path.abspath(cache_dir)), "cache-cu")
    for number in itertools.count(1):
        target = os.path.join(parent, f"lan-{number}")
        try:
            os.makedirs(target)
            break
        except FileExistsError:
            continue
    for path in files:
        os.replace(path, os.path.join(target, os.path.basename(path)))
    return target


def _lint_report_path(cache_dir: str, doc: str) -> str:
    return _chapter_file(cache_dir, doc, ".lint.json")
