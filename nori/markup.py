"""Chapter HTML to text the model can translate, and back without losing a tag."""

from __future__ import annotations

import collections
import copy
import re
import warnings

from bs4 import BeautifulSoup, MarkupResemblesLocatorWarning, NavigableString
from bs4.element import CData, PreformattedString

from nori.epub import Book

# A paragraph that is only a web address is still a paragraph.
warnings.filterwarnings("ignore", category=MarkupResemblesLocatorWarning)
INLINE_TAGS = (
    "a",
    "i",
    "em",
    "b",
    "strong",
    "u",
    "sup",
    "sub",
    "ruby",
    "rt",
    "rp",
    "span",
    "code",
    "small",
    "big",
    "s",
    "strike",
    "del",
    "ins",
    "q",
    "cite",
    "mark",
    "abbr",
    "dfn",
    "kbd",
    "samp",
    "var",
    "tt",
    "time",
    "bdi",
    "bdo",
)
# `id` is kept on every inline tag: it may be the target of a note link.
KEEP_ATTRS = {
    "a": ("href", "id", "name", "title", "epub:type"),
    "span": ("id", "class"),
}
# Elements that carry no translatable text of their own and must not be rebuilt
# from model output: the model gets an opaque [[#N tag]] placeholder and the
# ORIGINAL node is re-inserted by rewrite_block(). Sending the markup instead
# would let the model rewrite a src/href (broken image) and would let the
# in-place rewrite delete anything it could not round-trip (<br> glued two
# lines, <img>/<svg> vanished).
ATOMIC_TAGS = ("br", "wbr", "hr", "img", "svg", "math", "audio", "video", "object", "iframe", "embed", "canvas")
# Placeholder the model sees, and the private-use pair it is swapped for while
# the block text runs through restore/sanitize (PUA chars survive parsing and
# cannot appear in a novel, so nothing else is ever mistaken for one).
PLACEHOLDER_RE = re.compile(r"\[\[#(\d+)[^\]]*\]\]")
_PLACE_HOLD = re.compile("\ue000(\\d+)\ue001")
# Literal "[[" / "]]" in the source are swapped for these PUA markers before
# tokenising (they would otherwise collide with the sentinel syntax) and swapped
# back by rewrite_block, so a paragraph that uses brackets keeps both its text
# and its atomic tags.
_LIT_OPEN = "\ue002"
_LIT_CLOSE = "\ue003"
TOKEN_RE = re.compile(r"\[\[([a-z]+)([^\]]*)\]\](.*?)\[\[/\1\]\]", re.DOTALL)
TAG_TOKEN_RE = re.compile(r"\[\[/?[a-z]+[^\]]*\]\]")
TOKEN_OPEN_RE = re.compile(r"\[\[([a-z]+)[^\]]*\]\]")
BLOCK_TAGS = (
    "p",
    "h1",
    "h2",
    "h3",
    "h4",
    "h5",
    "h6",
    "li",
    "blockquote",
    "td",
    "th",
    "caption",
    "dt",
    "dd",
    "figcaption",
    "summary",
    "pre",
)
# Layout containers that may hold bare text next to nested blocks (scraped
# EPUBs often do). They are not yieldable blocks themselves, so their bare text
# is wrapped in <p> first or it would never be sent to the model.
_CONTAINER_TAGS = ("body", "section", "article", "aside", "header", "footer", "main", "nav", "div")
# Never translatable; also act as run boundaries so their code/CSS is not
# accidentally wrapped and sent to the model.
_SKIP_TAGS = ("script", "style", "template", "head", "title", "meta", "link")


def _is_hidden(node) -> bool:
    """Comments and processing instructions are str nodes too, but not prose."""
    return isinstance(node, PreformattedString) and not isinstance(node, CData)


def _wrap_orphan_text(soup: BeautifulSoup) -> None:
    """Wrap bare text runs of a layout container into <p> blocks.

    A leaf <div> is left alone (the div fallback in iter_blocks yields it
    whole); every other container wraps each run of phrasing content between
    its nested blocks, so text sitting directly in <body>/<div> is translated
    instead of being skipped.
    """

    def is_block(node) -> bool:
        name = getattr(node, "name", None)
        if name is None:
            return False
        if name in _SKIP_TAGS or name in BLOCK_TAGS or name in _CONTAINER_TAGS:
            return True
        # Structured wrappers that are not block tags themselves (ol, table,
        # figure, tr, ...) also close a run of phrasing content.
        return node.find((*BLOCK_TAGS, "div")) is not None

    for tag in soup.find_all(_CONTAINER_TAGS):
        if tag.name == "div" and not tag.find((*BLOCK_TAGS, "div")):
            continue  # leaf div: yielded by the div fallback below
        run = []
        runs = []
        for child in list(tag.children):
            if is_block(child):
                if run:
                    runs.append(run)
                    run = []
            else:
                run.append(child)
        if run:
            runs.append(run)
        for run in runs:
            if not "".join(c if isinstance(c, str) else c.get_text() for c in run if not _is_hidden(c)).strip():
                continue
            p = soup.new_tag("p")
            run[0].insert_before(p)
            for child in run:
                p.append(child)


