"""Lint: damage and doubts a script can find without a model."""

from __future__ import annotations

import re
import statistics
from collections.abc import Sequence
from dataclasses import asdict, dataclass
from pathlib import Path

from nori.cache import LINT, chapter_file, read_chapter
from nori.chunks import is_scene_break
from nori.epub import Book
from nori.files import write_json
from nori.markup import SOURCE_MARKER_RE, parse_page

# Vietnamese text has no business containing these; names must be romanized.
_SCRIPTS = {
    "kana": re.compile(r"[\u3040-\u30ff\u31f0-\u31ff]"),
    "hangul": re.compile(r"[\uac00-\ud7af\u1100-\u11ff\u3130-\u318f]"),
    "han": re.compile(r"[\u3400-\u4dbf\u4e00-\u9fff\uf900-\ufaff]"),
    "cyrillic": re.compile(r"[\u0400-\u04ff]"),
}
SENTENCE_END_RE = re.compile(r"[.!?…»”\"')\]。！？」』]$")
# Only phrasings that are nearly always machine-made. Ordinary grammar (sự ... của,
# không thể ... được, Điều ... là) is left out on purpose: it would flag every chapter.
_STIFF = {
    "một cách + tính từ": re.compile(r"\bmột cách\s+\w+", re.I),
    "một cảm giác + cảm xúc": re.compile(r"\bmột cảm giác\s+\w+", re.I),
    "Việc X là/rất/khiến": re.compile(r"\bviệc\s+[^.,;!?]{1,60}\s+(?:là|rất|khiến)\b", re.I),
    "cảm thấy rất/vô cùng": re.compile(r"\bcảm thấy\s+(?:rất|vô cùng|hết sức)\b", re.I),
    "lặp rằng": re.compile(r"\brằng\b[^.!?]{1,50}\brằng\b", re.I),
}
_INTERNAL = ("\ue000", "\ue001", "\ue002", "\ue003")
_FRONT_MATTER = ("cover", "copyright", "signup", "colophon", "title", "toc", "nav")
# Damage a script can prove. Only these are translated again without asking; glossary,
# length and everything the model reports needs someone to read the sentence.
TECHNICAL = {"STRUCTURE", "IMAGE_MISSING", "SCENE_MARKER", "LEAK", "UNTRANSLATED"}


@dataclass
class Finding:
    severity: str  # HIGH or LOW
    type: str
    detail: str
    src: str = ""
    dst: str = ""
    block: int | None = None  # index of the damaged block; None: the chapter as a whole


class Page:
    def __init__(self, html: str, src: str):
        self.soup, blocks = parse_page(html, src)
        self.blocks = [" ".join(b.get_text(" ").split()) for b in blocks]
        self.text = " ".join(filter(None, self.blocks))

    def quote(self, i: int = 0) -> str:
        return self.blocks[i][:300] if i < len(self.blocks) else ""

    def count(self, tag: str) -> int:
        return len(self.soup.find_all(tag))

    def scene_breaks(self) -> int:
        return sum(is_scene_break(tag) for tag in self.soup.find_all(["hr", "p", "div"]))

    def ids(self) -> set[str]:
        return {str(tag["id"]) for tag in self.soup.find_all(id=True)}


def foreign_scripts(text: str) -> list[str]:
    return [name for name, pattern in _SCRIPTS.items() if pattern.search(text)]


def _structure(old: Page, new: Page) -> list[Finding]:
    """The rewrite keeps all of this, so any difference is damage."""
    found = [
        (kind, f"{name}: {after}, bản gốc {before}")
        for kind, name, before, after in (
            ("STRUCTURE", "số khối chữ", len(old.blocks), len(new.blocks)),
            ("IMAGE_MISSING", "số ảnh", old.count("img"), new.count("img")),
            ("STRUCTURE", "số <br>", old.count("br"), new.count("br")),
            ("SCENE_MARKER", "số ngắt cảnh", old.scene_breaks(), new.scene_breaks()),
        )
        if before != after
    ]
    lost = sorted(old.ids() - new.ids())
    if lost:
        found.append(("STRUCTURE", "mất id, link trỏ tới sẽ hỏng: " + ", ".join(lost[:5])))
    return [Finding("HIGH", kind, detail, old.quote(), new.quote()) for kind, detail in found]


def _blocks(old: Page, new: Page) -> list[Finding]:
    """Text that is not a translation, and tokens of this tool left in the text."""
    found = []
    same_layout = len(old.blocks) == len(new.blocks)
    for i, text in enumerate(new.blocks):
        source = old.blocks[i] if i < len(old.blocks) else ""

        def add(severity, kind, detail, i=i, source=source, text=text):
            found.append(Finding(severity, kind, f"khối {i + 1}: {detail}", source[:300], text[:300], i))

        scripts = foreign_scripts(text)
        # Brackets and marker-like words may come from the book itself.
        leaks = [repr(mark) for mark in _INTERNAL if mark in text]
        leaks += [mark for mark in ("[[", "]]") if mark in text and mark not in source]
        leaks += [m[0] for m in SOURCE_MARKER_RE.finditer(text) if m[0] not in old.text]
        if scripts:
            add("HIGH", "UNTRANSLATED", f"còn chữ {', '.join(scripts)}")
        elif same_layout and len(source) >= 20 and text == source and re.search(r"[A-Za-zÀ-ỹ]", source):
            add("HIGH", "UNTRANSLATED", "y nguyên bản gốc")
        if leaks:
            add("HIGH", "LEAK", "lộ ký hiệu nội bộ " + ", ".join(leaks))
        if len(text) >= 30 and i and text.casefold() == new.blocks[i - 1].casefold():
            add("LOW", "DUPLICATE", "trùng khối trước")
        if text.count('"') % 2 or text.count("“") != text.count("”"):
            add("LOW", "QUOTE", "ngoặc kép không đủ cặp")
    return found


