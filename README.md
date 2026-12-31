# AI Coding Mentor for Guided Debugging and Error Explanation

Hệ thống hoàn chỉnh gồm 3 module kết nối end-to-end:
- **Module 1 ([`module-1/`](module-1/README.md))**: VS Code Extension Client (Sidebar chat 3 cấp độ nối tiếp, Shell Integration tự bắt lỗi Terminal, Upload tài liệu cá nhân RAG, Context Bar/diagnostics, sanitize terminal log, Diff/Apply an toàn theo `document_version`, quản lý lịch sử session).
- **Module 2 ([`module-2/`](module-2/INTEGRATION.md))**: Backend Orchestrator & Knowledge Gateway (FastAPI, PostgreSQL + SQLite fallback, phân quyền theo `X-Client-Id`, Precheck chế độ Tài liệu cá nhân, ingest `.md/.txt/.pdf/.docx`, guardrails & ánh xạ lỗi SRS).
- **Module 3 ([`moudle-3/`](moudle-3/README.md))**: AI & RAG Engine (FastAPI nội bộ, AST Tree-sitter cho Python/Java/C++/JavaScript, ChromaDB + `all-MiniLM-L6-v2` + hybrid rerank, hỗ trợ Ollama local & Cloud/OpenAI-compatible LLM).
- **Bộ file test tổng hợp ([`extension-test-samples/`](extension-test-samples/README.md))**: Mẫu code lỗi, Business Docs (`.md`, `.txt`, `.pdf`, `.docx`), Terminal logs, Prompt Injection, kiểm thử giới hạn dòng theo vùng chọn (`SELECTION` <= 300 dòng, `ACTIVE_FILE` <= 2000 dòng) / payload (`> 512 KB`) và kịch bản kiểm thử toàn bộ tính năng.

## Tài liệu hướng dẫn

- **Hướng dẫn cài đặt, `.env`, cấu hình ổ `D:` và chạy/test từ đầu cho máy clone mới**: [SETUP_AND_RUN_GUIDE.md](SETUP_AND_RUN_GUIDE.md)
- **Hướng dẫn sử dụng chi tiết từng tính năng Extension**: [USER_GUIDE.md](USER_GUIDE.md)
- **Kịch bản kiểm thử đầy đủ 18 nhóm tính năng**: [extension-test-samples/TEST_CHECKLIST_ALL_FEATURES.md](extension-test-samples/TEST_CHECKLIST_ALL_FEATURES.md)

## 1. Khởi chạy toàn bộ hệ thống với Docker Compose

Đảm bảo Docker Desktop và Ollama local (cổng `11435` hoặc `11434`, có model `qwen2.5-coder:3b`) đang chạy, sau đó tại thư mục gốc:

```powershell
docker compose up -d --build --wait
Invoke-RestMethod http://127.0.0.1:8000/api/v1/health | ConvertTo-Json -Depth 5
```

- Backend API (Module 2): `http://127.0.0.1:8000`
- AI & RAG Engine (Module 3): `http://127.0.0.1:8001`
- PostgreSQL 16 (host port): `127.0.0.1:5434`

## 2. Chạy VS Code Extension (Module 1)

```powershell
cd module-1
npm ci
npm run compile
```

Mở thư mục `d:\HKDN_MAIN` (hoặc `d:\HKDN_MAIN\module-1`) trong VS Code và nhấn **`F5`** để mở **Extension Development Host**.
Mặc định `aiCodingMentor.useMockMode` là `false` và `aiCodingMentor.backendBaseUrl` là `http://localhost:8000` để kết nối thẳng vào Backend Docker stack.

## 3. Kiểm thử toàn bộ dự án

```powershell
# Module 1 (Extension unit tests + Live E2E với Docker stack)
cd D:\HKDN_MAIN\module-1
npm run typecheck
npm test
npm run test:live

# Module 2 (Backend unit/E2E tests + Real integration + SRS acceptance)
cd D:\HKDN_MAIN\module-2
.\.venv\Scripts\python.exe -m pytest -q
.\.venv\Scripts\python.exe tests\run_real_integration.py
.\.venv\Scripts\python.exe tests\run_srs_acceptance.py

# Module 3 (AI/RAG unit tests + RAG precision@5 evaluation)
cd D:\HKDN_MAIN\moudle-3
.\.venv\Scripts\python.exe -m unittest discover -s tests -v
.\.venv\Scripts\python.exe tests\eval_rag_quality.py

# Bộ kiểm thử tổng hợp Extension Test Samples (12 mẫu offline + 8 luồng live)
cd D:\HKDN_MAIN\extension-test-samples
python verify_samples.py
node run_all_features_smoke.mjs
```
