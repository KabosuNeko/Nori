"""The model's review of a chapter, and the single retry of proven damage."""
from __future__ import annotations

import json
import os
import re
import threading

from bs4 import BeautifulSoup

from nori import model as llm
from nori.cache import _doc_cache_path
from nori.check import (
    _evidence_matches, _residual_script_labels, _TERMINAL_PUNCT_RE, lint_chapter, lint_high, technical_errors,
    write_lint_report,
)
from nori.files import _atomic_write_text, _write_json
from nori.markup import (
    _count_words, _is_scene_break_block, _LIT_CLOSE, _LIT_OPEN, _parse_chapter_blocks, _placeholder_ids,
    _SCENE_BREAK_RE, _SOURCE_MARKER_RE, iter_blocks, PLACEHOLDER_RE, protect_inline, restore_sentinels,
    rewrite_block, strip_furigana,
)
from nori.model import BackendRequest, ServerError
from nori.support import format_glossary_entries, glossary_for_chunk, parse_glossary
from nori.translate import _strip_fence, _STRIP_INPUT_MARKERS, system_prompt, translate_chunk, translate_document

# Per-chapter QA reviewer prompt: runs right after a chapter is translated, so
# errors are caught while the source is still in context, not after the whole
# volume. Kept in Vietnamese to match the translation workflow's QA language.
QA_SYSTEM_PROMPT = (
    "Bạn là chuyên gia QA/QC biên tập tiểu thuyết dịch. Người dùng gửi cặp "
    "SOURCE (ngôn ngữ gốc) và DST (bản dịch tiếng Việt) của MỘT CHƯƠNG.\n"
    "Kiểm tra BẢN DỊCH (DST) và trả về DUY NHẤT một JSON object chứa danh sách các lỗi tìm thấy:\n"
    "{\"errors\": [\n"
    "  {\n"
    "    \"severity\": \"HIGH\" | \"LOW\",\n"
    "    \"type\": \"LEAK\" | \"UNTRANSLATED\" | \"GLOSSARY\" | \"PRONOUN\" | \"HALLUCINATION\" | \"MISTRANSLATION\" | \"STYLE\",\n"
    "    \"src\": \"câu gốc\",\n"
    "    \"dst\": \"câu dịch bị lỗi\",\n"
    "    \"detail\": \"mô tả ngắn về lỗi\"\n"
    "  }\n"
    "]}\n\n"
    "Nếu bản dịch chuẩn xác và không có lỗi nào, trả về đúng: {\"errors\": []}\n\n"
    "TRÍCH DẪN: trường src phải chép NGUYÊN VĂN câu trong SOURCE và dst phải chép "
    "NGUYÊN VĂN câu tương ứng trong DST (không diễn giải lại); finding không trích "
    "được nguyên văn sẽ bị bỏ qua và không kích hoạt sửa lỗi.\n"
    "XƯNG HÔ: kiểm tra đúng chiều người nói → người nghe; tách tự xưng và cách gọi "
    "người nghe; chiều ngược lại là quy tắc riêng; lời kể, suy nghĩ nội tâm và danh "
    "từ quan hệ ngôi ba không tạo quy tắc xưng hô trực tiếp; người nghe nhóm khác "
    "một cá nhân; không rõ thì chấp nhận cách nói trung tính.\n\n"
    "CÁC TÀI LIỆU THAM CHIẾU (GLOSSARY, CAST, INSTRUCTIONS nếu có) chỉ dùng "
    "để kiểm tra BẢN DỊCH (DST). SOURCE là để đối chiếu nghĩa — KHÔNG dùng "
    "glossary/cast để kiểm tra SOURCE. Khi DST đã đúng theo glossary/cast "
    "thì đó KHÔNG phải là lỗi, bất kể SOURCE viết gì.\n"
    "Chỉ trả về JSON object đó, KHÔNG giải thích thêm, KHÔNG dùng markdown fence."
)
QA_CHAR_CAP = 50000


