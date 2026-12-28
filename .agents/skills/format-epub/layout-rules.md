# Quy ước trình bày

Lấy từ `books/Epub/AGENTS.md`. Mục tiêu: đẹp như ebook bày bán, hợp Boox
Poke 6 (6 inch, đen trắng, 1072x1448, 300 ppi).

## CSS

Bỏ những gì NeoReader tự xử lý:

- `font-family`, font nhúng (trừ font ký hiệu đặc biệt), `font-size` của `body`/`p`
- `line-height`, `letter-spacing`, `word-spacing` (`line-height: 0` của `sup`, `sub` được giữ)
- `margin`/`padding` trái phải của `body`, `@page`
- `color`, `background-color`
- `width`/`height` cố định của khối chữ

Chỉ giữ CSS thuộc cấu trúc sách: `text-indent`, `margin` trên dưới của đoạn, tiêu
đề, ngắt trang chương, đậm và nghiêng, thơ, trích dẫn, căn giữa hoặc phải có chủ
ý, ảnh `max-width: 100%`, bảng, code, chú thích.

|Mục|Quy ước|Trong `style.css`|
|---|---|---|
|Đơn vị|Chỉ dùng `em` hoặc `%`| |
|Khoảng cách đoạn|`margin: 1.32em 0` (đúng một dòng trống)|`p`|
|Thụt đầu dòng|`text-indent: 0` cho mọi đoạn|`p`|
|Căn lề|`text-align: justify`, mọi đoạn thẳng hàng bên trái|`p`|
|Tên chương|`h1`, 1.35em, đậm, giữa trang. Số chương là dòng nhỏ phía trên|`h1`, `h1 .num`|
|Tên phần|`h2`, 1.15em, đậm, giữa trang|`h2`|
|Ngắt cảnh|Giữa trang, cách trên dưới 1.5em, giữ ký hiệu của bản gốc|`p.br`, `hr`|
|Đổi góc nhìn (POV)|Giữa trang, đậm|`p.pov`|
|Ghi chú người dịch, lời tác giả|Giữ lại, 0.9em|`.note`|
|Khoảng nghỉ vốn là đoạn trống|Chỉ ở chỗ chuyển cảnh: đổi nơi, nhảy thời gian. Đoạn trống khác thì bỏ|`p.gap`|
|Căn giữa, căn phải có chủ ý|Giữ|`p.c`, `p.r`|
|Thơ, thư, trích dẫn|Thụt hai bên, giữ nghiêng nếu gốc nghiêng|`.q`|

Ví dụ tiêu đề: `<h1><span class="num">Chương 1:</span> Tên chương</h1>`. Giữ đủ
chữ, dấu câu và khoảng trắng của bản gốc.

## Bố cục

- Mỗi chương một file, bắt đầu ở trang mới. Chương bị cắt thành nhiều file thì ghép lại,
  trừ khi mỗi file có tiêu đề riêng, như "Chương 9 (part 1)" và "Chương 9 (part 2)".
- Dòng gạch `_____` hay `-----` cũng là ngắt cảnh. Lời bạt, lời tác giả, phần chú thích
  có tiêu đề riêng thì tiêu đề là `h2`, nội dung là `.note`.
- Mỗi lời thoại của một người là một đoạn riêng. Không chắc chỗ tách thì để nguyên.
- Chỉ thụt vào hoặc căn giữa khi bản gốc cố ý nhấn mạnh: trích dẫn, thư, thơ, lời
  đề từ, phụ đề chương. Không tự chọn câu để nhấn mạnh.
- Giữ chữ nghiêng và đậm đúng bản gốc.
- Chú thích để cuối chương của nó, link hai chiều.

## Ảnh

Không đổi dữ liệu ảnh, chỉ đổi cách hiển thị.

- `max-width: 100%`, giữa trang, không cắt ngang trang: `<div class="pic"><img .../></div>`.
- Ảnh dọc thêm class `tall` (84-90%) để vừa một trang. Biểu tượng trong dòng: class `ic`.
- Bìa dùng đúng cách đó, không dùng SVG hay `<style>` riêng: ảnh nhỏ thì để nhỏ, kéo
  kín màn hình sẽ mờ và bị cắt.
- Mỗi ảnh có `alt`.
- Ảnh có cạnh ngắn dưới 1072 px, bìa rộng dưới 1400 px, ảnh mờ, mã QR, viền trắng
  từ PDF: xem ở 100% rồi mới nêu trong câu hỏi cuối. Không kết luận chỉ từ số pixel.
- Bản light novel phát hành chính thức: luôn giữ nguyên ảnh.

## Thông tin sách

- EPUB 3, có `nav.xhtml` và `toc.ncx`, đủ mọi chương trong mục lục, chương lồng dưới tên
  phần nếu sách có phần. Chữ trong mục lục giống hệt tiêu đề trong trang.
- Tên sách, tác giả (`aut`), người dịch (`trl`), ngôn ngữ `vi`, tên bộ và số tập.
  Không ghi người dịch thành tác giả.
- Khai báo bìa. Mỗi tập một mã sách riêng; mã cũ hợp lệ thì giữ.
- Tên file `<Tên bộ> - Tập NN.epub`.

## Chữ của trang web được tự xóa

Theo mục "Chữ đã bỏ" trong `NHAT-KY-SUA-KHO.md`. Ghi số chỗ từng loại vào nhật ký.

|Loại|Nhận ra bằng|
|---|---|
|Đầu trang dtv-ebook|Tên sách, tác giả, `www.dtv-ebook.com` lặp ở đầu mỗi chương|
|Tên tập lặp ở mỗi chương|Giữ ở chương đầu của tập nếu file gộp nhiều tập|
|Dòng thống kê hako|`Độ dài: N từ - Lần cuối: ... - Bình luận: N`, `- Độ dài: N từ - Cập nhật: ...`, `N Bình luận`|
|Danh sách chương của trang web|Danh sách link, thay bằng mục lục|
|Trang mục lục cũ|Thay bằng mục lục mới|
|Nhãn|`Truyện dịch` đứng một mình|
|Tên trang web|Đứng một mình một dòng|

Khác mẫu trên, dù trông giống rác, thì giữ lại và hỏi ở cuối. Tên nhóm dịch, người
dịch, người biên tập, lời người dịch và lời tác giả là ghi công: luôn giữ.

## Dấu câu

Chuẩn là “ ”, ‘ ’, … và một khoảng trắng giữa các từ.

- **Sách web, fan dịch:** tự áp dụng bằng lệnh `punctuation`, ghi số chỗ. Nó không thêm dấu
  ngoặc bị thiếu mà liệt kê để hỏi.
- **Bản phát hành chính thức:** không áp dụng, gom vào câu hỏi cuối với số chỗ và vài ví dụ.

Ngoài công cụ đó, khoảng trắng cũng là chữ: không gộp, không xóa, không đổi `&nbsp;`. Khi
dựng lại trang đừng dùng `split()` hay `strip()` trên chữ của truyện.
