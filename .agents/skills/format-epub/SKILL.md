---
name: format-epub
description: Format, làm đẹp hoặc sửa bố cục một EPUB tiếng Việt cho máy đọc Boox Poke 6, giữ nguyên chữ và ảnh. Dùng khi người dùng nói "format cuốn này", "làm đẹp ebook", "sửa mục lục, CSS, bố cục EPUB". Không dùng để dịch.
---

# Format EPUB

Làm trọn việc rồi mới báo. Không dừng giữa chừng để hỏi, trừ khi mục
"Khi nào dừng" cho phép. Luật ở đây thay cho "Hỏi trước, sửa sau" trong
`~/Projects/Epub/AGENTS.md`, vì mọi thay đổi chỉ nằm trên bản mới.

## Ranh giới

|Tự làm, không hỏi|Gom lại, hỏi một lần ở cuối|Không bao giờ|
|---|---|---|
|CSS, bố cục, mục lục, lỗi đóng gói|Sửa chữ, dấu câu|Ghi đè bản gốc|
|Xóa chữ của trang web đúng mẫu trong [quy-uoc.md](quy-uoc.md)|Chữ web chưa có mẫu|Dịch lại, viết lại câu|
|Tên sách, tác giả đã thấy rõ trong sách|Tên sách, tác giả chưa chắc|Đổi tên riêng, xưng hô|
| |Thay, cắt, xóa ảnh|Xóa ghi công, lời người dịch, lời tác giả|

Không làm mất dấu câu trong tiêu đề: "1." vẫn là "1.", không thành "1".

## Các bước

Chạy mọi lệnh ở gốc repo. `<ten>` là tên ngắn không dấu của sách.

1. **Chuẩn bị.** `git check-ignore -q books/x.html` phải thành công, nếu không
   thì dừng. Tạo `books/<ten>/`, chép sách vào đó thành `goc.epub`, ghi
   `sha256sum` của file nguồn và `goc.epub` vào `books/<ten>/goc.sha256`.
   Tìm tên bộ trong `~/Projects/Epub/NHAT-KY-SUA*.md` để không làm lại việc cũ.
2. **Khảo sát.** Chạy `.venv/bin/python repair.py books/<ten>/goc.epub` và
   `epubcheck books/<ten>/goc.epub`. Giải nén ra `books/<ten>/work/`. Đọc OPF,
   CSS, mục lục và đầu, giữa, cuối của vài chương để hiểu cách sách đánh dấu
   tiêu đề, ngắt cảnh, thơ, thư, chú thích.
3. **Đọc [quy-uoc.md](quy-uoc.md)**, rồi sửa trong `work/`. Dùng
   [style.css](style.css) thay CSS cũ; class nào của sách mang nghĩa (nghiêng,
   đậm, căn giữa, thơ, chú thích) thì đổi sang class tương ứng, đừng bỏ.
   Script sửa hàng loạt để trong `books/<ten>/`, không để trong repo.
4. **Đóng gói** thành `books/<ten>/sau.epub`:

   ```bash
   cd books/<ten>/work && rm -f ../sau.epub && zip -qX0 ../sau.epub mimetype \
     && zip -qrX9D ../sau.epub . -x mimetype
   ```

5. **Kiểm tra** theo vòng lặp dưới đây.
6. **Ghi nhật ký** `books/<ten>/nhat-ky.md`: đã đổi gì, số chỗ chữ web đã xóa
   theo từng mẫu, phần chưa sửa.
7. **Giao sách** theo mục "Xong".

## Vòng kiểm tra

Chạy đủ ba phép. Có lỗi thì sửa rồi chạy lại **cả ba**, tới khi đạt.

1. `.venv/bin/python repair.py --compare books/<ten>/goc.epub books/<ten>/sau.epub`
   Phải `KHỚP`, hoặc mọi chỗ lệch đều là chữ web đúng mẫu hay phần đã được
   duyệt. Đọc từng chỗ lệch, đừng chỉ đếm. Không sửa công cụ để cho qua.
2. `epubcheck books/<ten>/sau.epub`: 0 fatal, 0 error, 0 warning.
3. **Tự xem trang** cỡ Poke 6: bìa, một trang chữ, một đầu chương, một trang ảnh
   và một trang có ngắt cảnh, thơ hoặc chú thích nếu sách có.

   ```bash
   firefox --headless --no-remote --profile "$(mktemp -d)" --window-size=536,724 \
     --screenshot "$PWD/books/<ten>/anh/chuong.png" "file://$PWD/books/<ten>/work/<trang>.xhtml"
   magick books/<ten>/anh/chuong.png -colorspace Gray books/<ten>/anh/chuong-xam.png
   ```

   Muốn thấy đoạn giữa chương thì tăng chiều cao, ví dụ `536,2172` (ba màn hình).
   Mở từng ảnh bằng công cụ đọc ảnh và nhìn: chữ có tràn lề không, tiêu đề có ở
   giữa không, ảnh có bị cắt không, khoảng cách có đều không.
   Model không xem được ảnh thì ghi "chưa xem trang" và **không được báo xong**.

## Khi nào dừng

Cùng một lỗi sửa 3 lần không được thì dừng và báo: lỗi gì, đã thử gì. Lỗi chỉ
hết khi phải sửa ảnh hay chữ thì đưa vào câu hỏi cuối.

## Xong

Chỉ báo "xong" khi cả bốn điều đúng: `--compare` đạt, EPUBCheck 0/0, đã tự xem
ảnh chụp, và `sha256sum -c books/<ten>/goc.sha256` báo OK.

- **Còn điều cần hỏi:** hỏi một lần bằng bảng *vị trí / trước / sau / lý do*, để
  sách ở `books/<ten>/sau.epub`. Được trả lời thì sửa và chạy lại vòng kiểm tra.
- **Không còn gì để hỏi:** chép vào `~/Projects/Epub/Light Novel/<Tên bộ>/<Tên bộ>
  - Tập NN.epub` (truyện một tập vào `Truyện lẻ/`), rồi nối nhật ký vào cuối file
  `NHAT-KY-SUA*.md` của bộ đó. Đích đã có file trùng tên thì hỏi, không ghi đè.

Báo cáo cuối gồm: đã đổi gì, kết quả thật của từng phép kiểm tra, đường dẫn ảnh
chụp, điều còn cần hỏi, điều chưa kiểm tra.

## Ý chủ sách

Khi chủ sách chê hoặc sửa một điều áp dụng được cho sách khác, thêm một dòng vào
đây. Chuyện riêng của một cuốn thì ghi vào nhật ký của bộ đó.

- 2026-12-28: giữ dấu câu trong số chương, "1." không thành "1".