def qa_review_document(src_text: str, dst_text: str, glossary: str, cast: str,
                       instructions: str, model: str, max_tokens: int,
                       timeout: int, provider: str,
                       openrouter_delay: float = 0.0,
                       deepseek_delay: float = 0.0) -> str:
    """Ask the running LLM to QA-review one freshly translated chapter.

    Uses the same backend/model as the translation so the reviewer sees the
    chapter with the same context; temperature is pinned low for stable
    verdicts. Returns structured JSON array string. Long chapters are capped.
    """
    def cap(text: str) -> str:
        return text if len(text) <= QA_CHAR_CAP else text[:QA_CHAR_CAP] + "\n...(truncated)"

    user = "SOURCE:\n" + cap(src_text) + "\n\nDST (bản dịch):\n" + cap(dst_text)
    if glossary:
        user += "\n\nGLOSSARY:\n" + glossary
    if cast:
        user += "\n\nCAST:\n" + cast
    if instructions:
        user += "\n\nINSTRUCTIONS:\n" + instructions
    resp = llm.translate(model, QA_SYSTEM_PROMPT, user, 0.1, min(max_tokens, 8000),
                     timeout, json_mode=True,
                     provider=provider, openrouter_delay=openrouter_delay,
                     deepseek_delay=deepseek_delay)
    return _strip_fence(resp)


# Review aid, not a glossary: the QA report carries SENTENCES, so a human has to
# pick the real terms out of it (the file is written for that hand-off).
QA_TERMS_FILE = "qa_terms.txt"
_TERM_FINDING_TYPES = ("UNTRANSLATED", "GLOSSARY", "LEAK", "PRONOUN")


def _qa_items(report: str) -> list | None:
    """Findings of a QA report: {"errors": [...]} (json_object mode forces an
    object) or a bare array from older reports; None on anything else."""
    try:
        items = json.loads(report)
    except Exception:
        return None
    if isinstance(items, dict):
        items = items.get("errors")
    return items if isinstance(items, list) else None


def qa_high_errors(report: str) -> list:
    return [it for it in _qa_items(report) or []
            if isinstance(it, dict) and str(it.get("severity", "")).upper() == "HIGH"]


def quote_found(finding: dict, src_text: str, dst_text: str) -> bool:
    """False for a finding whose quotes are not in the chapter: the reviewer made them up."""
    src, dst = (str(finding.get(k) or "").strip() for k in ("src", "dst"))
    return bool(src or dst) and (not src or _evidence_matches(src, src_text)) \
        and (not dst or _evidence_matches(dst, dst_text))


def format_qa_findings(findings: list) -> str:
    lines = []
    for f in findings:
        lines.append("- [{t}] {s} => {d} ({detail})".format(
            t=f.get("type") or "?", s=f.get("src") or "", d=f.get("dst") or "",
            detail=f.get("detail") or ""))
    return "\n".join(lines)


_QA_TERMS_LOCK = threading.Lock()


def write_qa_terms(cache_dir: str, doc: str, report: str) -> int:
    """Append term-level findings of one chapter to <cache>/qa_terms.txt so the
    glossary can be grown from what QA actually flagged (names, untranslated
    text, wrong terms). Deduplicated; the file is a review aid for a human, not
    a ready-to-use glossary. Returns the number of new lines written."""
    rows = []
    for it in _qa_items(report) or []:
        if not isinstance(it, dict):
            continue
        if str(it.get("type", "")).upper() not in _TERM_FINDING_TYPES:
            continue
        src = (it.get("src") or "").strip()
        dst = (it.get("dst") or "").strip()
        if not src:
            continue
        rows.append(f"{it.get('type')}\t{src}\t{dst}\t{it.get('detail') or ''}")
    if not rows:
        return 0
    path = os.path.join(cache_dir, QA_TERMS_FILE)
    with _QA_TERMS_LOCK:
        existing = ""
        try:
            with open(path, encoding="utf-8") as f:
                existing = f.read()
        except OSError:
            pass
        seen = {line.rstrip("\n") for line in existing.splitlines()}
        new = [r for r in rows if r not in seen]
        if not new:
            return 0
        prefix = existing
        if not seen:
            prefix = ("# QA findings cần cân nhắc cho glossary (type\tsrc\tdst\tdetail)\n"
                      f"# {doc}\n")
        elif prefix and not prefix.endswith("\n"):
            prefix += "\n"
        _atomic_write_text(path, prefix + "".join(r + "\n" for r in new))
        return len(new)


