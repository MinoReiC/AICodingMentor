# Thiết kế triển khai — Module 2 + Module 3

## Quyết định kiến trúc

- Module 2 (`module-2/app`) sở hữu Contract 1, `X-Client-Id`, session/history, database metadata và file gốc.
- Module 3 (`moudle-3/app`) cung cấp Contract 2 qua FastAPI, xác thực Bearer token nội bộ, phân tích Tree-sitter, ChromaDB và adapter Ollama.
- Module 3 chỉ nhận HTTP từ Backend đã xác thực; Ollama URL phải là HTTP loopback. Không gửi code/log sang model cloud.
- Hai hợp đồng có Pydantic schema và OpenAPI riêng. Module 2 từ chối response sai ID/level/schema hoặc vi phạm guardrails trước khi gửi cho client.

## Luồng chẩn đoán

1. `module-2/app/main.py` tạo request ID, chặn payload trên 100 KB và gắn correlation header.
2. `routers/debug.py` xác thực `X-Client-Id`; `services/parser.py` chuẩn hóa diagnostics/log và chọn tối đa 20 dòng mỗi phía quanh lỗi nếu vị trí nằm trong snippet.
3. `services/orchestrator.py` kiểm ownership, tải tối đa năm lượt history, ánh xạ ba cấp thành `Level 1`–`Level 3`, rồi gọi Module 3 với token nội bộ và timeout 25 giây.
4. `moudle-3/app/api.py` kiểm token/schema/ngôn ngữ. `static_analysis.py` phân tích cú pháp, symbols, control flow, assignments và dòng tuyệt đối.
5. `rag.py` truy vấn GLOBAL và, nếu được bật, USER theo client ID đã xác thực. RAG lỗi tạo warning nhưng không giả là đã lấy nguồn.
6. `diagnosis.py` dùng policy trong `runtime-policy.json`, gọi `ai.py` với Ollama local trong deadline tổng 22 giây, kiểm references/guardrails/AST bản sửa và dựng `confidence`/`validation`.
7. Module 2 xác thực Contract 2, lưu history nếu bật storage và trả Contract 1.

## Luồng tài liệu

Module 2 kiểm quyền và lưu file PDF/DOCX cùng metadata. Gateway gửi file qua API nội bộ Module 3; Module 3 trích nội dung theo trang, chunk, embedding và upsert vào collection ChromaDB persistent. Metadata chunk gồm `document_id`, `scope`, `user_id`, tên file, trang và ngôn ngữ. ID chunk xác định theo document/content version/index để đồng bộ lặp không nhân bản. Xóa tài liệu xóa vector trước rồi mới xóa file/metadata.

## Persistence, giới hạn và suy giảm

- ChromaDB, Hugging Face model cache, Ollama model store và pip cache đều được cấu hình vào `D:\RAG_AI_MENTOR`.
- PostgreSQL là backend ưu tiên; SQLite fallback chạy khi Postgres chưa khả dụng. Health thể hiện `degraded` để không che giấu tình trạng fallback.
- Khi `ENABLE_HISTORY_STORAGE=false`, history chỉ ở memory tối đa 30 phút và tối đa năm lượt; không ghi code/log vào memory store.
- API không thực thi code người dùng. AST kiểm tra tĩnh không chứng minh runtime behavior.
- Snapshot SRS trong workspace bị cắt tại header `X-Client-Id:`; cần phần còn lại để khóa các trường/tiêu chí chưa có.

## Kiểm thử

Module 2: `python -m pytest -q` kiểm parser, output guard, ownership, memory và POC API. Module 3: `python -m unittest discover -s tests -v` kiểm adapter Ollama giả lập, auth, schema, RAG utility và Tree-sitter. Kiểm thử runtime dùng hai API thật, health checks và script lưu response; PostgreSQL và toàn bộ tiêu chí SRS chưa được nghiệm thu.
