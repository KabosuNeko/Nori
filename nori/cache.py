"""The chapter cache: one page per chapter, what it was made with, and moving a chapter out.

    <book>_vi_cache/OEBPS__ch1.xhtml.html       translated page; edit it by hand, then rebuild
                                     .meta.json       hashes of what shaped it
                                     .lint.json       what lint found
                                     .qa.json         what the model's review found, never applied
                                     .qa_state.json   outcome of the one automatic retry
                                     .pre-fix.html    the page before that retry
"""
from __future__ import annotations

import itertools
import os
from pathlib import Path

from nori.files import read_json, write_json, write_text

PAGE, META, LINT, REVIEW, STATE, BEFORE_RETRY = (
    ".html", ".meta.json", ".lint.json", ".qa.json", ".qa_state.json", ".pre-fix.html")
OLD_REVIEW = ".qa.md"  # name used by earlier versions
ENDINGS = (PAGE, META, LINT, REVIEW, STATE, BEFORE_RETRY, OLD_REVIEW, ".pre-polish.html")


def chapter_file(cache_dir: Path, doc: str, ending: str) -> Path:
    return Path(cache_dir, doc.replace("/", "__") + ending)


def read_chapter(cache_dir: Path, doc: str) -> str | None:
    """The cached page; None when there is none or it is empty or unreadable."""
    try:
        html = chapter_file(cache_dir, doc, PAGE).read_text(encoding="utf-8")
    except (OSError, UnicodeDecodeError):
        return None
    return html if html.strip() else None


def save_chapter(cache_dir: Path, doc: str, html: str, config: dict | None) -> None:
    """Save a new translation; files left from an earlier one move out first."""
    retire(cache_dir, [doc])
    if config:
        # Before the page, so a page in the cache never lacks its config.
        write_json(chapter_file(cache_dir, doc, META), config)
    write_text(chapter_file(cache_dir, doc, PAGE), html)


def retire(cache_dir: Path, docs: list) -> Path | None:
    """Move every file of these chapters to a new old-cache/run-N beside the cache; None when there was none.

    A report left behind would pass for a review of the next translation.
    """
    files = [path for doc in dict.fromkeys(docs) for ending in ENDINGS if (path := chapter_file(cache_dir, doc, ending)).exists()]
    if not files:
        return None
    for number in itertools.count(1):
        target = Path(cache_dir).absolute().parent / "old-cache" / f"run-{number}"
        try:
            target.mkdir(parents=True)
            break
        except FileExistsError:
            continue
    for path in files:
        os.replace(path, target / path.name)
    return target


def outdated(cache_dir: Path, configs: dict) -> tuple:
    """({chapter: names of what changed}, [chapters whose setup was never recorded])."""
    changed, unknown = {}, []
    for doc, config in configs.items():
        if read_chapter(cache_dir, doc) is None:
            continue
        saved = read_json(chapter_file(cache_dir, doc, META))
        if not isinstance(saved, dict):
            unknown.append(doc)
        elif different := [name for name in config if saved.get(name) != config[name]]:
            changed[doc] = different
    return changed, unknown
