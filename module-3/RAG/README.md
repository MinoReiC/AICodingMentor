# Module 3 — Pipeline kho tri thức lập trình

Pipeline Python triển khai bước nhập liệu kho chung của FR-AI-04 trong SRS. CLI duyệt thư mục nguồn, trích xuất văn bản, chia chunk, tạo embedding theo batch và lưu vào collection `knowledge_chunks` của ChromaDB. Lệnh `query` giúp kiểm tra truy xuất bằng một câu hỏi thực tế.

## Chạy trên Windows

Từ thư mục gốc của repository, dùng PowerShell với Python 3.12.

```powershell
cd module-3/RAG
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
.\.venv\Scripts\python.exe -m knowledge_rag seed --device cpu
.\.venv\Scripts\python.exe -m knowledge_rag query "Vì sao truy cập list bị IndexError?" --top-k 3
```

Lần đầu chạy cần mạng để tải trọng số từ Hugging Face. Các lần sau có thể thêm `--offline` nếu máy đã có cache mô hình. Embedding chạy trên máy thông qua Sentence Transformers. ChromaDB lưu dữ liệu trong `.chroma/` cạnh README này và giữ dữ liệu qua các lần chạy.

Trên macOS/Linux, dùng `python3.12 -m venv .venv` và thay `.\.venv\Scripts\python.exe` bằng `.venv/bin/python` trong các lệnh.

## Nạp tài liệu

Lệnh mặc định nạp 9 tài liệu mẫu trong `corpus/` thuộc bốn nhóm theo SRS gồm Coding Best Practices, Sonar Rules, Design Patterns và Architecture Guidelines. Nội dung mẫu viết bằng tiếng Việt với ví dụ Python. Thêm tài liệu của nhóm vào thư mục chủ đề tương ứng, hoặc chỉ định một thư mục bằng `--source-dir`.

```powershell
.\.venv\Scripts\python.exe -m knowledge_rag seed --source-dir ./corpus --db-dir ./.chroma --language python --chunk-size 320 --overlap 48 --batch-size 16 --offline
```

| Đầu vào | Nội dung và vị trí lưu |
| --- | --- |
| PDF | Văn bản theo từng trang, với số trang bắt đầu từ 1. Trang trống hoặc trang scan được báo trong log. PDF scan hoàn toàn cần chạy OCR trước. |
| DOCX | Đoạn văn, bảng và tiêu đề theo thứ tự trong thân tài liệu. Chunk giữ tiêu đề gần nhất khi có. |
| Markdown, TXT | Văn bản UTF-8. Markdown dùng tiêu đề đầu tiên dạng `# Tên tài liệu` ở dòng đầu. Thêm dòng `[source]: https://...` nếu cần lưu URL tham chiếu. |

CLI nhận file tối đa 20 MiB và bỏ qua các đuôi ngoài danh sách khi duyệt thư mục. File hỏng, PDF có mật khẩu và tài liệu rỗng được báo theo từng file. Seed tiếp tục xử lý các file còn lại và trả mã thoát 1 nếu có lỗi.

Chunk mặc định tối đa 320 token, tính cả prefix và token đặc biệt, với vùng chồng lấn 48 token. Bộ chia ưu tiên ranh giới đoạn hoặc dòng gần giới hạn và giữ thụt lề khi bắt đầu ở một dòng code.

Đường dẫn tương đối trong `--source-dir` xác định ID tài liệu. Dùng một thư mục nguồn thống nhất cho mỗi kho. Chạy lại cùng nội dung và cấu hình giữ nguyên số chunk. Nếu file thay đổi, seed ghi phiên bản mới trước rồi dọn chunk cũ. Nếu quá trình ghi bị gián đoạn, chạy lại cùng lệnh để hoàn tất cập nhật. Một tài liệu có thể xuất hiện với hai phiên bản trong khoảng từ lúc ghi đến lúc dọn. Seed cùng một DB local được khóa theo tiến trình. Việc đổi tên hoặc xóa file nguồn cần dọn bản ghi tương ứng trong ChromaDB, hoặc seed lại vào một thư mục DB mới.

## Cấu trúc bản ghi và truy xuất

- Chroma `ids` chứa UUID của chunk, `documents` chứa văn bản và `embeddings` chứa vector chuẩn hóa 384 chiều. Metadata giữ `document_id`, `document_title`, `chunk_index` bắt đầu từ 0, `language`, `tags`, `source`, `created_at` và vị trí trong tài liệu nếu có.
- Kho chung dùng `scope="global"` và `user_id="__global__"`. Sentinel biểu diễn `user_id=null` trong SRS vì Chroma yêu cầu giá trị metadata có kiểu cụ thể khi lọc. CLI truy vấn với `where={"scope": "global"}` và lấy tối đa 5 chunk. [Tài liệu bộ lọc Chroma](https://cookbook.chromadb.dev/core/filters/)
- Dùng `intfloat/multilingual-e5-small` với revision cố định. Tài liệu đi qua prefix `passage: `, câu hỏi qua `query: `. Kết quả in JSON và trả về khoảng cách cosine, giá trị nhỏ hơn tương ứng kết quả gần hơn. Khi AI Engine tích hợp bước truy xuất, có thể tái sử dụng `Embedder.query()` và truyền vector qua `query_embeddings`. Nếu đổi mô hình, tạo collection bằng cách seed vào thư mục DB mới. [Model card multilingual-e5-small](https://huggingface.co/intfloat/multilingual-e5-small)

Phạm vi bước này là nhập liệu và truy vấn thử kho chung trên ChromaDB local. Luồng upload kho cá nhân, truy xuất trong API phân tích và reranking thuộc các bước tích hợp AI Engine.

## Kiểm thử

```powershell
.\.venv\Scripts\python.exe -m pip install pytest
.\.venv\Scripts\python.exe -m pytest -q
```

Các bài kiểm thử tạo PDF và DOCX trong lúc chạy, kiểm tra giới hạn token, overlap, thứ tự nội dung, lỗi đầu vào và khả năng khôi phục seed khi ghi gián đoạn. Kiểm thử dùng ChromaDB local và embedding giả lập để chạy offline. Dùng lệnh `seed` và `query` ở trên để kiểm tra với mô hình thật.
