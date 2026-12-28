# Nori

Bộ hướng dẫn và công cụ để một agent (Claude Code, OpenCode) làm trọn một ebook tiếng Việt: đọc hiểu
truyện, soạn glossary và bảng xưng hô, gọi model dịch, kiểm tra, format cho máy đọc Boox Poke 6. Bạn
chỉ yêu cầu và duyệt.

- **Dịch** tiểu thuyết tiếng Anh, Nhật, Trung sang tiếng Việt. Agent hỏi bạn đúng hai lần: duyệt
  glossary, xưng hô và chương thử; rồi duyệt các chỗ cần sửa chữ ở cuối.
- **Format** EPUB tiếng Việt, giữ nguyên chữ và ảnh, có so sánh tự động với bản gốc.

Dành cho sách bạn có quyền dùng, để đọc cá nhân. Sách không bao giờ vào git.

## Cài đặt

Cần Python 3.10 trở lên.

```bash
python -m venv .venv
```

```bash
.venv/bin/pip install -r requirements.txt
```

Để dịch, chép `.env.example` thành `.env` rồi điền key của [OpenRouter](https://openrouter.ai/settings/keys)
hoặc [DeepSeek](https://platform.deepseek.com/api_keys). Chỉ format thì không cần key.

Để format, cài thêm `epubcheck`, `firefox` và ImageMagick (`magick`); thiếu cái nào thì bước kiểm tra
tương ứng được ghi là chưa chạy. Chuyển PDF cần thêm `pip install pymupdf ebooklib`.

## Bắt đầu

Mở agent ở thư mục này rồi nói, ví dụ:

- "Dịch cuốn ~/Downloads/volume-1.epub"
- "Dịch tiếp cuốn volume-1"
- "Format cuốn ~/Downloads/truyen.epub"
- "Cuốn volume-1 đang tới đâu rồi?"

Agent đọc [AGENTS.md](AGENTS.md) rồi tự đi tiếp. Sách đang làm nằm ở `books/<tên>/`, sách xong ở
`books/Epub/`.

Dịch một tập khoảng 80 nghìn từ tiếng Anh tốn chừng 0,5 tới 0,7 USD với model mặc định (ước tính theo giá
tháng 10/2026, truyện nhiều hội thoại). Số thật nằm ở dòng `Usage:` cuối mỗi lần chạy.

## Trong repo có gì

|Chỗ|Là gì|
|---|---|
|`.agents/skills/`|quy trình dịch và quy trình format mà agent làm theo|
|`nori/`|công cụ agent gọi: `python -m nori`|
|`examples/`|mẫu glossary, cast, instructions|
|`docs/`|luật và lý do, cho người sửa code|
|`tests/`|test, không cần mạng hay key|
