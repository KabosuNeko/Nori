"""Đổi đại từ trong lời thoại của một file cache, chặn mọi thay đổi khác.

    python -m nori pronouns <cache.html> <sua.tsv>

sua.tsv: mỗi dòng `cụm cũ<TAB>cụm mới`, chép đúng từ file .html (kể cả thẻ), cụm cũ chỉ
xuất hiện một lần. Chữ ngoài “...”, thẻ, hoặc từ không phải đại từ mà bị đổi thì báo lỗi
và file giữ y nguyên, kể cả các dòng đúng.
"""
import argparse
import difflib
import re
from pathlib import Path

from nori.compare import BREAK, Flow, outline
from nori.files import write_text

# Words of pronouns and address terms; "Chủ nhân", "điện hạ", "chúng ta" count word by word.
PRONOUNS = set("""tôi tao tớ mình ta mày mi ngươi cậu bạn anh chị em cô chú bác ông bà cháu con cha mẹ bố ba má
    thầy nó hắn y gã ả nàng chàng người ngài quý vị chúng bọn tụi các chủ nhân điện hạ bệ đại tiểu thư trai gái
    dì cậu mợ thím dượng cụ thần thiếp trẫm khanh huynh đệ tỷ muội tui""".split())
# An unclosed mark opens speech that runs on into the next paragraph.
QUOTED = re.compile(r"“[^”]*(?:”|$)")


def _blocks(html: str) -> list:
    flow = Flow()
    flow.feed(html)
    flow.close()
    return "".join(flow.text).split(BREAK)


def problem(before: str, after: str) -> str:
    """Why `after` is more than a pronoun change inside quotes; '' when it is not."""
    tags = [[(tag, attrs) for _, tag, attrs in outline(h.encode("utf-8"))[1]] for h in (before, after)]
    if tags[0] != tags[1]:
        return "thẻ bị đổi"
    old_blocks, new_blocks = _blocks(before), _blocks(after)
    if [QUOTED.sub("“”", b) for b in old_blocks] != [QUOTED.sub("“”", b) for b in new_blocks]:
        return "chữ ngoài ngoặc kép bị đổi"
    for old, new in zip(old_blocks, new_blocks):
        if old == new:
            continue
        a, b = (re.findall(r"\w+|[^\w\s]", t) for t in (old, new))
        for op, i, i2, j, j2 in difflib.SequenceMatcher(None, a, b, autojunk=False).get_opcodes():
            other = [w for w in a[i:i2] + b[j:j2] if op != "equal" and w.lower() not in PRONOUNS]
            if other:
                return "đổi cả từ không phải đại từ: " + " ".join(other)
    return ""


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(prog="nori pronouns", description=__doc__.splitlines()[0])
    parser.add_argument("cache", type=Path, metavar="chuong.html", help="file .html trong goc_vi_cache")
    parser.add_argument("fixes", type=Path, metavar="sua.tsv", help="mỗi dòng: cụm cũ<TAB>cụm mới")
    args = parser.parse_args(argv)
    cache, fixes = args.cache, args.fixes
    original = html = cache.read_text(encoding="utf-8")
    errors, count = [], 0
    for number, line in enumerate(fixes.read_text(encoding="utf-8").splitlines(), 1):
        if not line.strip():
            continue
        old, tab, new = line.partition("\t")
        found = html.count(old) if old and tab else 0
        if found != 1:
            errors.append(f"dòng {number}: " + (f"có {found} chỗ giống nhau, chép dài hơn" if found
                                                else "không tìm thấy cụm cũ"))
            continue
        changed = html.replace(old, new)
        reason = problem(html, changed)
        if reason:
            errors.append(f"dòng {number}: {reason}")
            continue
        html, count = changed, count + 1
    if errors:
        print("KHÔNG SỬA GÌ, file giữ y nguyên:\n  " + "\n  ".join(errors))
        return 1
    if html != original:
        write_text(cache, html)
    print(f"Đã sửa {count} chỗ. Chữ ngoài ngoặc kép và thẻ y nguyên.")
    return 0
