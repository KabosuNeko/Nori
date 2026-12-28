# File hỗ trợ

Ba file chữ để cạnh `source.epub`, công cụ tự nạp. Thiếu file nào cũng dịch được. Tên có thể kèm tên sách
để dành riêng một tập: `tap-1.glossary.txt` thắng `glossary.txt`. Dòng bắt đầu bằng `#` là ghi chú.
`<TAB>` là phím tab thật; dòng sai dạng thì lệnh dừng và nói dòng nào. Mẫu ở `examples/`.

## glossary.txt

`từ gốc[|cách viết khác]<TAB>bản dịch[<TAB>loại]`

|Loại|Nghĩa|Lint|
|---|---|---|
|`hard_locked` (mặc định)|luôn dùng đúng bản dịch này|HIGH nếu thiếu|
|`preferred`|nên dùng|LOW|
|`context_dependent`|tùy cảnh|không kiểm|
|`forbidden`|cột bản dịch là các cách viết cấm, cách nhau bằng `\|`|HIGH nếu có|

```text
Kazuma	Kazuma
Turbo Zone|Turbo	Khu Vực Tăng Tốc	preferred
Villain	Kẻ xấu|Tên xấu	forbidden
```

- Mỗi từ gốc một mục. Từ gốc lặp nhiều phải có mục riêng, không chỉ có cụm chứa nó: có `healing magic`
  thì phải có `magic`.
- Một câu hay khẩu hiệu phải dịch y hệt mỗi lần cũng là một mục.
- Chỉ mục có mặt trong đoạn mới được gửi, nên glossary dài không làm tốn thêm.

## cast.txt

`tên<TAB>mô tả ngắn, xưng hô`

- **Tên viết đúng như bản gốc gọi**, kể cả khi không phải tên riêng: `My little sister`, không phải `Em gái`.
  Công cụ nhắc xưng hô cạnh lời thoại theo tên có mặt trong đoạn gốc.
- **Ghi cả hai chiều ở dòng của người kia**, vì người kể ngôi thứ nhất hiếm khi có tên trong đoạn:
  `A nói với X: xưng .., gọi ..; X nói với A: xưng .., gọi ..`, và `lời kể gọi X là ..`.
- **Nói một mình và nghĩ trong đầu** phải có luật riêng cho người kể và nhân vật chính. Thiếu nó, model xưng lúc
  "tôi", lúc "anh", lúc "tao" với chính mình. Ghi vào dòng `@pov` hoặc một dòng không có `<TAB>`: hai loại này luôn
  được nhắc cạnh lời thoại, còn dòng `tên<TAB>...` chỉ được nhắc khi tên có trong đoạn.
- **Xưng hô đổi giữa truyện** thì tách thành dòng theo chương, đếm theo spine từ 1:

```text
@ch1-7 A và B: xưng "tôi", gọi "cậu"
@ch8+ A xưng "anh", gọi B là "em"
@pov ch1-4: A (lời kể xưng "tôi"; nói một mình hoặc nghĩ trong đầu xưng "mình")
@pov ch5: B (lời kể xưng "tôi"; nói một mình hoặc nghĩ trong đầu xưng "mình")
```

Dòng không có `@ch` được gửi cho **mọi** chương, nên không được chứa điều trong mục "Không được lộ".

## instructions.txt

Giọng văn và lưu ý chung của cuốn này, dưới 200 từ (`wc -w`), gửi kèm mọi lượt gọi. Lấy ý từ
`examples/instructions.txt`, không chép cả file. Không ghi điều "Không được lộ".
