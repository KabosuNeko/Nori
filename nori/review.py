"""After a chapter is translated: one retry of proven damage, then the model's review as a report."""

from __future__ import annotations

import json
import threading
from pathlib import Path

from nori import model
from nori.cache import BEFORE_RETRY, PAGE, REVIEW, STATE, chapter_file
from nori.check import SENTENCE_END_RE, foreign_scripts, high, lint_chapter, save_lint, technical
from nori.chunks import SCENE_BREAK_RE, count_words
from nori.files import write_json, write_text
from nori.markup import (
    SOURCE_MARKER_RE,
    parse_page,
    placeholder_ids,
    protect_inline,
    restore_sentinels,
    rewrite_block,
    visible_text,
)
from nori.model import BackendError
from nori.support import glossary_notes
from nori.translate import CHUNK_CHARS, Job, strip_fence, system_prompt, translate_chunk, translate_source

REVIEW_PROMPT = (
    "Bạn là chuyên gia QA/QC biên tập tiểu thuyết dịch. Người dùng gửi cặp "
    "SOURCE (ngôn ngữ gốc) và DST (bản dịch tiếng Việt) của MỘT CHƯƠNG.\n"
    "Kiểm tra BẢN DỊCH (DST) và trả về DUY NHẤT một JSON object chứa danh sách các lỗi tìm thấy:\n"
    '{"errors": [\n'
    "  {\n"
    '    "severity": "HIGH" | "LOW",\n'
    '    "type": "LEAK" | "UNTRANSLATED" | "GLOSSARY" | "PRONOUN" | "HALLUCINATION" | "MISTRANSLATION" | "STYLE",\n'
    '    "src": "câu gốc",\n'
    '    "dst": "câu dịch bị lỗi",\n'
    '    "detail": "mô tả ngắn về lỗi"\n'
    "  }\n"
    "]}\n\n"
    'Nếu bản dịch chuẩn xác và không có lỗi nào, trả về đúng: {"errors": []}\n\n'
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
REVIEW_CHARS = 50000  # of each text in one request
REVIEW_TEMPERATURE = 0.1
REVIEW_TOKENS = 8000
BLOCK_RETRY_HEADER = (
    "\n\nLỖI QA CẦN SỬA (chỉ sửa các block được gửi trong JSON b; dịch lại đúng "
    "các block này và sửa dứt điểm từng lỗi, giữ nguyên mọi thứ khác, giữ nguyên "
    "placeholder [[#N ...]] và token [[tag]]...[[/tag]]):\n"
)
_QUOTES = '"“”«»「」'
TERMS_FILE = "qa_terms.txt"
_TERM_TYPES = {"UNTRANSLATED", "GLOSSARY", "LEAK", "PRONOUN"}
_TERMS_LOCK = threading.Lock()


def review_chapter(job: Job, doc: str, html: str, ask_model: bool = True) -> tuple[str, list[str]]:
    """(page, notes for the log). Raises BackendError when the model cannot be reached.

    The report never changes the translation: about half of its findings are wrong,
    and it cannot tell narration from speech.
    """
    notes = []
    findings = lint_chapter(job.source(doc), html, job.src, job.support.glossary)
    save_lint(job.cache_dir, doc, findings)
    state = chapter_file(job.cache_dir, doc, STATE)
    if not state.exists():
        # Decided once per translation: later damage comes from a hand edit, and
        # translating the chapter again would throw the other edits away.
        outcome = "không cần"
        broken = technical(findings)
        if broken:
            fixed, outcome = retry_damage(job, doc, html, broken)
            notes.append(f"tự dịch lại {len(broken)} lỗi kỹ thuật: {outcome}")
            if fixed:
                write_text(chapter_file(job.cache_dir, doc, BEFORE_RETRY), html)
                html = fixed
                write_text(chapter_file(job.cache_dir, doc, PAGE), html)
                findings = lint_chapter(job.source(doc), html, job.src, job.support.glossary)
                save_lint(job.cache_dir, doc, findings)
        write_json(state, {"auto_retry": outcome})
    if high(findings):
        notes.append(f"lint {len(high(findings))} HIGH")
    report = chapter_file(job.cache_dir, doc, REVIEW)
    if ask_model and saved_errors(job.cache_dir, doc) is None:
        found, unreviewed = ask_review(job, doc, html)
        write_json(report, {"errors": found, **({"unreviewed": unreviewed} if unreviewed else {})})
        collect_terms(job.cache_dir, doc, found)
        count = len(high_errors(found))
        notes.append(f"QA {count} HIGH, {len(found) - count} LOW")
        if unreviewed:
            notes.append(unreviewed)
    return html, notes


# The one automatic retry


def retry_damage(job: Job, doc: str, html: str, broken: list) -> tuple[str | None, str]:
    """(better page or None, what happened)."""
    problems = "\n".join(f"- [{f.type}] {f.src} => {f.dst} ({f.detail})" for f in broken)
    soup, blocks = parse_page(html, job.src)
    _, source_blocks = parse_page(job.source(doc), job.src)
    damaged = sorted({f.block for f in broken if f.block is not None})
    text = " ".join(source_blocks[i].get_text(" ") for i in damaged if i < len(source_blocks))
    if (
        len(blocks) == len(source_blocks)
        and all(f.block is not None for f in broken)
        and len(text) <= CHUNK_CHARS
        and count_words(text) <= model.PROVIDERS[job.backend.provider].chunk_words
        and all(_same_placeholders(source_blocks[i], blocks[i]) for i in damaged)
    ):
        refused = _retry_blocks(
            job, job.support.cast.full(job.number(doc)), damaged, source_blocks, blocks, problems, text
        )
        if refused:
            return None, f"không nhận, {refused}"
        fixed = str(soup)
    else:
        fixed = translate_source(job, doc, problems)
    left = technical(lint_chapter(job.source(doc), fixed or "", job.src))
    if len(left) >= len(broken):
        return None, f"không nhận, còn {len(left)} lỗi"
    return fixed, f"còn {len(left)} lỗi" if left else "đã sửa"


def _same_placeholders(source, translated) -> bool:
    """Marker-like words of the book take placeholder numbers too, which would shift the others."""
    ids = [placeholder_ids(protect_inline(block.decode_contents(), {})[0]) for block in (source, translated)]
    return ids[0] == ids[1] and not SOURCE_MARKER_RE.search(source.decode_contents())


def _retry_blocks(
    job: Job, cast: str, damaged: list, source_blocks: list, blocks: list, problems: str, text: str
) -> str:
    """Rewrite the damaged blocks in place; why not, when any answer is unusable (then nothing changes)."""
    glossary = glossary_notes(job.support.glossary, text)
    instructions = job.support.instructions + BLOCK_RETRY_HEADER + problems
    system, plain_system = (
        system_prompt(job.src, cast, instructions, json_mode=mode, glossary=glossary) for mode in (True, False)
    )
    sources = [protect_inline(source_blocks[i].decode_contents(), {})[0] for i in damaged]
    answers = translate_chunk(job.backend, system, plain_system, sources)
    for i, source, answer in zip(damaged, sources, answers, strict=True):
        reason = refuse_answer(source, answer, visible_text(blocks[i].get_text(" ")))
        if reason:
            return f"khối {i + 1}: {reason}"
    for i, answer in zip(damaged, answers, strict=True):
        table = {}
        protect_inline(blocks[i].decode_contents(), table)
        rewrite_block(blocks[i], answer.strip(), table)
    return ""


def refuse_answer(source: str, answer: str, before: str) -> str:
    """Why a retried block must not replace `before`; '' when it may."""
    text = visible_text(answer)
    if not text:
        return "trống"
    if placeholder_ids(answer) != placeholder_ids(source):
        return "lệch ảnh hoặc xuống dòng"
    if not restore_sentinels(answer)[1]:
        return "thẻ không đủ cặp"
    if foreign_scripts(text):
        return "còn chữ gốc"
    if len(before) >= 20 and not 0.3 * len(before) <= len(text) <= 3 * len(before):
        return "dài ngắn bất thường"
    if any(q in before for q in _QUOTES) and not any(q in text for q in _QUOTES):
        return "mất ngoặc kép"
    if SCENE_BREAK_RE.match(before) and not SCENE_BREAK_RE.match(text):
        return "mất ngắt cảnh"
    if SENTENCE_END_RE.search(visible_text(source)) and not SENTENCE_END_RE.search(text):
        return "mất dấu kết câu"
    return ""


# The model's review


def ask_review(job: Job, doc: str, html: str) -> tuple[list[dict], str]:
    """(findings, what was not reviewed or ''). A finding has `quote_found`: False means the model made the quote up."""
    pages = [parse_page(job.source(doc)), parse_page(html)]
    texts = [soup.get_text("\n") for soup, _ in pages]
    parts, unreviewed = review_parts(texts, *([block.get_text("\n") for block in blocks] for _, blocks in pages))
    cast = job.support.cast.full(job.number(doc))
    support = [
        f"{name}:\n{text}"
        for name, text in (
            ("GLOSSARY", job.support.glossary_text),
            ("CAST", cast + "\n" if cast else ""),
            ("INSTRUCTIONS", job.support.instructions),
        )
        if text
    ]
    found = []
    for source, translation in parts:
        user = "\n\n".join([f"SOURCE:\n{source}", f"DST (bản dịch):\n{translation}", *support])
        answer = model.ask(
            job.backend, REVIEW_PROMPT, user, temperature=REVIEW_TEMPERATURE, max_tokens=REVIEW_TOKENS, json_mode=True
        )
        errors = read_errors(answer)
        if errors is None:
            # Saving it would mark the chapter as reviewed with 0 errors forever.
            raise BackendError(f"QA trả lời không có danh sách lỗi: {answer[:120]!r}")
        found += errors
    if job.src in ("ja", "zh"):  # the model quotes without the readings
        texts[0] += "\n" + parse_page(job.source(doc), job.src)[0].get_text("\n")
    return [{**error, "quote_found": quote_found(error, *texts)} for error in found], unreviewed


def review_parts(texts: list, source_blocks: list, blocks: list) -> tuple[list[tuple[str, str]], str]:
    """([(source, translation)], what is left out or ''): a long chapter is cut between blocks, both sides alike.

    A block is never cut, so one longer than REVIEW_CHARS makes a part of its own.
    """
    if max(map(len, texts)) <= REVIEW_CHARS:
        return [tuple(texts)], ""
    if len(source_blocks) != len(blocks):
        cut = tuple(text if len(text) <= REVIEW_CHARS else text[:REVIEW_CHARS] + "\n...(truncated)" for text in texts)
        return [cut], (
            f"chưa QA sau ký tự {REVIEW_CHARS} vì số khối lệch "
            f"(bản gốc {len(texts[0])}, bản dịch {len(texts[1])} ký tự)"
        )
    parts = [([], [])]
    for pair in zip(source_blocks, blocks, strict=True):
        grown = [len("\n".join([*side, text])) for side, text in zip(parts[-1], pair, strict=True)]
        if parts[-1][0] and max(grown) > REVIEW_CHARS:
            parts.append(([], []))
        for side, text in zip(parts[-1], pair, strict=True):
            side.append(text)
    return [("\n".join(source), "\n".join(translation)) for source, translation in parts], ""


def read_errors(answer: str) -> list[dict] | None:
    """{"errors": [...]} or a bare list; None for anything else."""
    try:
        errors = json.loads(strip_fence(answer))
    except ValueError:
        return None
    if isinstance(errors, dict):
        errors = errors.get("errors")
    return [e for e in errors if isinstance(e, dict)] if isinstance(errors, list) else None


def high_errors(errors: list) -> list[dict]:
    return [e for e in errors if str(e.get("severity")).upper() == "HIGH"]


def saved_errors(cache_dir: Path, doc: str) -> list[dict] | None:
    """The saved review of a chapter; None when it was never reviewed."""
    path = chapter_file(cache_dir, doc, REVIEW)
    return read_errors(path.read_text(encoding="utf-8")) or [] if path.exists() else None


def quote_found(error: dict, source: str, translation: str) -> bool:
    quotes = [(str(error.get(key) or "").strip(), text) for key, text in (("src", source), ("dst", translation))]
    return any(quote for quote, _ in quotes) and all(_contains(text, quote) for quote, text in quotes if quote)


def _contains(text: str, quote: str) -> bool:
    """Same words; models change dashes and quote marks while quoting, so a longer quote may differ in those."""
    text, quote = (" ".join(t.split()).casefold() for t in (text, quote))
    if quote in text:
        return True
    text, quote = ("".join(c for c in t if c.isalnum() or c == " ") for t in (text, quote))
    text, quote = " ".join(text.split()), " ".join(quote.split())
    return len(quote) >= 8 and quote in text


def collect_terms(cache_dir: Path, doc: str, errors: list) -> None:
    """Add the findings about words to qa_terms.txt: candidates for the glossary, not entries."""
    rows = [
        f"{e['type']}\t{e['src']}\t{e.get('dst') or ''}\t{e.get('detail') or ''}"
        for e in errors
        if str(e.get("type")).upper() in _TERM_TYPES and e.get("src")
    ]
    path = Path(cache_dir, TERMS_FILE)
    with _TERMS_LOCK:
        known = (
            path.read_text(encoding="utf-8").splitlines()
            if path.exists()
            else ["# QA findings cần cân nhắc cho glossary (type\tsrc\tdst\tdetail)"]
        )
        new = [row for row in dict.fromkeys(rows) if row not in known]
        if new:
            write_text(path, "\n".join([*known, f"# {doc}", *new]) + "\n")