QA_BLOCK_FIX_HEADER = (
    "\n\nLỖI QA CẦN SỬA (chỉ sửa các block được gửi trong JSON b; dịch lại đúng "
    "các block này và sửa dứt điểm từng lỗi, giữ nguyên mọi thứ khác, giữ nguyên "
    "placeholder [[#N ...]] và token [[tag]]...[[/tag]]):\n"
)
QA_STATE_VERSION = 2


def _token_plain(text: str) -> str:
    text = _STRIP_INPUT_MARKERS.sub("", text or "")
    text = PLACEHOLDER_RE.sub(" ", text)
    text = re.sub(r"\[\[/?[a-z]+[^\]]*\]\]", " ", text)
    text = text.replace(_LIT_OPEN, "").replace(_LIT_CLOSE, "")
    return " ".join(text.split())


def _validate_candidate_text(token_text: str, candidate: str, old_plain: str,
                             src_lang: str, dst_lang: str):
    cleaned = _STRIP_INPUT_MARKERS.sub("", candidate or "").strip()
    if not cleaned:
        return None, "empty candidate"
    if _placeholder_ids(cleaned) != _placeholder_ids(token_text):
        return None, "placeholder mismatch"
    _restored, ok = restore_sentinels(cleaned)
    if not ok:
        return None, "unbalanced inline tokens"
    plain = _token_plain(cleaned)
    if not plain:
        return None, "empty text after stripping tokens"
    if any(m in cleaned for m in ("[HƯỚNG DẪN XƯNG HÔ:", "[NGỮ CẢNH TRƯỚC:")):
        return None, "leaked input marker"
    labels = _residual_script_labels(plain, src_lang, dst_lang)
    if labels:
        return None, "residual source script: " + ",".join(labels)
    old_len, new_len = len(old_plain), len(plain)
    if old_len >= 20 and not 0.3 * old_len <= new_len <= 3 * old_len:
        return None, "length guard"
    if _quote_chars(old_plain) and not _quote_chars(plain):
        return None, "dialogue quotes lost"
    if _SCENE_BREAK_RE.match(old_plain.strip()) and not _SCENE_BREAK_RE.match(plain.strip()):
        return None, "scene marker changed"
    src_plain = _token_plain(token_text)
    if (_TERMINAL_PUNCT_RE.search(src_plain) and not _TERMINAL_PUNCT_RE.search(plain)):
        return None, "terminal punctuation lost"
    return cleaned, ""


def _structure_signature(html: str):
    soup = BeautifulSoup(html or "", "html.parser")
    blocks = list(iter_blocks(soup))
    imgs = [img.get("src") for img in soup.find_all("img")]
    brs = len(soup.find_all("br"))
    scenes = sum(1 for tag in soup.find_all(["hr", "p", "div"])
                 if _is_scene_break_block(tag))
    return len(blocks), imgs, brs, scenes


def _fix_candidate_valid(src_html: str, candidate: str):
    if not candidate or not candidate.strip():
        return False, "empty candidate"
    if _structure_signature(src_html) != _structure_signature(candidate):
        return False, "structure changed"
    src_text = BeautifulSoup(src_html, "html.parser").get_text("\n")
    text = BeautifulSoup(candidate, "html.parser").get_text("\n")
    for needle in ("[[", "]]", "\ue000", "\ue001", "\ue002", "\ue003"):
        if text.count(needle) > src_text.count(needle):
            return False, "internal syntax leak"
    return True, ""


