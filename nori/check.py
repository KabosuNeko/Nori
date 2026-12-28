"""Lint: damage and doubts a script can find without a model."""
from __future__ import annotations

import datetime
import os
import re
import statistics

from bs4 import BeautifulSoup

from nori.cache import _doc_cache_path, _read_cache_html
from nori.files import _write_json
from nori.markup import _is_scene_break_block, _parse_chapter_blocks
from nori.support import _term_in_text, parse_glossary


def _norm_evidence(text) -> str:
    return " ".join(str(text or "").split()).casefold()


def _norm_evidence_loose(text) -> str:
    return " ".join(re.sub(r"[^\w]|_", " ", _norm_evidence(text)).split())


def _evidence_matches(quote: str, text: str) -> bool:
    """Exact normalized quote, or a punctuation-insensitive match for long
    quotes (QA models sometimes change quotes/dashes while quoting a sentence)."""
    quote_n, text_n = _norm_evidence(quote), _norm_evidence(text)
    if not quote_n:
        return False
    if quote_n in text_n:
        return True
    quote_l = _norm_evidence_loose(quote)
    return len(quote_l) >= 8 and quote_l in _norm_evidence_loose(text)


_KANA_RE = re.compile(r"[\u3040-\u30ff\u31f0-\u31ff]")
_HAN_RE = re.compile(r"[\u3400-\u4dbf\u4e00-\u9fff\uf900-\ufaff]")
_HANGUL_RE = re.compile(r"[\uac00-\ud7af\u1100-\u11ff\u3130-\u318f]")
_CYRILLIC_RE = re.compile(r"[\u0400-\u04ff]")
_TERMINAL_PUNCT_RE = re.compile(r"[.!?…»”\"')\]。！？」』]$")
# Only patterns that are usually literal/AI-flavored; standard Vietnamese
# grammar (sự ... của, không thể ... được, Điều ... là) is deliberately absent
# to avoid flagging it in every chapter.
_VN_AI_ISM_PATTERNS = (
    ("một cách + tính từ", re.compile(r"\bmột cách\s+\w+", re.I)),
    ("một cảm giác + cảm xúc", re.compile(r"\bmột cảm giác\s+\w+", re.I)),
    ("Việc X là/rất/khiến", re.compile(r"\bviệc\s+[^.,;!?]{1,60}\s+(?:là|rất|khiến)\b", re.I)),
    ("cảm thấy rất/vô cùng", re.compile(r"\bcảm thấy\s+(?:rất|vô cùng|hết sức)\b", re.I)),
    ("lặp rằng", re.compile(r"\brằng\b[^.!?]{1,50}\brằng\b", re.I)),
)


def _foreign_scripts(src_lang: str, dst_lang: str) -> list:
    """Scripts that can only be untranslated residue in the target language (Han
    for CJK sources or Vietnamese, where names must be romanized)."""
    src, dst = src_lang.lower(), dst_lang.lower()
    scripts = []
    if dst != "ja":
        scripts.append(("kana", _KANA_RE))
    if dst != "ko":
        scripts.append(("hangul", _HANGUL_RE))
    if dst == "vi" or (src in ("ja", "zh") and dst not in ("ja", "zh")):
        scripts.append(("han", _HAN_RE))
    if dst == "vi" or (src == "ru" and dst != "ru"):
        scripts.append(("cyrillic", _CYRILLIC_RE))
    return scripts


def _residual_script_labels(text: str, src_lang: str, dst_lang: str) -> list:
    return [label for label, rx in _foreign_scripts(src_lang, dst_lang) if rx.search(text or "")]


def _lint_finding(sev: str, typ: str, detail: str, src: str = "", dst: str = "", block: int | None = None) -> dict:
    return {
        "severity": sev,
        "type": typ,
        "detail": detail,
        "src": " ".join(str(src or "").split())[:300],
        "dst": " ".join(str(dst or "").split())[:300],
        "origin": "lint",
        "block": block,
    }


