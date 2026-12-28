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
|Đọc cả cuốn, tra mạng, soạn glossary, xưng hô, instructions nháp|Duyệt bản nháp và chương thử, trước khi dịch cả cuốn|Ghi đè bản gốc|
|Dịch thử một chương|Sửa chữ, câu nghi dịch sai, ở cuối|Tự viết lại câu đã dịch|
|Chạy lại chương thiếu, sửa lỗi kỹ thuật|Tên sách, tác giả chưa chắc, ở cuối|Xóa cache, `--no-cache`, `--strip-publisher`|
|Format theo skill `format-epub`|Đổi provider hoặc model|Đọc hay in `.env`|
| | |Tìm hay đọc bản dịch tiếng Việt có sẵn của cuốn đó|

## Các bước

Chạy ở gốc repo. `<ten>` là tên ngắn không dấu. Lệnh Python là `.venv/bin/python`.

1. **Chuẩn bị.** `git check-ignore -q books/x.html` phải thành công, nếu không thì
   dừng. Chép sách thành `books/<ten>/goc.epub`, ghi `sha256sum` của file nguồn và
   `goc.epub` vào `books/<ten>/goc.sha256`. Chạy
   `translate_epub.py books/<ten>/goc.epub --dry-run --out books/<ten>/dry.epub` và
   `translate_epub.py --text "Hello world"` để biết sách đọc được và backend chạy.
   So số chương với mục lục gốc (trang mục lục, `toc.ncx`, trang nhà xuất bản). Thiếu
   chương, dừng giữa chừng không có phần kết, hay có bản dài hơn cùng tên thì đây là **bản
   trích**; không chắc thì ghi vào lần hỏi một. Bản trích hay bản thử dừng ở `books/`.
   Backend mặc định là `openrouter`; chỉ thêm `--provider deepseek` khi người dùng nói. Backend
   lỗi hay hết tiền thì dừng và báo, không tự đổi sang cái kia. Thêm cờ thì dùng cùng
   bộ cờ cho mọi lệnh sau.
2. **Hiểu truyện.** Đọc [hieu-truyen.md](hieu-truyen.md) rồi làm theo: đọc lướt cả
   cuốn, tra trang nhà xuất bản và wiki, ghi `books/<ten>/boi-canh.md` dưới 1.000 từ,
   có mục "Không được lộ". Tập sau của một bộ thì chỉ bổ sung phần mới.
3. **Soạn file hỗ trợ** trong `books/<ten>/`, chắt từ `boi-canh.md`; tool tự nạp
   theo tên, còn `boi-canh.md` không đưa cho tool. Định dạng ở mục
   "File hỗ trợ" của `README.md`.
   - `glossary.txt`: chạy `--build-glossary books/<ten>/glossary.txt`, rồi đọc và sửa.
     Từ gốc xuất hiện nhiều phải có mục riêng, không chỉ có cụm chứa nó: có `healing magic`
     thì phải có `magic`. Đếm từ lặp nhiều mà còn thiếu:
     `.venv/bin/python .agents/skills/translate-epub/dem_thuat_ngu.py books/<ten>`. Thêm mục
     cho thuật ngữ thật, bỏ qua từ thường.
   - `cast.txt`: mỗi dòng một nhân vật, `tên<TAB>mô tả ngắn, xưng hô`. Tool chỉ gửi kèm
     đoạn dịch những dòng có **tên xuất hiện trong đoạn gốc**, nên:
     - Cột tên viết đúng như bản gốc gọi người đó, kể cả khi không phải tên riêng:
       `My little sister`, `The old butler`, không viết `Em gái`, `Ông quản gia`.
     - Người kể ngôi thứ nhất hiếm khi có tên trong đoạn. Vì vậy ghi **cả hai chiều** ở
       dòng của người kia: `A nói với X: xưng .., gọi ..; X nói với A: xưng .., gọi ..`,
       và `lời kể gọi X là ..`.
     - Xưng hô hay quan hệ đổi giữa truyện: tách thành dòng `@ch1-7 ...` và `@ch8+ ...`
       (đếm theo spine). Dòng không có `@ch` được gửi cho **mọi** chương, nên không được
       chứa điều trong mục "Không được lộ".
   - `instructions.txt`: giọng văn và lưu ý chung của cuốn này, **dưới 200 từ** (đếm bằng
     `wc -w`). Lấy ý từ `examples/instructions.txt`, không chép cả file. Không ghi điều
     "Không được lộ".
   - Tập sau của một bộ: bắt đầu từ glossary và cast của tập trước.
4. **Dịch thử một chương.** `<N>` là số thứ tự trong spine của chương truyện đầu tiên.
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
5. **Hỏi lần một.** Đưa glossary, bảng xưng hô, đường dẫn chương thử kèm vài đoạn
   gốc/dịch, và mọi điều ghi "chưa chắc" trong `boi-canh.md`. **Dừng chờ trả lời.**
   Nếu người dùng đổi glossary hay xưng hô thì chuyển file `.html` của các chương thử trong cache sang
   `books/<ten>/cache-cu/` để chúng được dịch lại.
6. **Dịch cả cuốn.** Chạy lại `dem_thuat_ngu.py` sau khi áp dụng câu trả lời, không còn
   thuật ngữ nào sót thì mới dịch. Chạy nền, ghi log. Đứt giữa chừng thì chạy lại đúng lệnh này,
   nó chỉ dịch chương thiếu.

   ```bash
   .venv/bin/python translate_epub.py books/<ten>/goc.epub --no-relax-css \
     --parallel 4 --out books/<ten>/ban-dich.epub > books/<ten>/dich.log 2>&1
   ```

