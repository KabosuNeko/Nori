"""glossary.txt, cast.txt and instructions.txt."""
from __future__ import annotations

import os
import re

from nori.markup import _CJK_RE

GLOSSARY_POLICIES = ("hard_locked", "preferred", "forbidden", "context_dependent")


def parse_glossary(text: str) -> list:
    """Parse 'source[|alias...]<TAB>target[<TAB>policy]' lines.

    The third column defaults to hard_locked so existing two-column glossaries
    keep their exact-translation behavior. For forbidden entries the target
    column lists renderings that must not be used.
    """
    entries = []
    for raw in (text or "").splitlines():
        line = raw.rstrip("\r\n")
        if not line.strip() or line.lstrip().startswith("#"):
            continue
        parts = line.split("\t")
        if len(parts) < 2:
            continue
        terms = [" ".join(t.split()) for t in parts[0].split("|")]
        terms = [t for t in terms if t]
        target = " ".join(parts[1].split())
        policy = parts[2].strip().lower() if len(parts) > 2 and parts[2].strip() else "hard_locked"
        if policy not in GLOSSARY_POLICIES:
            policy = "hard_locked"
        if not terms or not target:
            continue
        entries.append({"terms": terms, "source": terms[0], "target": target, "policy": policy})
    return entries


def format_glossary_entries(entries: list) -> str:
    lines = []
    for e in entries:
        names = e["terms"][0]
        if len(e["terms"]) > 1:
            names += " (also: " + ", ".join(e["terms"][1:]) + ")"
        if e["policy"] == "forbidden":
            bad = e["target"].replace("|", " / ")
            lines.append(f"- {names}: DO NOT render as {bad} (forbidden)")
        elif e["policy"] == "preferred":
            lines.append(f"- {names} => {e['target']} (preferred; keep consistent)")
        elif e["policy"] == "context_dependent":
            lines.append(f"- {names} => {e['target']} (context_dependent; follow the scene)")
        else:
            lines.append(f"- {names} => {e['target']} (hard_locked: use exactly)")
    return "\n".join(lines)


def _term_in_text(term: str, text: str) -> bool:
    term = " ".join(str(term or "").split())
    if not term or not text:
        return False
    if _CJK_RE.search(term) or len(term) < 2 or not re.search(r"\w", term):
        return term.casefold() in text.casefold()
    pat = r"(?<!\w)" + re.escape(term) + r"(?!\w)"
    return re.search(pat, text, re.IGNORECASE) is not None


def glossary_for_chunk(entries: list, text: str) -> list:
    return [e for e in entries
            if any(_term_in_text(t, text) for t in e.get("terms", []))]


def parse_cast(text: str) -> tuple[list, list, list]:
    """Split cast file into (always-lines, phase-lines, pov-lines).

    Phase lines start with '@chRANGE' where RANGE is N, N-M or N+ (1-based
    chapter in spine order); they apply only to chapters in range.
    POV lines start with '@pov chRANGE: CharName (pronoun notes)'.
    """
    always, phases, povs = [], [], []
    for line in text.splitlines():
        line = line.rstrip()
        if not line.strip() or line.lstrip().startswith("#"):
            continue
        m_pov = re.match(r"^@pov\s+ch(\d+)(?:-(\d+))?(\+)?[:\s]+(.+)$", line.strip(), re.IGNORECASE)
        if m_pov:
            start = int(m_pov.group(1))
            end = int(m_pov.group(2)) if m_pov.group(2) else (999999 if m_pov.group(3) else start)
            povs.append((start, end, m_pov.group(4).strip()))
            continue
        m = re.match(r"^@ch(\d+)(?:-(\d+))?(\+)?\s*(.+)$", line.strip())
        if m:
            start = int(m.group(1))
            end = int(m.group(2)) if m.group(2) else (999999 if m.group(3) else start)
            phases.append((start, end, m.group(4)))
        else:
            always.append(line)
    return always, phases, povs


def cast_for_chapter(always: list, phases: list, chapter_no: int, povs: list | None = None) -> tuple[str, str]:
    """Return (full_cast_text, dialogue_hint) for a 1-based chapter.

    The hint carries the address rules for EVERY character (always lines)
    plus the phase lines and active @pov for this chapter; it is inserted right
    before each dialogue block so even small models follow it.
    """
    lines = list(always)
    hints = list(always)
    for start, end, text in phases:
        if start <= chapter_no <= end:
            lines.append(text)
            hints.append(text)
    if povs:
        for start, end, pov_text in povs:
            if start <= chapter_no <= end:
                pov_line = f"POV nhân vật: {pov_text}"
                lines.append(pov_line)
                hints.append(pov_line)
    full = "\n".join(lines) + ("\n" if lines else "")
    # One rule per line so _hint_for_chunk can keep only the characters present.
    hint = "\n".join(hints)
    return full, hint


def cast_dynamic_for_chapter(phases: list, povs: list | None, chapter_no: int) -> str:
    """Chapter-scoped cast/POV rules; kept out of the static system prompt."""
    lines = []
    for start, end, text in phases:
        if start <= chapter_no <= end:
            lines.append(text)
    for start, end, pov_text in (povs or []):
        if start <= chapter_no <= end:
            lines.append(f"POV nhân vật: {pov_text}")
    return "\n".join(lines)


def _hint_for_chunk(cast_hint: str, chunk_text: str) -> str:
    """Keep the 'Name<TAB>rule' lines whose name occurs in the chunk, plus every
    line without a name column (phase/POV rules). The hint is repeated before
    each dialogue block and is not prompt-cached, so a full cast there costs
    more input than the chunk itself.

    ponytail: tên cast so khớp nguyên văn, nên tên roman trên nguồn JA/ZH không
    bao giờ khớp và cả cast được giữ -> thêm alias chữ gốc vào format cast nếu
    chi phí đó đáng kể.
    """
    lines = [ln for ln in cast_hint.split("\n") if ln.strip()]
    hit = [ln for ln in lines if "\t" in ln and any(
        len(tok) >= 3 and tok in chunk_text for tok in ln.split("\t", 1)[0].split())]
    kept = [ln for ln in lines if "\t" not in ln or ln in hit] if hit else lines
    return " ".join(kept)


SIDECAR_KINDS = ("cast", "glossary", "instructions")


def resolve_sidecar(kind: str, input_path: str, explicit: str | None) -> str | None:
    """Find the support file for `kind` without making the user repeat flags.

    Explicit flag wins, then `<volume>.<kind>.txt`, then `<kind>.txt` beside the
    input EPUB — so a series keeps its cast/glossary next to the books and every
    run picks them up. Returns None when nothing matches (all three are
    optional; a book without them still translates).
    """
    if explicit:
        return explicit
    if not input_path:
        return None
    folder = os.path.dirname(os.path.abspath(input_path))
    stem = os.path.splitext(os.path.basename(input_path))[0]
    for name in (f"{stem}.{kind}.txt", f"{kind}.txt"):
        path = os.path.join(folder, name)
        if os.path.isfile(path):
            return path
    return None


def load_sidecars(args) -> None:
    """Fill --cast/--glossary/--instructions from files next to the input EPUB."""
    for kind in SIDECAR_KINDS:
        current = getattr(args, kind, None)
        found = resolve_sidecar(kind, getattr(args, "input", None), current)
        if found and found != current:
            setattr(args, kind, found)
            folder = os.path.dirname(os.path.abspath(args.input)) if args.input else ""
            print(f"[sidecar] {kind}: {os.path.relpath(found, folder) if folder else found}")