def lint_chapter(src_html: str, dst_html: str, src_lang: str = "", dst_lang: str = "vi",
                 glossary_text: str = "", peer_ratio: float | None = None) -> list:
    """Zero-token deterministic QA for one chapter.

    Returns findings in the same shape as the LLM QA report (severity HIGH/LOW,
    type, detail, src, dst) so the fix round can consume them, plus
    origin='lint'. Structural failures are HIGH; style/AI-ism hints are LOW.
    """
    src_soup, src_blocks = _parse_chapter_blocks(src_html, src_lang)
    dst_soup, dst_blocks = _parse_chapter_blocks(dst_html, src_lang)
    src_texts = [" ".join(b.get_text(" ", strip=False).split()) for b in src_blocks]
    dst_texts = [" ".join(b.get_text(" ", strip=False).split()) for b in dst_blocks]
    src_all = " ".join(t for t in src_texts if t)
    dst_all = " ".join(t for t in dst_texts if t)
    findings = []

    if not src_all.strip():
        return findings
    if not dst_all.strip():
        findings.append(_lint_finding("HIGH", "STRUCTURE", "empty translation for non-empty chapter",
                                      src_texts[0] if src_texts else ""))
        return findings

    def first_src_quote():
        return src_texts[0] if src_texts else ""

    def first_dst_quote():
        return dst_texts[0] if dst_texts else ""

    # Block / atomic structure parity: rewrite_block preserves these, so any
    # change is corruption (dropped paragraph, lost <br>/<img>/scene divider).
    if len(src_texts) != len(dst_texts):
        findings.append(_lint_finding(
            "HIGH", "STRUCTURE",
            f"block count {len(dst_texts)} != source {len(src_texts)}",
            src_texts[min(len(src_texts) - 1, len(dst_texts))] if src_texts else "",
            dst_texts[-1] if dst_texts else ""))
    if len(src_soup.find_all("img")) != len(dst_soup.find_all("img")):
        findings.append(_lint_finding(
            "HIGH", "IMAGE_MISSING",
            f"image count {len(dst_soup.find_all('img'))} != source {len(src_soup.find_all('img'))}",
            first_src_quote(), first_dst_quote()))
    if len(src_soup.find_all("br")) != len(dst_soup.find_all("br")):
        findings.append(_lint_finding(
            "HIGH", "STRUCTURE",
            f"<br> count {len(dst_soup.find_all('br'))} != source {len(src_soup.find_all('br'))}",
            first_src_quote(), first_dst_quote()))
    lost_ids = {t["id"] for t in src_soup.find_all(id=True)} - {t["id"] for t in dst_soup.find_all(id=True)}
    if lost_ids:
        findings.append(_lint_finding(
            "HIGH", "STRUCTURE", "lost id: " + ", ".join(sorted(lost_ids)[:5]),
            first_src_quote(), first_dst_quote()))
    src_scenes = sum(1 for b in src_soup.find_all(["hr", "p", "div"])
                     if _is_scene_break_block(b))
    dst_scenes = sum(1 for b in dst_soup.find_all(["hr", "p", "div"])
                     if _is_scene_break_block(b))
    if src_scenes != dst_scenes:
        findings.append(_lint_finding(
            "HIGH", "SCENE_MARKER",
            f"scene marker count {dst_scenes} != source {src_scenes}",
            first_src_quote(), first_dst_quote()))

    for i, text in enumerate(dst_texts):
        labels = _residual_script_labels(text, src_lang, dst_lang)
        if labels:
            findings.append(_lint_finding(
                "HIGH", "UNTRANSLATED", f"residual {', '.join(labels)} characters in block {i + 1}",
                src_texts[i] if i < len(src_texts) else first_src_quote(), text, i))

    # Application syntax / PUA leaks must never reach the EPUB text. Literal
    # [[ / ]] restored from the source (protect_inline escapes and restores
    # them) is legitimate when that source block also contains it.
    pua_syntax = ("\ue000", "\ue001", "\ue002", "\ue003")
    brackets = ("[[", "]]")
    markers = ("[HƯỚNG DẪN XƯNG HÔ:", "[NGỮ CẢNH TRƯỚC:")

    def block_leaks(i, text):
        found = [repr(n) for n in pua_syntax if n in text]
        src_t = src_texts[i] if i < len(src_texts) else ""
        for b in brackets:
            if b in text and b not in src_t:
                found.append(repr(b))
        found += [m for m in markers if m in text and m not in src_all]
        return found

    for i, text in enumerate(dst_texts):
        leaks = block_leaks(i, text)
        if leaks:
            findings.append(_lint_finding(
                "HIGH", "LEAK", "leaked internal syntax: " + ", ".join(leaks),
                src_texts[i] if i < len(src_texts) else first_src_quote(), text, i))

    # Unchanged / untranslated paragraphs and duplicate output paragraphs.
    if len(src_texts) == len(dst_texts) and src_lang.lower() != dst_lang.lower():
        for i, (st, dt) in enumerate(zip(src_texts, dst_texts)):
            if len(st) >= 20 and dt == st and re.search(r"[A-Za-zÀ-ỹ]", st):
                findings.append(_lint_finding(
                    "HIGH", "UNTRANSLATED", f"block {i + 1} unchanged from source", st, dt, i))
    prev_norm = None
    dup = None
    for i, t in enumerate(dst_texts):
        norm = t.casefold()
        if len(norm) >= 30 and norm == prev_norm:
            dup = (i, t)
            break
        if t:
            prev_norm = norm
    if dup:
        findings.append(_lint_finding(
            "LOW", "DUPLICATE", f"duplicate paragraph at block {dup[0] + 1}",
            first_src_quote(), dup[1]))

    # Unbalanced quote marks are a cheap truncation/formatting signal.
    for i, t in enumerate(dst_texts):
        if t.count('"') % 2 or t.count("“") != t.count("”"):
            findings.append(_lint_finding(
                "LOW", "QUOTE", f"unbalanced quote marks in block {i + 1}",
                src_texts[i] if i < len(src_texts) else first_src_quote(), t))
            break

    # Length ratio vs peer median (or broad fallback when no peers exist).
    src_len, dst_len = len(src_all.strip()), len(dst_all.strip())
    if src_len >= 200:
        ratio = dst_len / max(1, src_len)
        if peer_ratio and peer_ratio > 0:
            if ratio < peer_ratio * 0.65 or ratio > peer_ratio * 1.35:
                findings.append(_lint_finding(
                    "HIGH", "LENGTH",
                    f"length ratio {ratio:.2f} vs chapter median {peer_ratio:.2f}",
                    first_src_quote(), first_dst_quote()))
        elif ratio < 0.30 or ratio > 4.5:
            findings.append(_lint_finding(
                "HIGH", "LENGTH", f"implausible length ratio {ratio:.2f}",
                first_src_quote(), first_dst_quote()))

    # Ending truncation: source ends a sentence but the translation stops short.
    last_src = next((t for t in reversed(src_texts) if t), "")
    last_dst = next((t for t in reversed(dst_texts) if t), "")
    if (last_src and last_dst and _TERMINAL_PUNCT_RE.search(last_src)
            and not _TERMINAL_PUNCT_RE.search(last_dst)):
        findings.append(_lint_finding(
            "HIGH", "TRUNCATION", "chapter/paragraph ends without terminal punctuation",
            last_src, last_dst))

    # Glossary policy enforcement.
    entries = parse_glossary(glossary_text)
    for entry in entries:
        present_terms = [t for t in entry["terms"] if _term_in_text(t, src_all)]
        if not present_terms:
            continue
        src_idx = next((i for i, st in enumerate(src_texts)
                        if any(_term_in_text(t, st) for t in present_terms)), None)
        src_q = src_texts[src_idx] if src_idx is not None and src_idx < len(src_texts) \
            else first_src_quote()
        matched_dst = dst_texts[src_idx] if src_idx is not None and src_idx < len(dst_texts) \
            else first_dst_quote()
        if entry["policy"] == "forbidden":
            variants = [v.strip() for v in entry["target"].split("|") if v.strip()]
            bad_idx = next((i for i, dt in enumerate(dst_texts)
                            if any(v.casefold() in dt.casefold() for v in variants)), None)
            if bad_idx is not None:
                bad = next(v for v in variants if v.casefold() in dst_texts[bad_idx].casefold())
                dst_q = dst_texts[bad_idx]
                src_for_bad = (src_texts[bad_idx]
                               if bad_idx < len(src_texts) else src_q)
                findings.append(_lint_finding(
                    "HIGH", "GLOSSARY",
                    f"forbidden rendering {bad!r} for {entry['source']!r}",
                    src_for_bad, dst_q))
            continue
        if entry["policy"] == "context_dependent":
            continue
        target_present = (entry["target"].casefold() in dst_all.casefold()
                          or (len(_norm_evidence_loose(entry["target"])) >= 4
                              and _norm_evidence_loose(entry["target"]) in _norm_evidence_loose(dst_all)))
        if not target_present:
            sev = "HIGH" if entry["policy"] == "hard_locked" else "LOW"
            findings.append(_lint_finding(
                sev, "GLOSSARY",
                f"glossary rendering {entry['target']!r} missing for {entry['source']!r}",
                src_q, matched_dst))

    # Advisory Vietnamese AI-ism/prose lint (never auto-replaced mechanically).
    if dst_lang.lower() == "vi":
        for label, rx in _VN_AI_ISM_PATTERNS:
            matches = rx.findall(dst_all)
            if not matches:
                continue
            m = rx.search(dst_all)
            example = m.group(0) if m else label
            dst_q = next((dt for dt in dst_texts if rx.search(dt)), first_dst_quote())
            src_q = next((st for st in src_texts if any(_term_in_text(w, st)
                                                        for w in example.split() if len(w) >= 4)),
                         first_src_quote())
            findings.append(_lint_finding(
                "LOW", "STYLE", f"AI-ism pattern ({len(matches)}): {label} e.g. {example!r}",
                src_q, dst_q))
    return findings


