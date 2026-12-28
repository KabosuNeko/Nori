"""Soi glossary với bản gốc: mục mâu thuẫn, mục không có trong sách, từ lặp nhiều còn thiếu.

    python -m nori terms books/<ten>

Chỉ là gợi ý để người hoặc agent chọn: có cả từ thường không cần đưa vào glossary.
"""
import argparse
import collections
import re
import sys
from pathlib import Path

from bs4 import BeautifulSoup

from nori.epub import normalize_encoding, read_epub
from nori.support import load_support, term_pattern

MIN_COUNT = 5
SHOWN = 30
STOP = set("""the and for are but not you all any can had her was one our out has him his how its may new now old
    see two way who did get let say she too use that with have this will your from they know want been good much some
    time very when come here just like long make many more only over such take than them well were what into about
    after again before being could would should their there these those through while where which because really
    something anything nothing everything someone anyone everyone still even back down then also other another
    first last most little same right left going gonna said asked didn don doesn wasn couldn wouldn isn won it's
    every never always away around own off got yes yeah okay thing things look looked seemed made went came told
    thought knew felt face eyes hand hands head voice mind day days people man men woman girl boy""".split())
CJK_TERM = re.compile(r"[\u30a1-\u30fa\u30fc]{3,}|[\u4e00-\u9fff]{2,6}")


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(prog="nori terms", description=__doc__.splitlines()[0])
    parser.add_argument("folder", type=Path, help="books/<tên>, có source.epub")
    source = parser.parse_args(argv).folder / "source.epub"
    try:
        book = read_epub(source)
        normalize_encoding(book)
        glossary = load_support(source).glossary
    except (OSError, ValueError) as e:
        print(f"LỖI: {e}", file=sys.stderr)
        return 1
    text = "\n".join(BeautifulSoup(book["entries"].get(n, b""), "html.parser").get_text(" ") for n in book["spine"])
    terms = sorted({name for term in glossary for name in term.names}, key=len, reverse=True)
    targets = collections.defaultdict(dict)
    for term in glossary:
        for name in term.names if term.policy != "forbidden" else ():
            targets[name.casefold()][term.target] = name
    for found in targets.values():
        if len(found) > 1:
            print(f"MÂU THUẪN {next(iter(found.values()))}: {' / '.join(found)}")
    unused = [term.names[0] for term in glossary if not term.is_in(text)]
    if unused:
        print(f"KHÔNG CÓ TRONG SÁCH, xem lại chính tả: {', '.join(unused)}")

    # What a term already covers is not counted again for the words inside it.
    bare = text
    for term in terms:
        bare = re.sub(rf"(?<!\w){term_pattern(term)}(?:s|es)?(?!\w)", " | ", bare, flags=re.IGNORECASE)

    roots = collections.defaultdict(list)
    for term in terms:
        words = re.findall(r"[^\W\d_]{4,}", term)
        for word in words if len(term.split()) > 1 else []:
            if word.lower() not in STOP:
                roots[word.lower()].append(term)
    words = collections.Counter(w.lower() for w in re.findall(r"[^\W\d_]{3,}", bare))
    found = {w: (words[w], "từ gốc của: " + ", ".join(roots[w])) for w in roots if words[w] >= MIN_COUNT}
    # Capitalised inside a sentence: a name, place or title.
    names = collections.Counter(re.findall(r"(?<=[a-z,;] )(?!I[’'])[A-Z][\w’'-]{2,}(?: [A-Z][\w’'-]+)*", bare))
    for name in names:
        total = len(re.findall(rf"(?<!\w){re.escape(name)}(?!\w)", bare))
        if total >= MIN_COUNT and name.lower() not in STOP and name.lower() not in found:
            found[name] = (total, "viết hoa giữa câu")
    pairs = collections.Counter()
    for run in re.findall(r"[a-z’'-]+(?: [a-z’'-]+)+", bare):
        parts = run.split(" ")
        pairs.update(f"{a} {b}" for a, b in zip(parts, parts[1:])
                     if len(a) > 3 and len(b) > 3 and a not in STOP and b not in STOP)
    pairs.update(CJK_TERM.findall(bare))
    found.update({p: (n, "cụm lặp lại") for p, n in pairs.items() if n >= MIN_COUNT})

    print(f"Lặp từ {MIN_COUNT} lần mà chưa có mục riêng trong glossary: {len(found)}")
    for term, (count, why) in sorted(found.items(), key=lambda x: (not x[1][1].startswith("từ gốc"), -x[1][0]))[:SHOWN]:
        print(f"  {term}  {count}  {why}")
    return 0
