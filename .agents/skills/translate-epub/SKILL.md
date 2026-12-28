---
name: translate-epub
description: Dịch trọn một EPUB tiếng Anh, Nhật hoặc Trung sang tiếng Việt bằng translate_epub.py, từ soạn glossary, xưng hô, dịch thử, tới bản đã format. Dùng khi người dùng nói "dịch cuốn này", "dịch tiếp", "dịch EPUB". Không dùng cho sách đã là tiếng Việt.
---

# Dịch EPUB

Có đúng hai lần hỏi: một lần trước khi dịch cả cuốn, một lần ở cuối. Ngoài ra tự
làm hết.

## Ranh giới

|Tự làm, không hỏi|Hỏi|Không bao giờ|
|---|---|---|
|Soạn glossary, xưng hô, instructions nháp|Duyệt bản nháp và chương thử, trước khi dịch cả cuốn|Ghi đè bản gốc|
|Dịch thử một chương|Sửa chữ, câu nghi dịch sai, ở cuối|Tự viết lại câu đã dịch|
|Chạy lại chương thiếu, sửa lỗi kỹ thuật|Tên sách, tác giả chưa chắc, ở cuối|Xóa cache, `--no-cache`, `--strip-publisher`|
|Format theo skill `format-epub`|Đổi provider hoặc model|Đọc hay in `.env`|

## Các bước

Chạy ở gốc repo. `<ten>` là tên ngắn không dấu. Lệnh Python là `.venv/bin/python`.

1. **Chuẩn bị.** `git check-ignore -q books/x.html` phải thành công, nếu không thì
   dừng. Chép sách thành `books/<ten>/goc.epub`, ghi `sha256sum` của file nguồn và
   `goc.epub` vào `books/<ten>/goc.sha256`. Chạy
   `translate_epub.py books/<ten>/goc.epub --dry-run --out books/<ten>/dry.epub` và
   `translate_epub.py --text "Hello world"` để biết sách đọc được và backend chạy.
   Backend theo lời người dùng, không nói thì để mặc định. Thêm cờ thì dùng cùng
   bộ cờ cho mọi lệnh sau.
2. **Soạn file hỗ trợ** trong `books/<ten>/`, tool tự nạp theo tên. Định dạng ở mục
   "File hỗ trợ" của `README.md`.
   - `glossary.txt`: chạy `--build-glossary books/<ten>/glossary.txt`, rồi đọc và sửa.
   - `cast.txt`: mỗi dòng một nhân vật, `tên<TAB>mô tả ngắn, xưng hô`. Tool chỉ gửi kèm
     đoạn dịch những dòng có **tên xuất hiện trong đoạn gốc**, nên:
     - Cột tên viết đúng như bản gốc gọi người đó, kể cả khi không phải tên riêng:
       `My little sister`, `The robot Luxion`, không viết `Em gái kiếp trước`.
     - Người kể ngôi thứ nhất hiếm khi có tên trong đoạn. Vì vậy ghi **cả hai chiều** ở
       dòng của người kia: `Leon nói với X: xưng .., gọi ..; X nói với Leon: xưng .., gọi ..`,
       và `lời kể gọi X là ..`.
     - Xưng hô đổi giữa truyện thì ghi mốc đổi, hoặc dùng `@chN` (đếm theo spine).
     Đọc vài chương để lấy bằng chứng; không rõ thì ghi là chưa rõ.
   - `instructions.txt`: sửa từ `examples/instructions.txt`.
   - Tập sau của một bộ: dùng lại file của tập trước, và `--memory` nếu có.