def write_lint_report(cache_dir: str, doc: str, findings: list) -> str:
    path = os.path.join(cache_dir, doc.replace("/", "__") + ".lint.json")
    _write_json(path, {
        "version": 1,
        "generated": datetime.datetime.now(datetime.timezone.utc).isoformat(timespec="seconds"),
        "chapter": doc,
        "high": sum(1 for f in findings if str(f.get("severity", "")).upper() == "HIGH"),
        "low": sum(1 for f in findings if str(f.get("severity", "")).upper() == "LOW"),
        "findings": findings,
    })
    return path


def lint_high(findings: list) -> list:
    return [f for f in findings if isinstance(f, dict)
            and str(f.get("severity", "")).upper() == "HIGH"]


def _is_front_matter(name: str) -> bool:
    low = name.lower()
    return any(k in low for k in ("cover", "copyright", "signup", "colophon", "title", "toc", "nav"))


# Damage a script can prove. Only these are translated again without asking; glossary,
# length and everything the model reports needs someone to read the sentence.
TECHNICAL_TYPES = {"STRUCTURE", "IMAGE_MISSING", "SCENE_MARKER", "LEAK", "UNTRANSLATED"}


def technical_errors(findings: list) -> list:
    return [f for f in lint_high(findings) if f["type"] in TECHNICAL_TYPES]


