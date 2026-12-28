# Nori

Bộ hướng dẫn để agent làm ebook tiếng Việt đúng ý chủ sách. Agent làm, script
chỉ là công cụ kiểm tra. Dùng cho đọc cá nhân trên Boox Poke 6.

Kho sách ở `books/Epub/`, sách đang làm dở ở `books/<tên>/`. Cả `books/` nằm ngoài git vì
repo công khai.

## Việc nào đọc gì

|Việc|Đọc|
|---|---|
|Format, làm đẹp, sửa bố cục một EPUB tiếng Việt|skill `format-epub`|
|Dịch một cuốn EN/JA/ZH sang tiếng Việt|skill `translate-epub`|
|Sửa code hoặc test|[docs/code-rules.md](docs/code-rules.md)|
|Provider, model, `--batch`|[docs/providers.md](docs/providers.md)|
|Cache, resume, QA, lint|[docs/cache-qa.md](docs/cache-qa.md)|
|Bộ nhớ chương|[docs/memory.md](docs/memory.md)|
|CSS mà tool dịch chèn vào|[docs/reading-css.md](docs/reading-css.md)|

Skill nằm ở `.agents/skills/<tên>/SKILL.md`; `.claude/skills/` là symlink tới đó.
Nếu skill không tự hiện, đọc thẳng file ấy rồi làm theo.

## Công cụ

|Lệnh (chạy bằng `.venv/bin/python`)|Dùng để|
|---|---|
|`repair.py sach.epub`|Báo cáo lỗi, không ghi file|
|`repair.py sach.epub --apply --out moi.epub`|Sửa lỗi đóng gói|
|`repair.py --compare truoc.epub sau.epub`|So chữ và ảnh, lệch thì mã lỗi 1|
|`translate_epub.py sach.epub`|Dịch|
|`pdf2epub.py sach.pdf`|PDF có chữ sang EPUB|

## Không bao giờ

- Ghi đè hay sửa bản gốc, hoặc bất cứ gì trong `books/Epub/_Gốc/`.
- Thay một cuốn trong `books/Epub/` khi chưa chép bản cũ vào `books/<tên>/ban-cu.epub`: kho
  không có git để quay lại.
- Chạy `git clean` với `-x`: nó xóa luôn `books/` (cả kho sách) và `.env`.
- Dịch lại, viết lại câu, đổi tên riêng hay xưng hô khi format.
- Đưa sách, ảnh, đoạn trích truyện hay API key vào git. Sách để trong `books/`.
- Đọc hay in `.env`. Lệnh báo lỗi liên quan tới `.env` thì dừng và báo.
- Push, đổi tên repo, xóa cache dịch khi chưa được yêu cầu.
- Báo xong khi còn bước chưa kiểm tra. Chưa kiểm tra thì ghi rõ là chưa.

## Gate khi sửa code

```bash
.venv/bin/python translate_epub.py --self-test
.venv/bin/python -m py_compile translate_epub.py repair.py
.venv/bin/python -m unittest discover -s tests
.venv/bin/python translate_epub.py --make-sample en && \
  .venv/bin/python translate_epub.py sample_en.epub --dry-run --out /tmp/test.epub
```
