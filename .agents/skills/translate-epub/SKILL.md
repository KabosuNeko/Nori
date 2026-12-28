---
name: translate-epub
description: Dịch trọn một EPUB tiếng Anh, Nhật hoặc Trung sang tiếng Việt, từ hiểu truyện, soạn glossary, xưng hô, dịch thử, tới bản đã format. Dùng khi người dùng nói "dịch cuốn này", "dịch tiếp", "dịch EPUB". Không dùng cho sách đã là tiếng Việt.
---

# Dịch EPUB

Có đúng hai lần hỏi: một lần trước khi dịch cả cuốn, một lần ở cuối. Ngoài ra tự làm hết.

## Ranh giới

|Tự làm, không hỏi|Hỏi|Không bao giờ|
|---|---|---|
|Đọc cả cuốn, tra mạng, soạn file hỗ trợ|Duyệt bản nháp và chương thử, trước khi dịch cả cuốn|Tự viết lại câu đã dịch|
|Dịch thử, dịch lại chương lỗi kỹ thuật|Sửa chữ, câu nghi dịch sai, ở cuối|Tìm hay đọc bản dịch tiếng Việt có sẵn của cuốn đó|
|Sửa đại từ **trong ngoặc kép** cho đúng bảng đã duyệt|Đại từ ở lời kể và suy nghĩ, thuật ngữ lệch bảng, câu bị động, chỗ dịch từng chữ| |
|Format theo skill `format-epub`|Tên sách, tác giả chưa chắc, ở cuối| |
| |Đổi provider hoặc model| |

## Các bước

Chạy ở gốc repo. `<ten>` là tên ngắn không dấu. `nori` dưới đây là `.venv/bin/python -m nori`.

**Mở phiên mới hay bị đứt giữa chừng:** `nori status books/<ten>` cho biết đang ở bước nào. Việc máy không
tự biết thì ghi mốc ngay lúc xảy ra bằng `nori mark`, đúng chỗ các bước dưới đây nhắc.

1. **Chuẩn bị.** `git check-ignore -q books/x.html` phải thành công, nếu không thì dừng. Chép sách thành
   `books/<ten>/source.epub`, ghi `sha256sum` của file nguồn và `source.epub` vào `books/<ten>/source.sha256`.
   Rồi thử sách và backend:

   ```bash
   .venv/bin/python -m nori translate books/<ten>/source.epub --dry-run --out books/<ten>/dry.epub
   ```

   ```bash
   .venv/bin/python -m nori translate --text "Hello world"
   ```

   - Sách không đọc được: `nori repair books/<ten>/source.epub` nói lỗi gì. Sửa trên bản chép rồi dùng bản đó
     làm `source.epub`, ghi lại mã; không sửa được thì dừng và báo.
   - Backend lỗi hay hết tiền: dừng và báo, không tự đổi sang cái kia. Chỉ thêm `--provider deepseek` khi
     người dùng nói. Đã thêm cờ nào thì dùng cờ đó cho mọi lệnh sau.
   - So số chương với mục lục gốc (trang mục lục, `toc.ncx`, trang nhà xuất bản). Thiếu chương, không có phần
     kết, hay có bản dài hơn cùng tên thì đây là **bản trích**; không chắc thì đưa vào lần hỏi một.
2. **Hiểu truyện.** Làm theo [read-the-book.md](read-the-book.md), ghi `books/<ten>/context.md`.
3. **Soạn file hỗ trợ** `glossary.txt`, `cast.txt`, `instructions.txt` từ `context.md`, theo
   [support-files.md](support-files.md). Tập sau của một bộ thì bắt đầu từ file của tập trước. Trong `cast.txt`, người
   kể và từng nhân vật chính phải có luật cho lúc **nói một mình hoặc nghĩ trong đầu**. Rồi soi glossary:

   ```bash
   .venv/bin/python -m nori terms books/<ten>
   ```

   Thêm mục cho thuật ngữ thật còn thiếu, sửa mục mâu thuẫn hoặc không có trong sách, bỏ qua từ thường.