def iter_blocks(soup: BeautifulSoup):
    """Yield every piece of block text exactly once.

    A wrapper that only holds other blocks (blockquote>p, li>p, td>p) is not
    yielded — its inner blocks are. Otherwise the same paragraph would be sent
    to the model twice (once inside the wrapper, once on its own) and the inner
    tag would be destroyed by the in-place rewrite of the wrapper. A wrapper
    that also carries its own text (`<li>label<p>desc</p></li>`) is yielded
    instead, and then its nested blocks are skipped for the same reason.
    """
    _wrap_orphan_text(soup)
    blocks = (*BLOCK_TAGS, "div")
    covered = set()
    for tag in soup.find_all(blocks):
        if any(id(a) in covered for a in tag.parents):
            continue
        if tag.find(blocks) and (
            tag.name == "div" or not any(isinstance(c, str) and not _is_hidden(c) and c.strip() for c in tag.contents)
        ):
            # Its label may sit in an inline tag (nested TOC: li > a + ol); yield
            # that tag alone so the nested list keeps its structure.
            for child in tag.find_all(INLINE_TAGS, recursive=False):
                if child.get_text().strip() and not child.find(blocks):
                    yield child
            continue
        if tag.get_text(" ", strip=False).strip():
            covered.add(id(tag))
            yield tag


def strip_furigana(soup: BeautifulSoup) -> None:
    """Drop ruby readings and keep the base text.

    shortcut: the reading of a name is lost too; keep <rt> for glossary names if a
    name ever comes out wrong because of it.
    """
    for tag in soup.find_all(["rt", "rp"]):
        tag.decompose()
    for tag in soup.find_all("ruby"):
        tag.unwrap()
    # Per-kanji ruby leaves "佐" and "藤" as separate strings; get_text(" ") would
    # read "佐 藤" and no glossary term would match.
    soup.smooth()


def _esc_attr(value) -> str:
    """HTML-escape one attribute value so quotes and brackets cannot break the
    sentinel token (the regex stops at the first ']' and the restored tag is
    parsed by BeautifulSoup again)."""
    return (
        str(value)
        .replace("&", "&amp;")
        .replace('"', "&quot;")
        .replace("<", "&lt;")
        .replace(">", "&gt;")
        .replace("[", "&#91;")
        .replace("]", "&#93;")
    )


_SVG_RE = re.compile(r"<(?:\w+:)?svg\b.*?</(?:\w+:)?svg\s*>", re.DOTALL | re.IGNORECASE)
_SVG_NAME_RE = re.compile(r"""(</?(?:\w+:)?)([A-Za-z]+)(?=[\s/>])|(\s)([A-Za-z]+)(?=\s*=\s*["'])""")


def restore_svg_case(markup: str, source: str) -> str:
    """Put back names such as viewBox: the HTML parser lowercases them and the drawing breaks."""
    names = {
        name.lower(): name
        for svg in _SVG_RE.findall(source)
        for m in _SVG_NAME_RE.finditer(svg)
        for name in [m[2] or m[4]]
        if name != name.lower()
    }
    if not names:
        return markup

    def name(m):
        found = m[2] or m[4]
        return (m[1] or m[3]) + names.get(found.lower(), found)

    return _SVG_RE.sub(lambda svg: _SVG_NAME_RE.sub(name, svg[0]), markup)


def normalize_inline_styles(book: Book) -> int:
    """Turn <span style> italics and bold into <i>/<b>, in memory, before translation.

    Tokens carry no style attribute, so emphasis written this way would vanish,
    and spans that only set a size would each cost the model a token pair.
    Done once on load so every path (translation, QA, lint) compares
    the same source. Returns the number of pages changed.
    """
    changed = 0
    for name in dict.fromkeys(book.spine):
        data = book.entries.get(name)
        if data is None or not re.search(rb"<span\b[^>]*\sstyle\s*=", data, re.IGNORECASE):
            continue
        soup = BeautifulSoup(data, "html.parser")
        for span in soup.find_all("span", style=True):
            style = str(span.attrs.pop("style")).lower()
            italic = re.search(r"font-style\s*:\s*(?:italic|oblique)", style)
            # A one-letter bold span is a drop cap, not emphasis.
            bold = re.search(r"font-weight\s*:\s*(?:bold|[6-9]00)", style) and len(span.get_text(strip=True)) > 1
            for tag in [t for t, on in (("i", italic), ("b", bold)) if on]:
                inner = soup.new_tag(tag)
                for child in list(span.contents):
                    inner.append(child)
                span.append(inner)
            if not span.attrs:
                span.unwrap()
        soup.smooth()
        book.entries[name] = restore_svg_case(str(soup), data.decode("utf-8", errors="replace")).encode("utf-8")
        changed += 1
    return changed