3. **Dịch thử một chương.** `<N>` là số thứ tự trong spine của chương truyện đầu tiên.
   Dùng chung cache nên phần này không phải dịch lại.

   ```bash
   .venv/bin/python .agents/skills/translate-epub/trial_epub.py books/<ten>/goc.epub <N> books/<ten>/thu.epub
   .venv/bin/python translate_epub.py books/<ten>/thu.epub --no-relax-css \
     --cache-dir books/<ten>/goc_vi_cache --out books/<ten>/thu_vi.epub
   ```

   Trước khi hỏi, tự đọc chương thử cạnh bản gốc và sửa bảng xưng hô, glossary nếu
   thấy: một cặp nhân vật đổi cách xưng giữa chừng, lời thoại gán nhầm người nói, thuật
   ngữ dịch theo từng chữ. Đếm chữ nghiêng, đậm và ảnh của hai bản, lệch nhiều thì
   tìm nguyên nhân chứ đừng dịch tiếp.
4. **Hỏi lần một.** Đưa glossary, bảng xưng hô, đường dẫn chương thử kèm vài đoạn
   gốc/dịch, và điều chưa rõ. **Dừng chờ trả lời.** Nếu người dùng đổi glossary hay
   xưng hô thì chuyển file `.html` của các chương thử trong cache sang
   `books/<ten>/cache-cu/` để chúng được dịch lại.
5. **Dịch cả cuốn.** Chạy nền, ghi log. Đứt giữa chừng thì chạy lại đúng lệnh này,
   nó chỉ dịch chương thiếu.

   ```bash
   .venv/bin/python translate_epub.py books/<ten>/goc.epub --no-relax-css \
     --parallel 4 --out books/<ten>/ban-dich.epub > books/<ten>/dich.log 2>&1
   ```

6. **Kiểm tra bản dịch** theo vòng lặp dưới đây.
7. **Format.** Đọc `.agents/skills/format-epub/SKILL.md` và làm đủ, trong thư mục
   `books/<ten>-format/`, với `ban-dich.epub` làm bản gốc. `--compare` so bản dịch thô
   với bản đã format; không so được với bản tiếng nước ngoài.

## Vòng kiểm tra bản dịch

Có lỗi thì sửa rồi chạy lại từ đầu vòng.

1. `dich.log` không còn chương lỗi, lệnh kết thúc với mã 0.
2. `translate_epub.py books/<ten>/goc.epub --lint`: không còn `HIGH`.
3. Đọc `goc_vi_cache/*.qa.json`: xem lỗi `HIGH` nào chưa được sửa (`*.qa_state.json`
   có `open_high` lớn hơn 0).
4. Đọc đối chiếu gốc và dịch ở đầu, giữa, cuối sách: xưng hô từng cặp, tên riêng, đoạn
   sót, giọng kể. Đếm `<i>`, `<b>`, ảnh mỗi chương so với gốc.

Xưng hô và thuật ngữ lệch bảng **đã duyệt ở lần hỏi một** là phần đã duyệt: rà từng lời
thoại của các cặp chính, tự sửa đại từ và thuật ngữ trong file cache `.html` cho đúng bảng,
không đổi gì khác trong câu, ghi số chỗ vào báo cáo. Sửa xong chạy lại lệnh dịch ở bước 5
để dựng lại EPUB từ cache.

Lỗi kỹ thuật (thiếu thẻ, link, chương chưa dịch) thì tự sửa hoặc chạy lại. Lỗi phải
đổi câu chữ thì ghi *vị trí / trước / đề xuất* để hỏi ở cuối. Cùng một lỗi sửa 3 lần
không được thì dừng và báo.

## Xong

Chỉ báo "xong" khi: không thiếu chương, lint không còn `HIGH` (trừ chỗ đang hỏi), và
đạt mọi điều kiện "Xong" của `format-epub`, gồm cả tự xem ảnh chụp trang. Model không
xem được ảnh thì ghi "chưa xem trang" và không được báo xong.

Báo cáo cuối thêm dòng `Usage:` trong log để biết chi phí.

## Ý chủ sách

Khi chủ sách chê hoặc sửa một điều áp dụng được cho sách khác, thêm một dòng vào đây.
Chuyện riêng của một cuốn thì ghi vào nhật ký của bộ đó.
