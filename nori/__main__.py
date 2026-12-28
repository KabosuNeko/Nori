"""uv run nori <lệnh> ...; thêm --help sau mỗi lệnh để xem cách dùng."""

import importlib
import sys

from nori.files import FILE_ERRORS

COMMANDS = {
    "status": ("workspace.status", "sách trong books/<tên>/ đã tới bước nào, bước kế là gì"),
    "text": ("workspace.text", "tách chữ bản gốc, đánh số theo spine"),
    "terms": ("terms.main", "soi glossary với bản gốc"),
    "trial": ("trial.main", "cắt sách còn N mục đầu để dịch thử"),
    "translate": ("run.main", "dịch; --dry-run, --lint và --text không dịch cả cuốn"),
    "retranslate": ("workspace.retranslate", "đưa chương được chọn ra khỏi cache để dịch lại"),
    "dialogue": ("dialogue.main", "liệt kê lời thoại có đại từ cạnh câu gốc để rà xưng hô"),
    "pronouns": ("pronouns.main", "đổi đại từ trong lời thoại của một chương đã dịch"),
    "mark": ("workspace.mark", "ghi mốc: đã duyệt, đã đối chiếu, đã xem ảnh"),
    "repair": ("repair.main", "báo cáo EPUB; có --out thì sửa phần đóng gói"),
    "punctuation": ("punctuation.main", "chuẩn dấu câu trong work/"),
    "pack": ("pack.main", "đóng gói work/ rồi chạy trọn vòng kiểm tra"),
    "compare": ("compare.main", "so chữ và ảnh của hai bản"),
    "pdf": ("pdf.main", "PDF có chữ sang EPUB"),
}


def main() -> int:
    name = sys.argv[1] if len(sys.argv) > 1 else ""
    if name not in COMMANDS:
        print(
            __doc__ + "\n" + "\n".join(f"  {k:<12} {v[1]}" for k, v in COMMANDS.items()),
            file=sys.stdout if name in ("-h", "--help") else sys.stderr,
        )
        return 0 if name in ("-h", "--help") else 2
    # Imported on demand: pdf needs packages the rest does not.
    module, function = COMMANDS[name][0].split(".")
    return call(getattr(importlib.import_module(f"nori.{module}"), function), sys.argv[2:])


def call(command, argv: list) -> int:
    """The one place that reports a file no command could use."""
    try:
        return command(argv) or 0
    except FILE_ERRORS as e:
        print(f"LỖI: {e}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
