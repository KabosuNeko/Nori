"""Group the blocks of a chapter into requests, and split a block too long for one."""

from __future__ import annotations

import re

from bs4 import BeautifulSoup, NavigableString, Tag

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


def _measure(node) -> tuple[int, int]:
    text = node.get_text(" ")
    return len(text), count_words(text)


def _cut(text: str, max_chars: int, max_words: int) -> tuple[str, str]:
    """(what fits, the rest), cut after the last whole sentence that fits, else between words."""
    words = text.split(" ")
    if len(words) == 1 and (len(text) > max_chars or count_words(text) > max_words):
        # Japanese and Chinese have no spaces to cut at.
        window = text[: min(max_chars, max_words)]
        ends = [m.end() for m in re.finditer(r"[。！？….!?]", window)]
        at = ends[-1] if ends else len(window)
        return text[:at], text[at:]
    length = count = 0
    fitting = 1  # a word too long for the limit goes alone
    sentence = 0
    for taken, word in enumerate(words, 1):
        length += bool(length) + len(word)
        if (count and count + count_words(word) > max_words) or length > max_chars:
            break
        count += count_words(word)
        fitting = taken
        if _SENT_END_RE.search(word):
            sentence = taken
    taken = sentence or fitting
    return " ".join(words[:taken]), " ".join(words[taken:])


def _split_tag(tag: Tag, soup: BeautifulSoup, max_chars: int, max_words: int) -> list[Tag]:
    """The content of `tag` in copies of it that each stay inside both limits.

    An inline tag too long by itself is split the same way, so a long letter in
    italics does not become one oversized request.
    """
    parts = []
    length = count = 0

    def new_part():
        nonlocal length, count
        parts.append(soup.new_tag(tag.name, attrs=dict(tag.attrs)))
        length = count = 0

    new_part()
    for child in list(tag.children):
        if isinstance(child, str):
            rest = "" if is_hidden(child) else str(child)
            if rest and length and (length >= max_chars or count >= max_words):
                new_part()
            while rest:
                piece, rest = _cut(rest, max(1, max_chars - length), max_words - count)
                parts[-1].append(piece)
                length += len(piece.lstrip(" ")) + 1
                count += count_words(piece)
                if rest:
                    new_part()
            continue
        chars, words = _measure(child)
        too_long = child.name in INLINE_TAGS and (chars > max_chars or words > max_words)
        for piece in _split_tag(child, soup, max_chars, max_words) if too_long else [child]:
            chars, words = _measure(piece)
            if length and (length + chars > max_chars or count + words > max_words):
                new_part()
            parts[-1].append(piece)
            length += chars
            count += words
    if len(parts) > 1 and not (parts[-1].get_text(strip=True) or parts[-1].find(True)):
        parts.pop()
    return parts


def _split_block(block: Tag, soup: BeautifulSoup, max_chars: int, max_words: int) -> list[Tag]:
    """Split one oversized block into same-tag parts spliced into the soup."""
    parts = _split_tag(block, soup, max_chars, max_words)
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
    max_words = max_words or 10**9
    chunks, cur, cur_len, cur_words = [], [], 0, 0
    for b in blocks:
        n, w = _measure(b)
        if is_scene_break(b) and not cur and chunks:
            # Keep the divider with the scene it closes instead of sending it
            # as a standalone request (the previous block already closed the
            # chunk because it is followed by a divider).
            chunks[-1].append(b)
            continue
        if (n > max_chars or w > max_words) and soup is not None:
            if cur:
                chunks.append(cur)
                cur, cur_len, cur_words = [], 0, 0
            for part in _split_block(b, soup, max_chars, max_words):
                chunks.append([part])
            continue
        if cur and (cur_len + n > max_chars or cur_words + w > max_words):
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
