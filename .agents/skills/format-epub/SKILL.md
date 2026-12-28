---
name: format-epub
description: Format, làm đẹp hoặc sửa bố cục một EPUB tiếng Việt cho máy đọc Boox Poke 6, giữ nguyên chữ và ảnh. Dùng khi người dùng nói "format cuốn này", "làm đẹp ebook", "sửa mục lục, CSS, bố cục EPUB". Không dùng để dịch.
---

# Format EPUB

Làm trọn việc rồi mới báo. Không dừng giữa chừng để hỏi, trừ khi mục "Khi nào dừng" cho phép. Kho có
`books/Epub/AGENTS.md` thì luật ở đây thay cho "Hỏi trước, sửa sau" trong đó, vì mọi thay đổi chỉ nằm
trên bản mới.

## Ranh giới

|Tự làm, không hỏi|Gom lại, hỏi một lần ở cuối|Không bao giờ|
|---|---|---|
|CSS, bố cục, mục lục, lỗi đóng gói|Sửa chữ; dấu câu và khoảng trắng của bản phát hành chính thức|Dịch lại, viết lại câu|
|Xóa chữ của trang web đúng mẫu trong [layout-rules.md](layout-rules.md)|Chữ web chưa có mẫu| |
|Chuẩn dấu câu cho sách web, fan dịch (bước 4)|Đoạn có ngoặc kép không khớp cặp| |
|Tên sách, tác giả đã thấy rõ trong sách|Tên sách, tác giả chưa chắc|Đổi tên riêng, xưng hô|
| |Thay, cắt, xóa ảnh|Xóa ghi công, lời người dịch, lời tác giả|

Không làm mất dấu câu trong tiêu đề: "1." vẫn là "1.", không thành "1".

## Các bước

Chạy ở gốc repo. `<ten>` là tên ngắn không dấu của sách. Mở phiên mới thì chạy
`.venv/bin/python -m nori status books/<ten>` để biết đang ở đâu.

1. **Chuẩn bị.** `git check-ignore -q books/x.html` phải thành công, nếu không
   thì dừng. Tạo `books/<ten>/`, chép sách vào đó thành `source.epub`, ghi
   `sha256sum` của file nguồn và `source.epub` vào `books/<ten>/source.sha256`.
   Tìm tên bộ trong `books/Epub/NHAT-KY-SUA*.md`, nếu có, để không làm lại việc cũ. Nguồn là
   PDF thì `.venv/bin/python -m nori pdf sach.pdf -o books/<ten>/source.epub` trước.
2. **Khảo sát.** Chạy `.venv/bin/python -m nori repair books/<ten>/source.epub` (chỉ báo cáo) và
   `epubcheck books/<ten>/source.epub`. Giải nén: `unzip -q books/<ten>/source.epub -d books/<ten>/work`. Đọc OPF,
   CSS, mục lục và đầu, giữa, cuối của vài chương để hiểu cách sách đánh dấu
   tiêu đề, ngắt cảnh, thơ, thư, chú thích.
3. **Đọc [layout-rules.md](layout-rules.md)**, rồi sửa trong `work/`. Dùng
   [style.css](style.css) thay CSS cũ; class nào của sách mang nghĩa (nghiêng,
   đậm, căn giữa, thơ, chú thích) thì đổi sang class tương ứng, đừng bỏ.
   Sửa xong thì rà lại **từng dòng** của bảng CSS, "Bố cục", "Ảnh", "Thông tin sách"
   trong layout-rules.md với sách này, nhất là ngắt cảnh, ghi chú, lời tác giả, tên phần.
   Script sửa hàng loạt để trong `books/<ten>/`, không để trong repo.
4. **Đóng gói và kiểm tra** theo vòng lặp dưới đây. Sách web hoặc fan dịch: khi so chữ đã đạt
   thì chuẩn dấu câu, ghi lại số chỗ nó in ra, rồi chạy lại vòng kiểm tra với
   `--punctuation-fixed`:

   ```bash
   .venv/bin/python -m nori punctuation books/<ten>/work
   ```

   Cờ đó so hai lần: bỏ qua dấu câu, rồi so chính xác với bản gốc đã qua cùng lệnh
   `punctuation`. Lần hai mới bắt được ngoặc bị lật, khoảng trắng hay dấu lửng sai; chỗ lệch
   chỉ được là chữ web đúng mẫu hoặc phần đã duyệt. Đoạn nó báo không khớp cặp thì đưa vào
   câu hỏi cuối.
5. **Ghi nhật ký** `books/<ten>/changelog.md`: đã đổi gì, số chỗ chữ web đã xóa
   theo từng mẫu, số chỗ dấu câu từng loại, khoảng nghỉ đã giữ, phần chưa sửa.
6. **Giao sách** theo mục "Xong".

## Vòng kiểm tra