def protect_node(node, table: dict) -> str:
    """Recursively convert one DOM node into text with inline tokens.

    Inline tags become [[tag attr=".."]]...[[/tag]] so nesting (ruby, a>img,
    spans) survives; an atomic tag (img/br/svg/...) becomes a [[#N tag]]
    placeholder and the node is kept in `table` for rewrite_block() to put back
    verbatim; everything else keeps its text but loses the tag.
    """
    if isinstance(node, str):
        return "" if _is_hidden(node) else node
    name = node.name.lower()
    if name in ATOMIC_TAGS:
        idx = len(table)
        table[idx] = node
        return f"[[#{idx} {name}]]"
    if name in INLINE_TAGS:
        parts = []
        for k, v in node.attrs.items():
            if k not in KEEP_ATTRS.get(name, ("id",)):
                continue
            # BeautifulSoup stores class/rel as lists -> join to one value.
            if isinstance(v, list):
                v = " ".join(v)
            parts.append(f' {k}="{_esc_attr(v)}"')
        inner = "".join(protect_node(c, table) for c in node.contents)
        return f"[[{name}{''.join(parts)}]]{inner}[[/{name}]]"
    inner = "".join(protect_node(c, table) for c in node.contents)
    if node.get("id"):  # the tag goes, but a link may point here
        return f'[[span id="{_esc_attr(node["id"])}"]]{inner}[[/span]]'
    return inner


def protect_inline(inner_html: str, table: dict | None = None) -> tuple[str, bool]:
    """Replace inline tag pairs with [[tag attr=".."]]...[[/tag]] tokens and
    atomic tags with [[#N tag]] placeholders.

    `table` collects the atomic nodes (index -> node) so the caller can put the
    originals back; a throwaway table is used when the caller passes none.
    Returns (text, ok). ok=False means the source contained [[ or ]] and those
    characters were escaped (rewrite_block() restores them).
    """
    soup = BeautifulSoup(inner_html, "html.parser")
    collision = "[[" in inner_html or "]]" in inner_html
    if collision:
        for node in soup.find_all(string=True):
            if not _is_hidden(node) and ("[[" in node or "]]" in node):
                node.replace_with(node.replace("[[", _LIT_OPEN).replace("]]", _LIT_CLOSE))
    if table is None:
        table = {}
    return "".join(protect_node(c, table) for c in soup.contents), not collision


def restore_sentinels(text: str) -> tuple[str, bool]:
    """Convert [[attr]]...[[/tag]] tokens back into real tags.

    Runs repeatedly until stable so nested tokens (ruby>rt, a>span) are all
    unwound. Returns (html, ok); ok=False when the token balance is broken so
    the caller can retry the chunk or drop the formatting.
    """
    opens = TOKEN_OPEN_RE.findall(text)
    closes = re.findall(r"\[\[/([a-z]+)\]\]", text)
    if len(opens) != len(closes):
        return text, False

    def repl(m):
        attrs = m.group(2).strip()
        return f"<{m.group(1)}{(' ' + attrs) if attrs else ''}>{m.group(3)}</{m.group(1)}>"

    prev = None
    while prev != text:
        prev = text
        text = TOKEN_RE.sub(repl, text)
    if TOKEN_OPEN_RE.search(text) or re.search(r"\[\[/([a-z]+)\]\]", text):
        return text, False
    return text.replace("[[", "").replace("]]", ""), True


def sanitize_inner(html_str: str):
    """Parse translated inner HTML; keep only allowed inline tags and whitelist
    attributes. Everything else is unwrapped to its text.

    Returns a list of BeautifulSoup nodes ready to append into a block.
    """
    soup = BeautifulSoup(html_str, "html.parser")
    for tag in soup.find_all(True):
        name = tag.name.lower()
        if name in INLINE_TAGS:
            keep = KEEP_ATTRS.get(name, ("id",))
            for attr in list(tag.attrs):
                if attr not in keep:
                    del tag[attr]
        else:
            tag.unwrap()
    return list(soup.contents)


