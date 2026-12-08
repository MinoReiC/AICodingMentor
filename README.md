# AI Coding Mentor for Guided Debugging and Error Explanation

Hệ thống trợ lý AI hỗ trợ sinh viên/lập trình viên gỡ lỗi theo phương pháp sư phạm **Guided Debugging 3 cấp độ** (`Level 1: Basic Hint` → `Level 2: Detailed Explanation` → `Level 3: Solution + Diff`), phát triển theo kiến trúc **3 phân hệ độc lập** (Trường ĐH Giao thông Vận tải TP.HCM — Nhóm 3).

---

## 1. Cấu trúc Monorepo & Phân công 3 Nhóm

| Nhóm | Phân hệ (Module) | Nhánh Git | Thư mục làm việc | Công nghệ chính |
| :--- | :--- | :--- | :--- | :--- |
| **Nhóm 3.2** | **Module 1 — Client** (VS Code Extension `.vsix`) | `module-1` | `module-1/` | TypeScript, ReactJS Webview, VS Code API |
| **Nhóm 3.3** | **Module 2 — Backend Orchestrator** | `module-2` | `module-2/` | Python, FastAPI, PostgreSQL (SQLite fallback) |
| **Nhóm 3.1** | **Module 3 — AI & RAG Engine** | `module-3` | `module-3/` | Python, FastAPI, Gemini/Ollama, ChromaDB, Spec-Kit |
| **Chung** | Tài liệu SRS & API Contract | `main` | `docs/` | Markdown / DOCX / OpenAPI |

---

## 2. Quy ước làm việc Git (Tránh xung đột 3 nhóm)

1. **Đồng bộ từ `main` trước khi bắt đầu:**
   ```bash
   git checkout module-X
   git merge main
   ```
2. **Mỗi nhóm chỉ tạo/sửa file trong đúng thư mục của mình** (`module-1/`, `module-2/`, hoặc `module-3/`). Không push thẳng vào `main` và không sửa chéo thư mục của nhóm khác.
3. **Tuyệt đối không đẩy file rác & bí mật lên GitHub:** File `.gitignore` tổng đã chặn sẵn `.env`, `.venv/`, `node_modules/`, `__pycache__/`, `*.db`, `uploads/*`, `chroma_db/`. Chỉ push file mẫu `.env.example` (không ghi API Key thật).
4. **Gộp code:** Sau khi kiểm thử ổn định trên nhánh riêng, mở **Pull Request (PR)** từ `module-X` vào `main`.

---

## 3. Chạy thử nhanh Module 2 (`module-2/`)

```bash
cd module-2
docker compose up -d --build
# Hoặc chạy trực tiếp bằng Python (tự fallback SQLite):
# pip install -r requirements.txt
# uvicorn app.main:app --host 0.0.0.0 --port 8000 --reload
```

Truy cập Swagger UI tại: `http://localhost:8000/docs`
