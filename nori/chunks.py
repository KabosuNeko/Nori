"""Group the blocks of a chapter into requests, and split a block too long for one."""

from __future__ import annotations

import re

from bs4 import NavigableString

from nori.markup import INLINE_TAGS, is_hidden

CJK_RE = re.compile(r"[\u3040-\u30ff\u3400-\u9fff\uf900-\ufaff]")
# Sentence-ending punctuation: cutting at these boundaries keeps every chunk
# starting/ending on a whole sentence, so the model never loses context to a
# sentence split across two requests.
_SENT_END_RE = re.compile(r"[.!?。！？…»\"'”’)\]]$")


def count_words(text: str) -> int:
    """Approximate word count for chunk limits: whitespace-separated non-CJK
    tokens plus each CJK character counts as one word (CJK text has no
    spaces, so split() alone would undercount a whole sentence as a word)."""
    return sum(1 for tok in text.split() if not CJK_RE.search(tok)) + len(CJK_RE.findall(text))


def _split_tag_parts(tag, soup, max_chars: int, max_words: int) -> list:
    """Split one tag into same-tag parts bounded by both limits.

    Text is cut between words (sentence boundary first). An inline subtree
    that alone blows a limit is split recursively, so a long italic letter or
    span-wrapped passage cannot become one oversized request.
    """
    parts = []
    cur = soup.new_tag(tag.name)
    cur.attrs = dict(tag.attrs)
    cur_len = cur_w = 0

    def flush():
        nonlocal cur, cur_len, cur_w
        parts.append(cur)
        cur = soup.new_tag(tag.name)
        cur.attrs = dict(tag.attrs)
        cur_len = cur_w = 0

    def add_text(text):
        nonlocal cur_len, cur_w
        if cur_len and (cur_len >= max_chars or (max_words and cur_w >= max_words)):
            flush()
        while text:
            words = text.split(" ")
            limit_w = max_words - cur_w if (max_words and cur_w) else (max_words or 10**9)
            limit_c = max(1, max_chars - cur_len)
            if len(words) == 1 and (len(words[0]) > limit_c or count_words(words[0]) > limit_w):
                # Whitespace-free text (CJK) splits(" ") into one giant
                # "word"; cut it by characters, preferring the last
                # sentence-ending mark inside the window.
                n_cut = max(1, min(limit_w, limit_c))
                ends = [mm.end() for mm in re.finditer(r"[。！？….!?]", words[0][:n_cut])]
                if ends:
                    n_cut = ends[-1]
                cur.append(words[0][:n_cut])
                cur_len += n_cut
                cur_w += n_cut
                text = words[0][n_cut:]
            else:
                take, best = 0, 0
                acc_w = acc_c = 0
                for wd in words:
                    nw = acc_w + count_words(wd)
                    nc = acc_c + (1 if acc_c else 0) + len(wd)
                    if (acc_w and nw > limit_w) or nc > limit_c:
                        break
                    acc_w, acc_c = nw, nc
                    take += 1  # noqa: SIM113  it also stays 0 when the first word does not fit
                    if _SENT_END_RE.search(wd):
                        best = take
                if best:
                    # Cut at the last whole sentence inside the limit
                    # instead of mid-sentence, so no sentence is split
                    # across two requests (context stays intact).
                    take = best
                    acc_w = acc_c = 0
                    for wd in words[:take]:
                        acc_w += count_words(wd)
                        acc_c += (1 if acc_c else 0) + len(wd)
                if take == 0:
                    take = 1
                    acc_w, acc_c = count_words(words[0]), len(words[0])
                cur.append(" ".join(words[:take]))
                cur_len += acc_c + 1
                cur_w += acc_w
                text = " ".join(words[take:])
            if not text:
                break
            flush()

    for child in list(tag.children):
        if isinstance(child, str):
            if not is_hidden(child):
                add_text(child)
            continue
        child_text = child.get_text(" ", strip=False)
        child_len = len(child_text)
        child_w = count_words(child_text)
        if child.name in INLINE_TAGS and (child_len > max_chars or (max_words and child_w > max_words)):
            for part in _split_tag_parts(child, soup, max_chars, max_words):
                part_len = len(part.get_text(" ", strip=False))
                part_w = count_words(part.get_text(" ", strip=False))
                if cur_len and (cur_len + part_len > max_chars or (max_words and cur_w + part_w > max_words)):
                    flush()
                cur.append(part)
                cur_len += part_len
                cur_w += part_w
            continue
        if cur_len and (cur_len + child_len > max_chars or (max_words and cur_w + child_w > max_words)):
            flush()
        cur.append(child)
        cur_len += child_len
        cur_w += child_w
    if cur.contents and (cur.get_text(" ", strip=True) or cur.find_all(True)):
        parts.append(cur)
    if not parts:
        parts.append(cur)
    return parts