def _copy_table_node(node):
    if isinstance(node, NavigableString):
        return NavigableString(str(node))
    return copy.copy(node)


def _splice_placeholders(node, table: dict) -> None:
    """Replace the PUA placeholder markers inside `node` with the original
    atomic nodes (copies, so a doubled placeholder yields two nodes)."""
    for child in list(node.children):
        if isinstance(child, str):
            if "\ue000" not in child:
                continue
            for i, part in enumerate(_PLACE_HOLD.split(child)):
                if i % 2:
                    orig = table.get(int(part))
                    if orig is not None:
                        child.insert_before(_copy_table_node(orig))
                elif part:
                    child.insert_before(NavigableString(part))
            child.extract()
        else:
            _splice_placeholders(child, table)


# Marker prefixes the application injects as instructions. Any identical text
# inside the novel is masked behind an opaque placeholder before sending, so a
# source paragraph can never spoof a rule or get stripped from the output.
SOURCE_MARKER_RE = re.compile(r"\[(HƯỚNG DẪN XƯNG HÔ|NGỮ CẢNH TRƯỚC):", re.IGNORECASE)


def protect_source_markers(text: str, table: dict) -> str:
    def repl(match):
        idx = len(table)
        table[idx] = NavigableString(match.group(0))
        return f"[[#{idx} text]]"

    return SOURCE_MARKER_RE.sub(repl, text)


def mask_source_markers(text: str) -> str:
    return SOURCE_MARKER_RE.sub(lambda m: "(" + m.group(1) + ":", text)


# "<Level Up>" or "<B> rank" in a novel is prose: only a "<" that opens or closes
# a real lowercase tag may reach the HTML parser, which would drop the rest.
_LITERAL_LT_RE = re.compile(
    rf"<(?!/?(?:{'|'.join(INLINE_TAGS + ATOMIC_TAGS + BLOCK_TAGS + _CONTAINER_TAGS)})(?:\s[^<>]*=[^<>]*)?\s*/?>)"
)


def rewrite_block(block, translated: str, table: dict) -> None:
    """Replace a block's children with its translation.

    Atomic nodes were sent as [[#N tag]] and are put back as the ORIGINAL node
    (the model can never rewrite a src/href or shred an <svg>). The markers are
    swapped for a private-use pair first, so inline tokens keep working across a
    placeholder (`<i>a <img/> b</i>` stays italic).
    """
    translated = PLACEHOLDER_RE.sub(lambda m: "\ue000" + m.group(1) + "\ue001", translated)
    used = {int(i) for i in _PLACE_HOLD.findall(translated)}
    for child in list(block.contents):
        child.extract()
    html, ok = restore_sentinels(translated)
    if not ok:
        # Broken token balance: keep the text, drop the formatting.
        html = TAG_TOKEN_RE.sub("", translated).replace("[[", "").replace("]]", "")
    html = html.replace(_LIT_OPEN, "[[").replace(_LIT_CLOSE, "]]")
    for child in sanitize_inner(_LITERAL_LT_RE.sub("&lt;", html)):
        block.append(child)
    _splice_placeholders(block, table)
    # The model dropped a placeholder: keep the image/line break at the end of
    # the block rather than lose it (position is lost, content is not).
    for idx in sorted(set(table) - used):
        block.append(_copy_table_node(table[idx]))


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
            if not _is_hidden(child):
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


# Placeholder/sentinel brackets are stripped from the context tail so the tail
# can never contain a ']' that would end the marker early.
ANY_TOKEN_RE = re.compile(r"\[\[[^\]]*\]\]")


def parse_page(html: str, src: str = "") -> tuple:
    """(soup, text blocks), with furigana dropped for a Japanese or Chinese source."""
    soup = BeautifulSoup(html, "html.parser")
    if src in ("ja", "zh"):
        strip_furigana(soup)
    return soup, list(iter_blocks(soup))


def placeholder_ids(text: str) -> collections.Counter:
    return collections.Counter(int(i) for i in PLACEHOLDER_RE.findall(text))


def visible_text(text: str) -> str:
    """What a reader sees of text that still carries tokens."""
    return " ".join(ANY_TOKEN_RE.sub(" ", text).replace(_LIT_OPEN, "").replace(_LIT_CLOSE, "").split())


def visible_without_brackets(text: str) -> str:
    """Spacing kept, and no ']' left that could end a [note: ...] early."""
    text = mask_source_markers(ANY_TOKEN_RE.sub(" ", text))
    return text.replace(_LIT_OPEN, "").replace(_LIT_CLOSE, "").replace("]", ")")
