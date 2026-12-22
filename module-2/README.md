# Module 2 — Backend Orchestrator & Knowledge Gateway (POC)

Phân hệ trung gian điều phối của hệ thống **AI Coding Mentor for Guided Debugging and Error Explanation** (Nhóm 3.3), đồng bộ theo tài liệu **SRS v4.0** (`SRS-N3.3-BACKEND-01`).

## 1. Tính năng đã triển khai trong bản POC
- **Health Check (`GET /api/v1/health`)**: Nhận diện trạng thái Backend, Database (`postgresql` hoặc `sqlite-fallback`) và AI Engine.
- **Debug Orchestration (`POST /api/v1/debug/analyze`)**:
  - Chặn payload > 100 KB (`413 PAYLOAD_TOO_LARGE`), kiểm tra `Authorization: Bearer` tùy chọn.
  - **Error Parser (Regex)** tách lỗi từ `diagnostics[]` và `terminal_log` (Python, JS/TS, Java, C/C++).
  - **Code Window Extractor** trích xuất đoạn mã trọng tâm kèm `line_offset`.
  - Chuyển tiếp tối đa 6 `project_files` (mỗi file tối đa 8 KB; tổng code chính + file bổ sung tối đa 12 KB) và tối đa 80 đường dẫn `workspace_files` (4 KB) tới Module 3; không lưu nội dung file bổ sung hoặc sơ đồ vào lịch sử DB.
  - Chuyển tiếp trạng thái `need_more_context` cùng tối đa 3 `required_context` đường dẫn; Backend chỉ chấp nhận đường dẫn nằm chính xác trong `workspace_files` và không lưu lượt yêu cầu ngữ cảnh này vào lịch sử.
  - Chuyển tiếp tối đa 2 lượt `need_terminal` cùng lệnh chẩn đoán allowlist; Backend xác thực lệnh và không lưu yêu cầu terminal tạm vào lịch sử.
  - Kiểm tra và chuyển tiếp danh sách `findings` có cấu trúc từ Module 3 (category, vị trí, trạng thái, confidence, evidence và sources) tới Extension; findings không hợp lệ làm request thất bại với `AI_INVALID_RESPONSE`.
  - Ánh xạ `selected_level` (`BASIC_HINT` / `DETAILED_EXPLANATION` / `SOLUTION`) ↔ `hint_level` (`Level 1` / `Level 2` / `Level 3`), gắn `execution_trace: null`, nạp 5 lượt lịch sử gần nhất.
  - Chế độ `MOCK_AI_MODE=true` chạy độc lập hoặc gọi thật sang Module 3 (`http://localhost:8001/internal/v1/ai/diagnose`) không có timeout cứng; `AI_TIMEOUT_SECONDS` chỉ áp dụng cho RAG Gateway. `POST /api/v1/debug/cancel/{request_id}` truyền yêu cầu dừng tới AI Engine.
- **Session & History (`GET /api/v1/sessions`, `GET/DELETE /api/v1/sessions/{session_id}`)**: Lưu trữ đầy đủ trên PostgreSQL (tự động fallback SQLite khi chạy local chưa bật Postgres).
- **Quản lý tài liệu cá nhân — FR-04 (`/api/v1/documents`)**: Upload PDF/DOCX (<= 10 MB) gắn `X-User-Id`, kiểm tra quyền sở hữu (`403 FORBIDDEN` nếu xóa chéo user) và điều phối ingest/xóa vector sang Module 3.
- **Quản lý cơ sở tri thức Admin — FR-11 (`/api/v1/admin/knowledge`)**: Thêm, cập nhật, xóa và đồng bộ lại (`POST /sync`) tài liệu `scope=GLOBAL` bảo vệ bởi `X-Admin-Key`.

## 2. Cách chạy bằng Docker (Khuyên dùng)
1. Mở Terminal tại thư mục `module-2-backend-orchestrator`.
2. Chạy lệnh:
   ```bash
   docker compose up -d --build
   ```
3. Truy cập Swagger UI để test trực tiếp: `http://localhost:8000/docs`

## 3. Cách chạy trực tiếp bằng Python trên Windows (Không cần Docker)
```powershell
python -m venv .venv
.\.venv\Scripts\Activate.ps1
pip install -r requirements.txt
copy .env.example .env
uvicorn app.main:app --host 0.0.0.0 --port 8000 --reload
```
*(Khi chưa chạy PostgreSQL, Backend tự động dùng `mentor_local.db` SQLite để demo mượt mà).*

## 4. Kết nối thật với Module 3 (Nhóm 3.1)
1. Chạy server `moudle-3` của Nhóm 3.1 ở cổng `8001`.
2. Đổi `MOCK_AI_MODE=false` trong `.env` (hoặc `docker-compose.yml`) và khởi động lại Backend.
