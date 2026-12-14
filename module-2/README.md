# Module 2 — Backend Orchestrator & Knowledge Gateway

Module 2 nhận yêu cầu debug từ client, xác thực dữ liệu, chuẩn hóa diagnostics/log, chọn đoạn code quanh vị trí lỗi, nạp lịch sử session và điều phối Contract 2 sang Module 3. Module 2 không chạy code người dùng.

## Luồng chính

1. Client gọi `POST /api/v1/debug/analyze` với `X-Client-Id` là UUID v4.
2. Backend kiểm tra payload tối đa 100 KB, request ID, ngôn ngữ, session ownership và cấp hướng dẫn.
3. Parser chuẩn hóa lỗi từ diagnostics/terminal log; extractor giữ tối đa 20 dòng trước và sau dòng lỗi.
4. Backend gọi `POST /internal/v1/ai/diagnose` tại Module 3 bằng `Authorization: Bearer <MODULE3_INTERNAL_TOKEN>`.
5. Module 3 gọi Ollama cục bộ, lấy tài liệu liên quan từ ChromaDB, rồi trả lời kèm references, confidence và validation.
6. Backend kiểm tra response/guardrails, lưu session nếu cấu hình bật history, rồi trả Contract 1 cho client.

Các API session dùng cùng `X-Client-Id`; client khác không thể đọc hoặc xóa session. Khi `ENABLE_HISTORY_STORAGE=false`, lịch sử chỉ nằm trong memory tối đa 30 phút và tối đa 5 lượt trao đổi. Tài liệu người dùng được phân vùng theo `X-Client-Id`.

## Chạy trực tiếp trên Windows

Từ thư mục `module-2`:

```powershell
if (!(Test-Path .\.env)) { Copy-Item .\.env.example .\.env }
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
.\.venv\Scripts\python.exe -m uvicorn app.main:app --host 127.0.0.1 --port 8000
```

Module 2 dùng PostgreSQL nếu kết nối được; nếu không, sẽ ghi log cảnh báo và dùng SQLite fallback. Xem [`INTEGRATION.md`](INTEGRATION.md) để cấu hình token dùng chung, Ollama/RAG và chạy luồng thật với Module 3.

## Mock và kiểm thử

`MOCK_AI_MODE=true` giúp kiểm thử nhanh Backend nhưng **không** gọi Ollama/ChromaDB và không chứng minh chất lượng AI. Chạy từ thư mục này:

```powershell
.\.venv\Scripts\python.exe -m pytest -q
.\.venv\Scripts\python.exe tests\run_integration.py
```

Kịch bản mock lưu JSON tại `output\module-2-responses.json`. Kịch bản HTTP thật sau khi cả hai server đã chạy là `tests\run_real_integration.py`; kết quả được lưu tại `output\real-integration-response.json`.

## API vận hành

- `GET /api/v1/health` — trạng thái Backend, PostgreSQL/fallback và AI Engine (`healthy` hoặc `degraded`).
- `POST /api/v1/debug/analyze` — luồng chẩn đoán chính.
- `GET/DELETE /api/v1/sessions/{session_id}` và `GET /api/v1/sessions` — lịch sử có kiểm tra ownership.
- `/api/v1/documents` — nạp, liệt kê và xóa tài liệu USER.
- `/api/v1/admin/knowledge` — CRUD và đồng bộ tài liệu GLOBAL; yêu cầu `X-Admin-Key` khớp `ADMIN_API_KEY`.

Mã nguồn và log gửi lên AI không được thực thi. `confidence`/`validation` là metadata đánh giá bằng chứng và kiểm tra tĩnh, không phải cam kết rằng bản sửa đã chạy thành công.
