# Nori

Bộ hướng dẫn để agent làm trọn một ebook tiếng Việt cho Boox Poke 6: hiểu truyện, soạn glossary và
xưng hô, gọi model dịch, kiểm tra, format, giao sách. Chủ sách chỉ yêu cầu và duyệt.

Kho sách ở `books/Epub/`, sách đang làm ở `books/<tên>/`. Cả `books/` nằm ngoài git vì repo công khai.

## Bắt đầu từ đâu

|Việc|Đọc|
|---|---|
|Làm tiếp một cuốn đang dở|chạy `status` trước, rồi skill nó nhắc tới|
|Dịch một cuốn Anh, Nhật, Trung|skill `translate-epub`|
|Format, làm đẹp, sửa bố cục một EPUB tiếng Việt|skill `format-epub`|
|Sửa code hoặc test|[docs/code-rules.md](docs/code-rules.md)|

Skill nằm ở `.agents/skills/<tên>/SKILL.md`; `.claude/skills/` là symlink tới đó. Nếu skill không
tự hiện, đọc thẳng file ấy rồi làm theo.

## Công cụ

Một lối gọi, chạy ở gốc repo: `.venv/bin/python -m nori <lệnh>`. Không có lệnh thì nó in danh sách;
`<lệnh> --help` in cách dùng. Mã 0 là đạt, 1 là chưa đạt hoặc còn việc, 2 là gọi sai.

`status books/<tên>` nhìn các file đang có rồi nói bước đã xong và bước kế, dùng khi mở phiên mới.

## Không bao giờ

- Ghi đè hay sửa bản gốc, hoặc bất cứ gì trong `books/Epub/_Gốc/`.
- Thay một cuốn trong `books/Epub/` khi chưa chép bản cũ vào `books/<tên>/previous.epub`: kho không có
  git để quay lại.
- Chạy `git clean` với `-x`: nó xóa luôn `books/` và `.env`.
- Xóa cache dịch. Muốn dịch lại một chương thì dùng `retranslate`.
- Đưa sách, ảnh, đoạn trích truyện hay API key vào git.
- Đọc hay in `.env`. Lệnh báo lỗi liên quan tới `.env` thì dừng và báo.
- Push, đổi tên repo khi chưa được yêu cầu.
- Báo xong khi còn bước chưa kiểm tra. Chưa kiểm tra thì ghi rõ là chưa.
