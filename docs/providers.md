# Provider

|provider|Model mặc định|Key trong `.env`|
|---|---|---|
|`openrouter` (mặc định)|`deepseek/deepseek-v4.1-flash`|`OPENROUTER_API_KEY_1`, `_2`, ...|
|`deepseek`|`deepseek-flash`, cũng là V4.1-Flash|`DEEPSEEK_API_KEY_1`, `_2`, ...|

- Không tự đổi provider: máy chủ khác đổi giọng văn giữa sách. `openrouter` còn khóa đúng một máy chủ,
  `OPENROUTER_HOST` trong `nori/model.py`, hiện là `deepinfra/fp8`. Tên này khớp cả bản flex và priority của
  nó, nên request gửi kèm `service_tier: "default"` để chỉ dùng bản thường
  ([tài liệu OpenRouter](https://openrouter.ai/docs/guides/routing/provider-selection)).
- Máy chủ bị khóa ngừng phục vụ model thì lần chạy dừng ở lỗi 404 đầu tiên và nói đổi ở dòng nào. Chọn máy chủ
  khác thì dịch thử một chương trước. `--no-or-lock` để OpenRouter tự chọn, mỗi lượt gọi có thể một nơi.
- Nhiều key: hết lượt, hết tiền hoặc bị từ chối thì sang key kế. Hết sạch key thì cả lần chạy dừng ngay.
- Lỗi mạng hoặc 5xx: chờ 5, 15, 45 giây rồi báo lỗi chương đó. Trả lời sai dạng hoặc bị cắt vì quá dài thì chia đôi
  đoạn rồi gửi lại, xuống tới từng khối.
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
  <https://openrouter.ai/api/v1/models>. `deepinfra/fp8` tháng 12/2026: 0,14 USD gửi, 0,42 USD nhận cho mỗi
  triệu token.
- `deepseek` đắt gấp đôi trong giờ cao điểm: 08:00-11:00 và 13:00-17:00 giờ Việt Nam, thứ Hai tới thứ Sáu.
- QA thêm một lượt gọi mỗi chương, gửi lại cả bản gốc lẫn bản dịch.
- Nhắc xưng hô trước từng lời thoại chiếm khoảng hai phần ba chữ gửi đi ở truyện nhiều hội thoại
  (một bản trích 3 chương: 451 nghìn ký tự, còn 170 nghìn nếu dùng `--hint-once-per-chunk`). Thử thật ba
  chương, mỗi kiểu một lần: nhắc từng lời sai xưng hô 10/129 lời thoại, nhắc một lần sai 16/129; tiền 0,052 so với
  0,018 USD. Lỗi của kiểu nhắc một lần dồn vào một chương,
  nơi model trôi khỏi luật giữa đoạn, nên mặc định vẫn là nhắc từng lời. Đổi lại,
  nhắc từng lời đôi khi làm model chép cả lời nhắc hoặc trả sai dạng, phải gọi lại.
