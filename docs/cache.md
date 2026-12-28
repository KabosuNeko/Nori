# Cache, lint, QA

Mỗi chương có một nhóm file trong `source_vi_cache/`, tên bắt đầu bằng đường dẫn trang với `/` đổi thành `__`:

|Đuôi|Là gì|
|---|---|
|`.html`|bản dịch; sửa tay ở đây rồi chạy lại lệnh dịch để dựng lại EPUB, không tốn tiền|
|`.meta.json`|mã băm trang nguồn, glossary, cast, instructions và model đã tạo ra bản dịch|
|`.lint.json`|lint tìm thấy gì|
|`.qa.json`|model soi thấy gì; `quote_found: false` là câu trích không có trong chương; `unreviewed` là phần chưa soi, khi chương dài mà số khối lệch|
|`.qa_state.json`|kết quả của lượt tự dịch lại|
|`.pre-fix.html`|bản trước lượt đó|

- Chạy lại chỉ dịch chương chưa có `.html`. Cấu hình đổi thì in ra chương nào cũ và cũ vì gì, vẫn dùng
  lại; agent chọn chương cần dịch lại bằng `retranslate`.
- Glossary và cast chỉ tính những dòng chương đó thật sự nhận, nên sửa một thuật ngữ không làm cả cuốn
  thành cũ.
- Chương không có `.meta.json` (cache từ bản Nori trước) dùng tiếp được, ghi là "không rõ cấu hình".
- `.meta.json` được ghi trước `.html`: bị ngắt giữa chừng thì không bao giờ có bản dịch mang cấu hình sai.
- Dịch lại một chương thì mọi file cũ của nó sang `old-cache/run-N/`. Báo cáo cũ nằm lại sẽ bị hiểu là
  báo cáo của bản mới.

## Lint và QA

Lint không gọi model, chạy sau mỗi chương và bằng `--lint`. Loại trong `TECHNICAL` (thiếu khối, mất ảnh,
mất `id`, lộ ký hiệu nội bộ, còn chữ gốc) là hư hại chắc chắn: tự dịch lại đúng khối đó, hoặc cả chương
nếu số khối lệch, một lượt cho mỗi bản dịch. Bản mới chỉ được nhận khi ít lỗi hơn. Lượt này được quyết
định ngay sau khi dịch, nên không bao giờ đè lên chỗ sửa tay về sau.

Các loại còn lại (glossary, độ dài, dấu câu cuối, văn máy) chỉ là nghi vấn.

QA bằng model không bao giờ sửa bản dịch. Trên 20 lỗi HIGH đã lưu của một bản trích, đọc lại thấy khoảng 6
đúng, 11 sai; khi còn tự sửa, nó từng đổi cả "tôi" của lời kể. Lần chạy thật với `deepinfra/fp8` nó không báo lỗi
xưng hô nào ở một chương có 3 lỗi, nên việc rà xưng hô là của agent.