4. **Dịch thử một chương.** `<N>` là số thứ tự trong spine của chương truyện đầu tiên. Dùng chung cache nên
   phần này không phải dịch lại.

   ```bash
   .venv/bin/python -m nori trial books/<ten>/source.epub <N> books/<ten>/trial.epub
   ```

   ```bash
   .venv/bin/python -m nori translate books/<ten>/trial.epub --cache-dir books/<ten>/source_vi_cache --out books/<ten>/trial_vi.epub
   ```

   Tự đọc chương thử cạnh bản gốc. Một cặp nhân vật đổi cách xưng giữa chừng, lời thoại gán nhầm người, thuật
   ngữ dịch từng chữ thì sửa file hỗ trợ, `retranslate` (bước 5) rồi dịch thử lại.
5. **Hỏi lần một.** Đưa glossary, bảng xưng hô, đường dẫn chương thử kèm vài đoạn gốc và dịch, và mọi điều
   "chưa chắc" trong `context.md`. **Dừng chờ trả lời.** Áp dụng câu trả lời, chạy lại `nori terms`, rồi ghi mốc:

   ```bash
   .venv/bin/python -m nori mark books/<ten> approved "<chủ sách đổi gì>"
   ```

   Có đổi glossary hay xưng hô thì `nori status` liệt kê chương nào đã cũ. Đưa chúng ra khỏi cache:

   ```bash
   .venv/bin/python -m nori retranslate books/<ten> <số chương>
   ```
6. **Dịch cả cuốn.** Chạy nền. Đứt giữa chừng thì chạy lại đúng lệnh này, nó chỉ dịch chương thiếu.

   ```bash
   .venv/bin/python -m nori translate books/<ten>/source.epub --parallel 4 --out books/<ten>/translated.epub > books/<ten>/translate.log 2>&1
   ```

   Lệnh phải kết thúc với mã 0. Mã 1 thì cuối log ghi chương nào chưa dịch và vì sao.
7. **Kiểm tra bản dịch** theo vòng lặp dưới đây.
8. **Format.** Bản dịch đạt thì ghi lỗi chữ chờ hỏi vào `books/<ten>/text-issues.md` và chuyển sang format trong
   phiên mới, đừng kéo hội thoại cũ theo:
   - Có công cụ agent con: giao đúng một câu "Format `books/<ten>/translated.epub` theo skill `format-epub`, làm
     trong `books/<ten>-format/`". Bản trích thì thêm "đây là bản trích, không giao". Nhận kết quả, gộp phần
     cần hỏi.
   - Không có: dừng ở đây, đưa người dùng câu đó để mở phiên mới.

   Khi format, `translated.epub` là bản gốc.

Để đỡ tốn token: không đọc mã nguồn, không đọc lại file đã đọc, chỉ in phần cần xem.

## Vòng kiểm tra bản dịch

Có lỗi thì sửa rồi chạy lại từ đầu vòng.

1. **Lint** không còn `HIGH`, trừ chỗ đang chờ hỏi:

   ```bash
   .venv/bin/python -m nori translate books/<ten>/source.epub --lint
   ```

2. **Đọc báo cáo QA** `source_vi_cache/*.qa.json`. Đây là ý của model: báo sai khoảng một nửa, và **không bắt được xưng
   hô đáng tin**. Lần thử thật nó báo 0 lỗi xưng hô ở chương có 3 lỗi. Báo cáo sạch không thay cho bước 3. Với từng
   lỗi `HIGH`:
   - `quote_found: false` là câu trích không có trong chương: bỏ qua.
   - Mở câu gốc và câu dịch, xét theo `cast.txt`. Loại các phát hiện sai hay gặp: bắt lời kể ("tôi nói") phải đổi
     như lời thoại, chê viết hoa đầu câu, đòi xưng hô lịch sự với nhân vật cố ý thô lỗ, tự nói "không phải lỗi".
   - Phát hiện đúng thì xử lý theo bảng Ranh giới: tự sửa đại từ trong ngoặc kép, còn lại đưa vào bảng hỏi cuối.
