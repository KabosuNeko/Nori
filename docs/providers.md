# Provider

|provider|Model mặc định|Key trong `.env`|
|---|---|---|
|`openrouter` (mặc định)|`deepseek/deepseek-v4.1-flash`|`OPENROUTER_API_KEY_1`, `_2`, ...|
|`deepseek`|`deepseek-flash`, cũng là V4.1-Flash|`DEEPSEEK_API_KEY_1`, `_2`, ...|

- Không tự đổi provider: máy chủ khác đổi giọng văn giữa sách. `openrouter` còn khóa một máy chủ
  (`StreamLake`); máy chủ đó ngừng chạy thì mới dùng `--no-or-lock`.
- Nhiều key: hết lượt, hết tiền hoặc bị từ chối thì sang key kế. Hết sạch key thì cả lần chạy dừng ngay.
- Suy luận (reasoning) phải tắt trong request: nó ăn hết phần trả lời và có thể trả về chữ rỗng.
- Thêm provider: một mục trong `PROVIDERS`, và nhánh tắt suy luận trong `request_body()`.

## Thông số đã đo, đừng chỉnh theo cảm giác

|Thông số|Giá trị|Vì sao|
|---|---|---|
|Từ nguồn mỗi lượt gọi|2.500; `deepseek` 2.000|DeepSeek chỉ trả tối đa 8.192 token, dài hơn là bị cắt|
|Ký tự mỗi lượt gọi|16.000|chặn trên cho nguồn không có khoảng trắng|
|Token trả lời|12.000|đủ cho 2.500 từ nguồn|
|`temperature`, `top_p`, `frequency_penalty`|0,38; 0,88; 0,05|giữ giọng đều trong bản dịch dài|
|`temperature` khi QA|0,1|kết luận ổn định|
|Nghỉ giữa các lượt gọi|1 giây; `deepseek` 0|giới hạn lượt gọi của OpenRouter|

## Chi phí

- Giá phần trả lời cao gấp nhiều lần phần gửi: so model thì so giá output. Bảng giá:
  <https://openrouter.ai/api/v1/models>.
- `deepseek` đắt gấp đôi trong giờ cao điểm: 08:00-11:00 và 13:00-17:00 giờ Việt Nam, thứ Hai tới thứ Sáu.
- QA thêm một lượt gọi mỗi chương, gửi lại cả bản gốc lẫn bản dịch.
- Nhắc xưng hô trước từng lời thoại chiếm khoảng hai phần ba chữ gửi đi ở truyện nhiều hội thoại
  (đo trên một bản trích 3 chương, 13 lượt gọi: 451 nghìn ký tự, còn 170 nghìn nếu dùng
  `--hint-once-per-chunk`). Chưa đo chất lượng xưng hô khi bật cờ này nên mặc định vẫn nhắc từng chỗ.