def _split_block(block, soup, max_chars: int, max_words: int) -> list:
    """Split one oversized block into same-tag parts spliced into the soup."""
    parts = _split_tag_parts(block, soup, max_chars, max_words)
    block.insert_after(*parts)
    block.decompose()
    for part in parts[1:]:
        part.split_from = parts[0]
    return parts


def rejoin_split_blocks(soup) -> None:
    """Undo _split_block once every part is translated."""
    for part in soup.find_all(True):
        first = part.__dict__.get("split_from")
        if first is not None:
            first.append(" ")
            first.extend(list(part.contents))
            part.decompose()


SCENE_BREAK_RE = re.compile(r"^(?:[\s*＊※~〜◇◆□■\-—–=+._]|\.\s*){3,}$")


def is_scene_break(block) -> bool:
    if getattr(block, "name", "").lower() == "hr":
        return True
    text = block.get_text(" ", strip=True) if hasattr(block, "get_text") else str(block)
    return bool(text) and bool(SCENE_BREAK_RE.match(text.strip()))


def _next_element_sibling(node):
    sib = node.next_sibling
    while sib is not None and isinstance(sib, NavigableString) and not str(sib).strip():
        sib = sib.next_sibling
    return sib


def _followed_by_scene_break(block) -> bool:
    """True when an <hr>, '* * *' divider or illustration sits right after
    `block`; the chunk ends there so the next scene/POV starts fresh."""
    if not hasattr(block, "next_sibling"):
        return False
    sib = _next_element_sibling(block)
    if sib is None:
        return False
    if getattr(sib, "name", "") in (None, ""):
        # a bare text divider ("* * *") directly in a container
        return is_scene_break(str(sib))
    if getattr(sib, "name", "").lower() in ("img", "svg", "figure"):
        return True
    return is_scene_break(sib)


def build_chunks(blocks: list, max_chars: int, max_words: int = 0, soup=None) -> list[list]:
    """Group blocks into chunks bounded by max_chars and (if >0) max_words.

    Both limits apply; a chunk closes when adding the next block would exceed
    either, or when the next sibling is a scene divider / <hr> so a POV or
    scene change never shares one request. A single block already above a
    limit is split into same-tag parts (needs `soup`) so no request ever
    exceeds them, even for one huge paragraph. The word limit is what bounds
    CJK sources, where every character counts as a word.
    """
    chunks, cur, cur_len, cur_words = [], [], 0, 0
    for b in blocks:
        n = len(b.get_text(" ", strip=False))
        w = count_words(b.get_text(" ", strip=False))
        if is_scene_break(b) and not cur and chunks:
            # Keep the divider with the scene it closes instead of sending it
            # as a standalone request (the previous block already closed the
            # chunk because it is followed by a divider).
            chunks[-1].append(b)
            continue
        if (n > max_chars or (max_words and w > max_words)) and soup is not None:
            if cur:
                chunks.append(cur)
                cur, cur_len, cur_words = [], 0, 0
            for part in _split_block(b, soup, max_chars, max_words):
                chunks.append([part])
            continue
        if cur and (cur_len + n > max_chars or (max_words and cur_words + w > max_words)):
            chunks.append(cur)
            cur, cur_len, cur_words = [], 0, 0
        cur.append(b)
        cur_len += n
        cur_words += w
        if _followed_by_scene_break(b) or is_scene_break(b):
            chunks.append(cur)
            cur, cur_len, cur_words = [], 0, 0
    if cur:
        chunks.append(cur)
    return chunks