7. **Kiểm tra bản dịch** theo vòng lặp dưới đây.
8. **Ghi trạng thái, rồi format trong phiên mới.** Bản dịch đạt thì ghi
   `books/<ten>/trang-thai.md`: sách gì, đủ hay bản trích, lệnh dịch đã dùng, kết quả vòng
   kiểm tra, dòng `Usage:`, số chỗ đã tự sửa, bảng lỗi chữ chờ hỏi. Đừng kéo hội thoại cũ
   theo:
   - Có công cụ agent con: giao cho nó đúng một câu "Đọc `books/<ten>/trang-thai.md`, rồi
     format `books/<ten>/ban-dich.epub` theo skill `format-epub`, làm trong
     `books/<ten>-format/`". Nhận lại kết quả và gộp phần cần hỏi.
   - Không có: dừng ở đây, đưa người dùng câu đó để mở phiên mới.

   Khi format, `ban-dich.epub` là bản gốc. `--compare` so bản dịch thô với bản đã format;
   không so được với bản tiếng nước ngoài.

Để đỡ tốn token: không đọc mã nguồn `translate_epub.py`, không đọc lại file đã đọc, chỉ in
phần cần xem.

## Vòng kiểm tra bản dịch

Có lỗi thì sửa rồi chạy lại từ đầu vòng.

1. `dich.log` không còn chương lỗi, lệnh kết thúc với mã 0.
2. `translate_epub.py books/<ten>/goc.epub --lint`: không còn `HIGH`.
3. Đọc `goc_vi_cache/*.qa.json`: xem lỗi `HIGH` nào chưa được sửa (`*.qa_state.json`
   có `open_high` lớn hơn 0).
4. Đọc đối chiếu gốc và dịch ở đầu, giữa, cuối sách: xưng hô từng cặp, tên riêng, đoạn
   sót, giọng kể. Đếm `<i>`, `<b>`, ảnh mỗi chương so với gốc. Tìm thêm hai lỗi hay gặp:
   - câu bị động dịch thiếu "được" hay "bị", đọc thành chủ động;
   - thuật ngữ, thành ngữ dịch từng chữ.

**Tự sửa xưng hô** lệch bảng đã duyệt ở lần hỏi một: rà từng lời thoại của các cặp chính.
Chỉ đổi đại từ **trong ngoặc kép**, không thay cả đoạn, không sửa thẳng vào file. Ghi mỗi
chỗ một dòng `cụm cũ<TAB>cụm mới` vào `books/<ten>/sua.tsv` rồi chạy:

```bash
.venv/bin/python .agents/skills/translate-epub/sua_xung_ho.py <file .html trong goc_vi_cache> books/<ten>/sua.tsv
```

Nó so trước và sau; chữ ngoài ngoặc kép, thẻ, hay từ không phải đại từ bị đổi thì file giữ
y nguyên và báo dòng sai. Không sửa script để cho qua. Đại từ sai ở lời kể và suy nghĩ
(ngoài ngoặc kép), thuật ngữ lệch bảng, câu bị động, chỗ dịch từng chữ: **không tự sửa**,
đưa vào bảng hỏi cuối. Sửa xong chạy lại lệnh dịch ở bước 6 để dựng lại EPUB từ cache.

Lỗi kỹ thuật (thiếu thẻ, link, chương chưa dịch) thì tự sửa hoặc chạy lại. Lỗi phải
đổi câu chữ thì đưa vào bảng hỏi cuối. Cùng một lỗi sửa 3 lần
không được thì dừng và báo.

## Bảng hỏi cuối

Gom theo loại để người dùng duyệt cả nhóm. **Mỗi thuật ngữ hoặc kiểu lỗi một dòng**, không
liệt kê từng chỗ:

|Số|Loại|Đang là → đề xuất|Số chỗ|Ví dụ (1-2 câu, kèm chương)|
|---|---|---|---|---|

Loại: thuật ngữ, đại từ ở lời kể, câu bị động thiếu "được/bị", dịch từng chữ, sai nghĩa,
khác. Cùng một thuật ngữ có nhiều cách dịch thì vẫn một dòng, ghi số chỗ của từng cách. Lỗi
sai nghĩa mỗi câu một khác thì mỗi câu một dòng. Danh sách đủ từng chỗ để trong
`books/<ten>/loi-chu.md`, để khi được duyệt thì sửa đúng nhóm đó.

## Xong

Chỉ báo "xong" khi: không thiếu chương, lint không còn `HIGH` (trừ chỗ đang hỏi), và
đạt mọi điều kiện "Xong" của `format-epub`, gồm cả tự xem ảnh chụp trang. Model không
xem được ảnh thì ghi "chưa xem trang" và không được báo xong.

**Bản trích, bản thử:** dừng ở `books/`, không chép vào `Light Novel/`, không nối nhật ký
của kho, kể cả khi mọi phép kiểm tra đều đạt.

Báo cáo cuối thêm dòng `Usage:` trong log để biết chi phí.

## Ý chủ sách

Khi chủ sách chê hoặc sửa một điều áp dụng được cho sách khác, thêm một dòng vào đây.
Chuyện riêng của một cuốn thì ghi vào nhật ký của bộ đó.