Một lệnh đóng gói `work/` thành `formatted.epub` rồi so chữ và ảnh, đếm lỗi bố cục,
chạy EPUBCheck, kiểm bản gốc và chụp trang cỡ Poke 6:

```bash
.venv/bin/python -m nori pack books/<ten> <trang> <trang> ...
```

Chọn trang: bìa, mục lục, một đầu chương, một trang có minh họa, và một trang có
ngắt cảnh, thơ hoặc chú thích nếu sách có. `trang.xhtml@40` bỏ qua 40 phần tử đầu để
chụp giữa hoặc cuối chương.

1. **So chữ và ảnh:** phải `KHỚP`, hoặc mọi chỗ lệch là chữ web đúng mẫu hay phần đã
   duyệt. Đọc từng chỗ lệch, đừng chỉ đếm.
2. **Bố cục:** ngắt cảnh chưa căn giữa, đoạn trống, tiêu đề thiếu trong mục lục. Sửa. Chỗ nào
   giải thích được vì sao để vậy thì ghi vào nhật ký, rồi thêm `--accept-layout`.
3. **EPUBCheck:** 0 fatal, 0 error, 0 warning.
4. **Xem trang:** mở **từng** ảnh trong `books/<ten>/screenshots/` bằng công cụ đọc ảnh. Nhìn
   bốn mép: chữ hay đường gạch có chạy ra ngoài, ảnh và bìa có mất góc không. Rồi nhìn
   tiêu đề có ở giữa, khoảng cách có đều không. Trang bị báo "có thể tràn lề" thì phải
   giải thích được hoặc sửa. Xem xong thì `.venv/bin/python -m nori mark books/<ten> seen`. Model
   không xem được ảnh thì ghi "chưa xem trang" và **không được báo xong**.

Có lỗi thì sửa `work/` rồi chạy lại lệnh trên, tới khi mọi mục `ĐẠT`. Riêng so chữ được phép còn
`LỆCH` (mã thoát 1) khi mọi chỗ lệch là phần nói ở mục 1. Kết quả chỉ có giá trị cho lần chạy cuối: đã sửa thêm dù một chữ thì chạy lại và mở lại ảnh. Không sửa công cụ kiểm tra.

## Khi nào dừng

Cùng một lỗi sửa 3 lần không được thì dừng và báo: lỗi gì, đã thử gì. Lỗi chỉ
hết khi phải sửa ảnh hay chữ thì đưa vào câu hỏi cuối.

## Xong

Chỉ báo "xong" khi lệnh `pack` cuối cùng đạt mọi mục (so chữ và ảnh, bố cục, EPUBCheck 0/0, bản
gốc không đổi), chỗ lệch chữ nào còn lại cũng là phần được phép và đã ghi nhật ký, và đã tự xem
ảnh chụp.

- **Còn điều cần hỏi:** hỏi một lần bằng bảng *vị trí / trước / sau / lý do*, để
  sách ở `books/<ten>/formatted.epub`. Được trả lời thì sửa và chạy lại vòng kiểm tra.
- **Bản trích hay bản thử** (thiếu chương so với mục lục gốc, hoặc yêu cầu nói vậy): dừng ở
  `books/`, không giao. Không chắc thì hỏi.
- **Không còn gì để hỏi:** chép vào `books/Epub/Light Novel/<Tên bộ>/<Tên bộ>
  - Tập NN.epub` (truyện một tập vào `Truyện lẻ/`), rồi nối nhật ký vào cuối file
  `NHAT-KY-SUA*.md` của bộ đó. Đích đã có file trùng tên thì hỏi, không ghi đè. Được đồng ý
  thay thì chép bản cũ thành `books/<ten>/previous.epub`, và đọc hết chỗ khác giữa hai bản:
  `.venv/bin/python -m nori compare books/<ten>/previous.epub books/<ten>/formatted.epub`.

Báo cáo cuối gồm: đã đổi gì, kết quả thật của từng phép kiểm tra, đường dẫn ảnh
chụp, điều còn cần hỏi, điều chưa kiểm tra.

## Ý chủ sách

Khi chủ sách chê hoặc sửa một điều áp dụng được cho sách khác, thêm một dòng vào
đây. Chuyện riêng của một cuốn thì ghi vào nhật ký của bộ đó.

- 2026-12-28: giữ dấu câu trong số chương, "1." không thành "1".
- 2026-12-28: sách web hoặc fan dịch thì tự áp dụng chuẩn dấu câu, không cần hỏi, ghi số
  chỗ vào nhật ký. Bản phát hành chính thức thì vẫn hỏi.
- 2026-12-28: đoạn trống dày và không đều là rác web, không phải khoảng nghỉ. Chỉ giữ
  khoảng nghỉ ở chỗ thật sự chuyển cảnh, liệt kê những chỗ đã giữ.
