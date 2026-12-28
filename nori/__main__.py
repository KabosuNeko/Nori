"""python -m nori <lệnh> ...; thêm --help sau mỗi lệnh để xem cách dùng."""
import importlib
import sys

COMMANDS = {
    "translate": ("run", "dịch cả cuốn, dịch thử một câu, chạy khô, lint"),
    "trial": ("trial", "cắt sách còn N mục đầu để dịch thử"),
    "terms": ("terms", "soi glossary với bản gốc"),
    "pronouns": ("pronouns", "đổi đại từ trong lời thoại của một chương đã dịch"),
    "repair": ("repair", "báo cáo EPUB, sửa phần đóng gói"),
    "compare": ("compare", "so chữ và ảnh của hai bản"),
    "punctuation": ("punctuation", "chuẩn dấu câu trong work/"),
    "pack": ("pack", "đóng gói work/ rồi chạy trọn vòng kiểm tra"),
    "pdf": ("pdf", "PDF có chữ sang EPUB"),
}


def main() -> int:
    name = sys.argv[1] if len(sys.argv) > 1 else ""
    if name not in COMMANDS:
        print(__doc__ + "\n" + "\n".join(f"  {k:<12} {v[1]}" for k, v in COMMANDS.items()),
              file=sys.stdout if name in ("-h", "--help") else sys.stderr)
        return 0 if name in ("-h", "--help") else 2
    # Imported on demand: pdf needs packages the rest does not.
    return importlib.import_module(f"nori.{COMMANDS[name][0]}").main(sys.argv[2:]) or 0


if __name__ == "__main__":
    sys.exit(main())