3. **Rà xưng hô từng lời thoại, cả cuốn**, không chỉ đầu, giữa, cuối. Đọc `cast.txt`, rồi đi từng chương:

   ```bash
   .venv/bin/python -m nori dialogue books/<ten> <số chương>
   ```

   Lệnh in mọi lời thoại có đại từ cạnh câu gốc, `[số]` là thứ tự khối; phần cuối là chỗ lời kể có "tao", "mày".
   Chương dài được chia phần: còn dòng `CÒN NỮA` thì chạy đúng lệnh nó in ra để đọc phần kế. Lệnh không biết ai nói
   và không chấm. Với mỗi lời thoại: ai nói với ai, rồi so với `cast.txt`, cả hai chiều.
   Hay sai nhất ở: tin nhắn, lúc cãi nhau, câu nói một mình, nói về người đang đứng đó ở ngôi ba, và ngay sau khi quan
   hệ đổi. Rà đủ mọi phần, tới dòng `Hết chương`, mới ghi chương đó vào
   `books/<ten>/address.md`, kể cả chương 0 lời thoại:

   ```text
   |Chương|Lời thoại có đại từ|Chỗ sai|
   |---|---|---|
   |5|80|[54] Leon nói với Luxion: tôi -> tao; [76] Leon gọi Marie: anh -> cô|
   ```

   Số chương là thứ tự trong spine, không phải số in trong sách. `cast.txt` không có luật cho cặp đó thì ghi "chưa
   chắc" và đưa vào bảng hỏi cuối, đừng tự đặt luật. Rà hết cuốn rồi mới sửa một lượt, theo mục **Sửa đại từ**.
4. **Đọc đối chiếu** gốc và dịch ở đầu, giữa, cuối sách: tên riêng, đoạn sót, giọng kể, câu bị động thiếu "được" hay
   "bị", thuật ngữ và thành ngữ dịch từng chữ.
5. Xong cả bốn, và `address.md` đủ mọi chương, thì ghi mốc:

   ```bash
   .venv/bin/python -m nori mark books/<ten> reviewed
   ```

**Sửa đại từ.** Không thay cả đoạn, không sửa thẳng vào file. Ghi mỗi chỗ một dòng `cụm cũ<TAB>cụm mới` vào
`books/<ten>/fixes.tsv` rồi chạy:

```bash
.venv/bin/python -m nori pronouns <file .html trong source_vi_cache> books/<ten>/fixes.tsv
```

Chữ ngoài ngoặc kép, thẻ, hay từ không phải đại từ bị đổi thì nó giữ nguyên file và báo dòng sai. Sửa xong chạy
lại lệnh ở bước 6 để dựng lại EPUB từ cache.

**Chương hỏng kỹ thuật** (thiếu đoạn, mất ảnh, còn chữ gốc) mà lần tự dịch lại không cứu được: `retranslate` rồi
chạy lại bước 6. Dịch lại là mất chỗ sửa tay của chương đó, nên làm trước khi sửa đại từ. Cùng một lỗi sửa 3 lần
không được thì dừng và báo.

## Bảng hỏi cuối

Gom theo loại để người dùng duyệt cả nhóm. **Mỗi thuật ngữ hoặc kiểu lỗi một dòng**, không liệt kê từng chỗ:

|Số|Loại|Đang là → đề xuất|Số chỗ|Ví dụ (1-2 câu, kèm chương)|
|---|---|---|---|---|

Loại: thuật ngữ, đại từ ở lời kể, câu bị động thiếu "được/bị", dịch từng chữ, sai nghĩa, khác. Một thuật ngữ có
nhiều cách dịch thì vẫn một dòng, ghi số chỗ của từng cách. Lỗi sai nghĩa thì mỗi câu một dòng. Danh sách đủ từng
chỗ để trong `books/<ten>/text-issues.md`, để khi được duyệt thì sửa đúng nhóm đó.

## Xong

Chỉ báo "xong" khi không thiếu chương, lint không còn `HIGH` ngoài chỗ đang hỏi, và đạt mọi điều kiện "Xong" của
`format-epub`. Bản trích hay bản thử dừng ở `books/`.

Báo cáo cuối thêm các dòng `Usage:` trong log để biết chi phí.

## Ý chủ sách

Khi chủ sách chê hoặc sửa một điều áp dụng được cho sách khác, thêm một dòng vào đây. Chuyện riêng của một cuốn thì
ghi vào nhật ký của bộ đó.