def _fix_chapter_blocks(book, doc, new_html, args, glossary_text, cast_text,
                        instructions_text, findings):
    """Translate only the blocks named by technical lint findings.

    Returns (candidate_html_or_None, info). info["mapped"] tells the caller
    whether a full-chapter retranslation fallback is appropriate.
    """
    if any(f["block"] is None for f in findings):
        return None, {"mapped": False, "reason": "whole-chapter finding"}
    src_lang = getattr(args, "src", "")
    dst_lang = getattr(args, "dst", "vi")
    src_html = book["entries"][doc].decode("utf-8", errors="replace")
    _, src_blocks = _parse_chapter_blocks(src_html, src_lang)
    dst_soup, dst_blocks = _parse_chapter_blocks(new_html, src_lang)
    if not src_blocks or len(src_blocks) != len(dst_blocks):
        return None, {"mapped": False, "reason": "block count mismatch"}
    src_texts = [" ".join(b.get_text(" ", strip=False).split()) for b in src_blocks]
    dst_texts = [" ".join(b.get_text(" ", strip=False).split()) for b in dst_blocks]
    selected = sorted({f["block"] for f in findings})
    selected_src_text = " ".join(src_texts[idx] for idx in selected)
    chunk_words = getattr(args, "chunk_words", 0) or 0
    chunk_size = getattr(args, "chunk_size", 0) or 0
    if ((chunk_words and _count_words(selected_src_text) > chunk_words)
            or (chunk_size and len(selected_src_text) > chunk_size)):
        return None, {"mapped": False, "reason": "fix selection exceeds chunk limit"}
    sources, tables, src_tokens, dst_tables = [], [], [], []
    for idx in selected:
        src_inner = src_blocks[idx].decode_contents()
        if _SOURCE_MARKER_RE.search(src_inner):
            # marker masking uses extra placeholder ids; let the whole-chapter
            # path handle this rare case so tables stay aligned.
            return None, {"mapped": False, "reason": "marker-like source text"}
        table = {}
        token_text, _ok = protect_inline(src_inner, table)
        dst_table = {}
        dst_token_text, _dok = protect_inline(dst_blocks[idx].decode_contents(), dst_table)
        if _placeholder_ids(token_text) != _placeholder_ids(dst_token_text):
            return None, {"mapped": False, "reason": "placeholder layout differs"}
        sources.append(token_text)
        tables.append(table)
        src_tokens.append(token_text)
        dst_tables.append(dst_table)
    findings_text = format_qa_findings(findings)
    scoped_entries = parse_glossary(glossary_text)
    scoped_gloss = format_glossary_entries(
        glossary_for_chunk(scoped_entries, selected_src_text))
    system = system_prompt(
        getattr(args, "src", "en"), dst_lang, scoped_gloss, cast_text, True,
        instructions_text + QA_BLOCK_FIX_HEADER + findings_text)
    fallback_system = system_prompt(
        getattr(args, "src", "en"), dst_lang, scoped_gloss, cast_text, False,
        instructions_text + QA_BLOCK_FIX_HEADER + findings_text)
    translations = translate_chunk(
        args.model, system, fallback_system, sources, args.temperature,
        args.max_tokens, args.timeout, args.retries, args.provider,
        args.openrouter_delay, args.deepseek_delay)
    cleaned_list = []
    for idx, source_token, cand in zip(selected, src_tokens, translations):
        cleaned, reason = _validate_candidate_text(
            source_token, cand, dst_texts[idx], src_lang, dst_lang)
        if cleaned is None:
            return None, {"mapped": True,
                          "reason": f"block {idx + 1}: {reason}"}
        cleaned_list.append(cleaned)
    for idx, cleaned, dst_table in zip(selected, cleaned_list, dst_tables):
        rewrite_block(dst_blocks[idx], cleaned, dst_table)
    candidate = str(dst_soup)
    ok, reason = _fix_candidate_valid(src_html, candidate)
    if not ok:
        return None, {"mapped": True, "reason": reason}
    return candidate, {"mapped": True, "blocks": len(selected)}