def _length(old: Page, new: Page, usual_ratio: float | None) -> list[Finding]:
    found = []
    ratio = len(new.text) / len(old.text)
    low, high = (usual_ratio * 0.65, usual_ratio * 1.35) if usual_ratio else (0.30, 4.5)
    if len(old.text) >= 200 and not low <= ratio <= high:
        found.append(
            Finding(
                "HIGH",
                "LENGTH",
                f"dài gấp {ratio:.2f} bản gốc, bình thường từ {low:.2f} tới {high:.2f}",
                old.quote(),
                new.quote(),
            )
        )
    last_old, last_new = (next(filter(None, reversed(page.blocks))) for page in (old, new))
    if SENTENCE_END_RE.search(last_old) and not SENTENCE_END_RE.search(last_new):
        found.append(Finding("HIGH", "TRUNCATION", "chương kết thúc không có dấu câu", last_old[:300], last_new[:300]))
    return found


def _loose(text: str) -> str:
    return " ".join(re.sub(r"[^\w]|_", " ", text).split()).casefold()


def _glossary(old: Page, new: Page, terms: Sequence) -> list[Finding]:
    found = []
    text, loose_text = new.text.casefold(), _loose(new.text)
    for term in terms:
        where = next((i for i, block in enumerate(old.blocks) if term.is_in(block)), None)
        if where is None or term.policy == "context_dependent":
            continue
        if term.policy == "forbidden":
            for i, block in enumerate(new.blocks):
                bad = next((v for v in term.variants if v.casefold() in block.casefold()), None)
                if bad:
                    found.append(
                        Finding(
                            "HIGH",
                            "GLOSSARY",
                            f"{term.names[0]!r} dịch thành {bad!r}, bị cấm",
                            old.quote(i),
                            new.quote(i),
                        )
                    )
                    break
        elif term.target.casefold() not in text and (
            len(_loose(term.target)) < 4 or _loose(term.target) not in loose_text
        ):
            found.append(
                Finding(
                    "HIGH" if term.policy == "hard_locked" else "LOW",
                    "GLOSSARY",
                    f"có {term.names[0]!r} mà không thấy {term.target!r}",
                    old.quote(where),
                    new.quote(where),
                )
            )
    return found


def _style(new: Page) -> list[Finding]:
    found = []
    for label, pattern in _STIFF.items():
        matches = [m[0] for m in pattern.finditer(new.text)]
        if matches:
            where = next((block for block in new.blocks if pattern.search(block)), "")
            found.append(Finding("LOW", "STYLE", f"{label}: {len(matches)} chỗ, ví dụ {matches[0]!r}", "", where[:300]))
    return found


def lint_chapter(
    source: str, translation: str, src: str = "", glossary: Sequence = (), usual_ratio: float | None = None
) -> list[Finding]:
    old, new = Page(source, src), Page(translation, src)
    if not old.text:
        return []
    if not new.text:
        return [Finding("HIGH", "STRUCTURE", "bản dịch trống", old.quote())]
    return [
        *_structure(old, new),
        *_blocks(old, new),
        *_length(old, new, usual_ratio),
        *_glossary(old, new, glossary),
        *_style(new),
    ]


def high(findings: list) -> list[Finding]:
    return [f for f in findings if f.severity == "HIGH"]


def technical(findings: list) -> list[Finding]:
    return [f for f in high(findings) if f.type in TECHNICAL]


def save_lint(cache_dir: Path, doc: str, findings: list) -> None:
    write_json(
        chapter_file(cache_dir, doc, LINT),
        {
            "chapter": doc,
            "high": len(high(findings)),
            "low": len(findings) - len(high(findings)),
            "findings": [asdict(f) for f in findings],
        },
    )


def lint_book(book: Book, cache_dir: Path, src: str, glossary: list) -> dict[str, list[Finding]]:
    """{chapter: findings} for every cached chapter; lengths are compared with the rest of the book."""
    pages = {
        doc: (book.entries[doc].decode("utf-8"), html)
        for doc in dict.fromkeys(book.spine)
        if (html := read_chapter(cache_dir, doc)) is not None
    }
    ratios = {
        doc: len(Page(new, src).text) / len(text) for doc, (old, new) in pages.items() if (text := Page(old, src).text)
    }
    story = [ratio for doc, ratio in ratios.items() if not any(word in doc.lower() for word in _FRONT_MATTER)]
    usual = statistics.median(story) if len(story) >= 3 else None
    results = {}
    for doc, (old, new) in pages.items():
        results[doc] = lint_chapter(old, new, src, glossary, usual)
        save_lint(cache_dir, doc, results[doc])
    return results