def lint_book(book: dict, args, src_lang: str, dst_lang: str,
              glossary_text: str) -> dict:
    """Lint every cached chapter (no API calls), with peer-median length guard."""
    cache_dir = getattr(args, "cache_dir", None)
    if not cache_dir or getattr(args, "no_cache", False):
        return {}
    chapters = {}
    for doc in book.get("spine", []):
        dst_html = _read_cache_html(_doc_cache_path(cache_dir, doc))
        if dst_html is None:
            continue
        try:
            src_html = book["entries"][doc].decode("utf-8", errors="replace")
        except (KeyError, UnicodeDecodeError):
            continue
        src_text = BeautifulSoup(src_html, "html.parser").get_text(" ", strip=True)
        dst_text = BeautifulSoup(dst_html, "html.parser").get_text(" ", strip=True)
        ratio = len(dst_text) / max(1, len(src_text)) if src_text.strip() else 0.0
        chapters[doc] = (src_html, dst_html, ratio)
    ratios = [r for doc, (_s, _d, r) in chapters.items()
              if r > 0 and not _is_front_matter(doc)]
    if len(ratios) < 3:
        ratios = [r for _s, _d, r in chapters.values() if r > 0]
    peer_ratio = statistics.median(ratios) if len(ratios) >= 3 else None
    results = {}
    for doc, (src_html, dst_html, _ratio) in chapters.items():
        findings = lint_chapter(src_html, dst_html, src_lang, dst_lang,
                                glossary_text, peer_ratio=peer_ratio)
        write_lint_report(cache_dir, doc, findings)
        results[doc] = findings
    return results
