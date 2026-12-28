# Luật code

Nori là công cụ cho agent gọi. Việc cần phán đoán (nghĩa câu, xưng hô, chọn thuật ngữ, có nên sửa
không) nằm trong skill. Việc máy làm chắc hơn (đọc ghi EPUB, giữ thẻ, chia đoạn, cache, đếm, so sánh)
nằm trong code. Không hardcode chuyện riêng của một bộ truyện.

## Sửa phần nào mở file đó

|Phần|File|Đọc thêm|
|---|---|---|
|Đọc, ghi, kiểm tra gói EPUB, bảng mã|`epub.py`| |
|HTML thành chữ gửi model và ngược lại|`markup.py`|"Đừng phá" bên dưới|
|Chia chương thành các đoạn gửi, nhận ra ngắt cảnh|`chunks.py`|"Đừng phá" bên dưới|
|Gọi API, key, chi phí|`model.py`|[providers.md](providers.md)|
|Prompt, dịch một chương|`translate.py`|[providers.md](providers.md)|
|glossary, cast, instructions|`support.py`|[support-files.md](../.agents/skills/translate-epub/support-files.md)|
|Cache|`cache.py`|[cache.md](cache.md)|
|Lint|`check.py`|[cache.md](cache.md)|
|Tự dịch lại, QA bằng model|`review.py`|[cache.md](cache.md)|
|Mục lục, tên sách, hướng trang của bản dịch|`localize.py`| |
|Chạy cả cuốn|`run.py`| |
|`status`, `mark`, `retranslate`, `text`|`workspace.py`| |
|So hai bản; báo cáo và sửa đóng gói|`compare.py`, `repair.py`| |
|Đóng gói và kiểm tra bản format; dấu câu|`pack.py`, `punctuation.py`|[layout-rules.md](../.agents/skills/format-epub/layout-rules.md)|
|Nhận lời thoại trong ngoặc kép, danh sách đại từ|`pronouns.py`; `dialogue.py` dùng lại| |
|Lệnh nhỏ|`terms.py`, `dialogue.py`, `trial.py`, `pdf.py`| |

## Cách viết

- Hiểu luồng rồi mới sửa. Dùng lại thứ đã có, rồi tới thư viện chuẩn, rồi `beautifulsoup4`. Không thêm
  dependency. HTTP dùng `urllib`.
- Sửa lỗi ở gốc: tìm mọi chỗ gọi hàm đó, sửa một lần ở hàm chung, có test đỏ trước.
- Comment nói vì sao, và chỉ khi thiếu nó người sau sẽ làm hỏng. Cắt góc có chủ ý thì ghi
  `shortcut: <giới hạn>, <khi nào cần nâng>`.
- Ghi file qua `write_text`, `write_json` hoặc `write_epub`; loại file khác thì dùng `files.replacing`. Chúng ghi file
  tạm rồi mới thay. Lệnh nào
  nhận đường dẫn kết quả thì gọi `refuse_overwrite` trước.
- File không đọc hay ghi được thì để lỗi bay lên `__main__.call`: nó in một dòng `LỖI` và trả mã 1. Chỉ bắt lại
  để thêm bước kế. Gọi sai thì `parser.error`, mã 2.
- Output cho agent: ngắn, mã thoát đúng, lỗi thì nói sai gì, ở đâu, làm gì tiếp.
- Tắt một luật của ruff hay ty (`noqa`, `ty: ignore`, `pyproject.toml`) thì ghi lý do ngay cạnh.
- Test không cần mạng, key hay sách thật. `helpers.FakeModel` thay cho model.

## Đừng phá

- **Thẻ inline** thành `[[i]]...[[/i]]` trước khi gửi, thành thẻ thật khi nhận. `[[` có sẵn trong sách
  được đổi sang ký tự riêng rồi trả lại.
- **Ảnh, `<br>`, SVG...** (`ATOMIC_TAGS`) đi qua `[[#N tag]]` và gắn lại nguyên node gốc: model không sửa
  được `src`, bỏ sót thì node về cuối khối. Đừng chuyển chúng sang `INLINE_TAGS`.
- **`id` không được mất**: nó có thể là đích của link chú thích, kể cả trên thẻ bị bỏ.
- `normalize_inline_styles()` chạy ngay sau khi đọc: token không mang `style`, bỏ bước này là mất chữ
  nghiêng của sách viết bằng `<span style>`.
- `iter_blocks()` trả mỗi đoạn chữ **đúng một lần**, theo thứ tự đọc. Hộp bao không có chữ riêng thì
  trả khối bên trong. Chữ nằm trực tiếp trong `body`, `div` được bọc `<p>`, không thì không bao giờ
  được dịch.
- `build_chunks()` giữ cả hai giới hạn, ký tự và số từ, cắt ở ranh giới câu, và đóng đoạn ở ngắt cảnh.
- Trả lời thiếu, thừa hay có mục trống thì bỏ, không bao giờ lấy bản gốc làm bản dịch.
- **System prompt giống nhau cho mọi đoạn** (luật, cast chung, instructions) để prefix cache trúng. Thứ
  thay đổi theo đoạn nằm trong `ctx` của message user.
- Chỉ dẫn chèn vào chữ (`[HƯỚNG DẪN XƯNG HÔ: ...]`, `[NGỮ CẢNH TRƯỚC: ...]`) được gỡ khỏi bản dịch. Chữ
  giống vậy có sẵn trong sách được che trước khi gửi, để truyện không giả làm chỉ dẫn. Thêm loại mới
  thì sửa `_MARKER_RE`, `SOURCE_MARKER_RE` và system prompt.
- Không chắc bảng mã thì dừng trước khi gọi model.
- Không tự đổi provider.
- QA bằng model chỉ ghi báo cáo. Chỉ lỗi trong `check.TECHNICAL` được tự dịch lại, một lượt cho mỗi bản
  dịch.

## Gate

Cài đủ extra trước: thiếu `pdf` thì ty báo lỗi import ở `pdf.py`.

```bash
uv sync --all-extras
```

```bash
uv run ruff check && uv run ruff format --check && uv run ty check
```

```bash
uv run python -m unittest discover -s tests
```

```bash
uv run python tests/sample.py en sample_en.epub && uv run nori translate sample_en.epub --dry-run --out /tmp/test.epub
```

CI chạy đúng các lệnh này, thêm EPUBCheck cho sách mẫu, bản dry-run, và bản dịch bằng model giả: đường ghép thẻ chỉ chạy ở
bản cuối. Sửa `tests/sample.py` thì chạy EPUBCheck trước khi commit.

Đổi model mặc định, prompt hay thông số thì đo bằng model thật trước và sau (tốn tiền, không chạy trong
CI), rồi tăng `PROMPT_VERSION` nếu request đổi:

```bash
uv run python tests/eval_model.py --provider openrouter --runs 3
```
