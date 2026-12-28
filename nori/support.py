"""glossary.txt, cast.txt and instructions.txt, found beside the book."""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from pathlib import Path

from nori.chunks import CJK_RE

GLOSSARY_POLICIES = {
    "hard_locked": "=> {} (hard_locked: use exactly)",
    "preferred": "=> {} (preferred; keep consistent)",
    "context_dependent": "=> {} (context_dependent; follow the scene)",
    "forbidden": ": DO NOT render as {} (forbidden)",
}
_RANGE_RE = re.compile(r"^@(pov\s+)?ch(\d+)(?:-(\d+)|(\+))?[:\s]\s*(.+)$", re.IGNORECASE)


@dataclass(frozen=True)
class Term:
    names: tuple[str, ...]  # as written in the source, main one first
    target: str
    policy: str = "hard_locked"

    def is_in(self, text: str) -> bool:
        return any(term_in_text(name, text) for name in self.names)

    @property
    def variants(self) -> list[str]:
        return [v.strip() for v in self.target.split("|") if v.strip()]


@dataclass
class Cast:
    always: list[str] = field(default_factory=list)
    ranges: list[tuple[int, int, str]] = field(default_factory=list)  # (first chapter, last chapter, rule)

    @property
    def static(self) -> str:
        return "\n".join(self.always)

    def chapter_rules(self, number: int) -> str:
        return "\n".join(rule for first, last, rule in self.ranges if first <= number <= last)

    def full(self, number: int) -> str:
        return "\n".join(filter(None, (self.static, self.chapter_rules(number))))


@dataclass
class Support:
    glossary: list[Term] = field(default_factory=list)
    cast: Cast = field(default_factory=Cast)
    instructions: str = ""
    glossary_text: str = ""
    files: list[Path] = field(default_factory=list)


def clean_lines(text: str) -> list[tuple[int, str]]:
    """(line number, line) without blank lines and '#' comments."""
    return [
        (n, line.rstrip())
        for n, line in enumerate(text.splitlines(), 1)
        if line.strip() and not line.lstrip().startswith("#")
    ]


def parse_glossary(text: str) -> list[Term]:
    """Lines 'term[|alias...]<TAB>target[<TAB>policy]'; ValueError names every line that is not one."""
    terms, problems = [], []
    for number, line in clean_lines(text):
        source, *rest = [" ".join(part.split()) for part in line.split("\t")]
        names = tuple(name.strip() for name in source.split("|") if name.strip())
        target, policy = [*rest, "", ""][:2]
        policy = policy.lower() or "hard_locked"
        if not names or not target:
            problems.append(f"dòng {number}: cần 'từ gốc<TAB>bản dịch'")
        elif policy not in GLOSSARY_POLICIES:
            problems.append(f"dòng {number}: không có loại {policy!r}, dùng {', '.join(GLOSSARY_POLICIES)}")
        else:
            terms.append(Term(names, target, policy))
    if problems:
        raise ValueError("glossary: " + "; ".join(problems))
    return terms


def parse_cast(text: str) -> Cast:
    """'@chN', '@chN-M', '@chN+' and '@pov chN:' lines hold for those spine numbers, other lines for the whole book."""
    cast, problems = Cast(), []
    for number, line in clean_lines(text):
        if not line.lstrip().startswith("@"):
            cast.always.append(line)
        elif m := _RANGE_RE.match(line.strip()):
            first = int(m[2])
            last = int(m[3]) if m[3] else 999999 if m[4] else first
            cast.ranges.append((first, last, f"POV nhân vật: {m[5]}" if m[1] else m[5]))
        else:
            # Sent to every chapter it would leak what the range was meant to hide.
            problems.append(f"dòng {number}: không đọc được khoảng chương, viết @ch5, @ch5-7 hoặc @ch5+")
    if problems:
        raise ValueError("cast: " + "; ".join(problems))
    return cast


def load_support(book: Path) -> Support:
    """'<book>.<kind>.txt' wins over '<kind>.txt'; a missing file is fine."""
    texts, files = {}, []
    for kind in ("glossary", "cast", "instructions"):
        found = [p for p in (book.with_name(f"{book.stem}.{kind}.txt"), book.with_name(f"{kind}.txt")) if p.is_file()]
        texts[kind] = found[0].read_text(encoding="utf-8") if found else ""
        files += found[:1]

    def cleaned(kind):
        return "".join(line + "\n" for _, line in clean_lines(texts[kind]))

    return Support(
        parse_glossary(texts["glossary"]),
        parse_cast(texts["cast"]),
        cleaned("instructions"),
        cleaned("glossary"),
        files,
    )


def term_pattern(term: str) -> str:
    """Tags and wrapped lines in the source leave more than one space between the words of a term."""
    return r"\s+".join(re.escape(word) for word in term.split())


def term_in_text(term: str, text: str) -> bool:
    """Whole word, any case; CJK has no word boundaries, so a substring counts."""
    pattern = term_pattern(term)
    if not (CJK_RE.search(term) or len(term) < 2 or not re.search(r"\w", term)):
        pattern = rf"(?<!\w){pattern}(?!\w)"
    return re.search(pattern, text, re.IGNORECASE) is not None


def glossary_notes(terms: list, text: str) -> str:
    """Prompt lines for the terms that occur in `text`."""
    lines = []
    for term in terms:
        if term.is_in(text):
            names = term.names[0] + (f" (also: {', '.join(term.names[1:])})" if len(term.names) > 1 else "")
            target = " / ".join(term.target.split("|")) if term.policy == "forbidden" else term.target
            note = GLOSSARY_POLICIES[term.policy].format(target)
            lines.append(f"- {names}{'' if note.startswith(':') else ' '}{note}")
    return "\n".join(lines)


def cast_hint(rules: str, chunk_text: str) -> str:
    """The rules worth repeating beside dialogue: characters named in the chunk, and lines without a name.

    shortcut: names are matched as written, so a roman name never matches a Japanese or
    Chinese source and the whole cast is kept; add source spellings to the cast if that costs too much.
    """
    lines = [line for line in rules.split("\n") if line.strip()]
    named = [
        line
        for line in lines
        if "\t" in line and any(len(word) >= 3 and word in chunk_text for word in line.split("\t", 1)[0].split())
    ]
    return " ".join(line for line in lines if not named or "\t" not in line or line in named)