def _retry_technical(book, doc, html, args, glossary_text, cast_text, cast_hint, instructions_text,
                     findings) -> tuple:
    """(better html or None, why not). Asks for the damaged blocks, or the chapter when blocks do not line up."""
    fixed, info = _fix_chapter_blocks(book, doc, html, args, glossary_text, cast_text, instructions_text,
                                      findings)
    src_html = book["entries"][doc].decode("utf-8", errors="replace")
    if fixed is None and not info["mapped"]:
        fixed = translate_document(book, doc, args, glossary_text, cast_text, cast_hint, instructions_text,
                                   qa_findings=format_qa_findings(findings), cache_write=False)
        ok, reason = _fix_candidate_valid(src_html, fixed or "")
        if not ok:
            return None, reason
    if fixed is None:
        return None, info["reason"]
    left = technical_errors(lint_chapter(src_html, fixed, args.src, args.dst))
    if len(left) >= len(findings):
        return None, f"còn {len(left)} lỗi kỹ thuật"
    return fixed, ""


def review_chapter(book, doc, html, args, glossary_text, cast_text, cast_hint, instructions_text) -> tuple:
    """Lint one chapter, retry proven damage once, then save the model's review as a report.

    Returns (html, note, error). The report never changes the translation: about half
    of its findings are wrong, and it cannot tell narration from speech.
    """
    if html is None or not args.cache_dir or args.no_cache:
        return html, "", None
    base = os.path.join(args.cache_dir, doc.replace("/", "__"))
    src_html = book["entries"][doc].decode("utf-8", errors="replace")
    notes = []
    try:
        lint = lint_chapter(src_html, html, args.src, args.dst, glossary_text)
        write_lint_report(args.cache_dir, doc, lint)
        broken = technical_errors(lint)
        # Written once per translation: later damage comes from a hand edit, and
        # translating the chapter again would throw the other edits away.
        first_look = not os.path.exists(base + ".qa_state.json")
        outcome = "không cần"
        if broken and first_look:
            fixed, reason = _retry_technical(book, doc, html, args, glossary_text, cast_text, cast_hint,
                                             instructions_text, broken)
            if fixed:
                _atomic_write_text(base + ".pre-fix.html", html)
                html = fixed
                _atomic_write_text(_doc_cache_path(args.cache_dir, doc), html)
                lint = lint_chapter(src_html, html, args.src, args.dst, glossary_text)
                write_lint_report(args.cache_dir, doc, lint)
            notes.append(f"tự dịch lại {len(broken)} lỗi kỹ thuật" + (f": không nhận, {reason}" if reason else ""))
            outcome = reason or "đã sửa"
        if first_look:
            _write_json(base + ".qa_state.json", {"version": QA_STATE_VERSION, "auto_fix": outcome})
        if lint_high(lint):
            notes.append(f"lint {len(lint_high(lint))} HIGH")
        if args.qa_chapter and not any(os.path.exists(base + end) for end in (".qa.json", ".qa.md")):
            src_text = BeautifulSoup(src_html, "html.parser").get_text("\n")
            dst_text = BeautifulSoup(html, "html.parser").get_text("\n")
            report = qa_review_document(
                src_text, dst_text, glossary_text, cast_text, instructions_text, args.qa_model or args.model,
                args.max_tokens, args.timeout, args.provider, args.openrouter_delay, args.deepseek_delay)
            found = _qa_items(report)
            if found is None:
                # Saving it would mark the chapter as reviewed with 0 errors forever.
                raise ValueError(f"QA answer has no error list: {report[:120]!r}")
            if args.src in ("ja", "zh"):  # quotes leave the readings out
                src_text += "\n" + strip_furigana(src_html).get_text("\n")
            found = [{**f, "quote_found": quote_found(f, src_text, dst_text)} for f in found if isinstance(f, dict)]
            _write_json(base + ".qa.json", {"errors": found})
            high = sum(str(f.get("severity", "")).upper() == "HIGH" for f in found)
            notes.append(f"QA {high} HIGH, {len(found) - high} LOW")
            if max(len(src_text), len(dst_text)) > QA_CHAR_CAP:
                notes.append(f"QA chỉ đọc {QA_CHAR_CAP // 1000} nghìn ký tự đầu")
            write_qa_terms(args.cache_dir, doc, report)
        return html, ", ".join(notes), None
    except (ServerError, BackendRequest, RuntimeError, ValueError, OSError) as e:
        return html, ", ".join(notes), str(e)


def _quote_chars(text: str) -> int:
    return sum(text.count(q) for q in ('"', "“", "”", "«", "»", "「", "」"))
