# Module 3 — AI & RAG Engine

Module 3 là dịch vụ FastAPI nội bộ của AI Coding Mentor. Dịch vụ phân tích
code, truy xuất tài liệu RAG theo phiên và gọi model để tạo hướng dẫn debug.
Module này không cung cấp giao diện VS Code riêng.

> **Tình trạng model:** Hiện Module 3 gọi Ollama chạy local. Gemini chưa được
> tích hợp. Cả model sinh câu trả lời và model embedding đều dùng Ollama, nên
> suy luận có thể sử dụng CPU/RAM trên máy chạy dịch vụ.

## Chức năng chính

- Phân tích cú pháp và một số vấn đề semantic, logic, business, môi trường.
- Nhận diagnostics, traceback và ngữ cảnh code từ Backend.
- Nạp TXT/MD/PDF/DOCX (tối đa 10 MB), chia tài liệu thành chunks, tạo
  embedding và lưu vector cục bộ.
- Truy xuất đoạn tài liệu liên quan rồi gửi cùng bằng chứng cho LLM.
- Trả lời theo ba mức: gợi ý, giải thích và giải pháp.

Analyzer là các bộ kiểm tra tĩnh/heuristic, không thực thi mọi chương trình và
không đảm bảo phát hiện tất cả lỗi. Để xác định lỗi runtime cần diagnostics
hoặc traceback; để đánh giá đúng sai theo business cần có SRS liên quan.

## Yêu cầu

- Python **3.13** (phiên bản được ghim trong `.python-version`).
- [uv](https://docs.astral.sh/uv/) để tạo môi trường và cài dependencies.
- [Ollama](https://ollama.com/) nếu cần chạy phân tích có gọi LLM hoặc RAG.

## Cài đặt và chạy trên Windows

Mở PowerShell tại thư mục repository:

```powershell
Set-Location module-3
uv sync --locked --group dev
```

Tạo cấu hình local từ file mẫu **nếu chưa có**:

```powershell
if (-not (Test-Path .env)) { Copy-Item .env.example .env }
```

Khởi động Ollama và tải các model được cấu hình/đang dùng:

```powershell
ollama pull qwen2.5-coder:1.5b
ollama pull qwen2.5-coder:3b
ollama pull nomic-embed-text
ollama list
```

Chạy AI Engine:

```powershell
uv run python run.py
```

Mặc định dịch vụ lắng nghe ở `http://localhost:8001`. Mở
[`http://localhost:8001/docs`](http://localhost:8001/docs) để xem OpenAPI.
Health endpoint là `GET /internal/v1/health`.

Không cần Ollama để chỉ chạy bộ test tự động; test dùng mock/fake cho các
thành phần gọi model. Nếu chỉ thử static analysis, xem các test liên quan
trong `tests/`.

## Kết nối với Module 2

Module 2 gọi các API nội bộ của Module 3:

- `POST /internal/v1/ai/diagnose` — phân tích một request debug.
- `POST /internal/v1/rag/documents/ingest` — nạp TXT/MD/PDF/DOCX; request multipart
  cần `session_id`, `document_id` và `file`.
- `DELETE /internal/v1/rag/documents/{document_id}` — xóa vector của tài liệu.
- `DELETE /internal/v1/rag/sessions/{session_id}` — xóa dữ liệu RAG của phiên.

Nếu Backend chạy trong Docker còn Module 3 chạy trên máy host, địa chỉ AI Engine
trong container cần trỏ tới host, ví dụ `http://host.docker.internal:8001`.
Hãy khởi động Ollama và Module 3 trước khi gửi request từ Backend.

> **Lưu ý tích hợp hiện tại:** Module 2 đang gửi `scope`/`user_id` khi ingest,
> nhưng endpoint Module 3 yêu cầu `session_id`. Cần đồng bộ hợp đồng giữa hai
> module trước khi dựa vào upload tài liệu RAG từ giao diện Module 2.

## Cấu hình

Sao chép `.env.example` thành `.env` và chỉnh khi cần:

| Biến | Mặc định | Ý nghĩa |
| --- | --- | --- |
| `HOST` | `0.0.0.0` | Địa chỉ bind của FastAPI |
| `PORT` | `8001` | Cổng AI Engine |
| `OLLAMA_BASE_URL` | `http://localhost:11434` | Ollama API có thể truy cập từ Module 3 |
| `OLLAMA_MODEL` | `qwen2.5-coder:3b` | Model cho Level 2 và Level 3 |
| `OLLAMA_FAST_MODEL` | `qwen2.5-coder:1.5b` | Model cho Level 1 |
| `OLLAMA_TIMEOUT` | `120` | Timeout gọi Ollama, tính bằng giây |
| `OLLAMA_TEMPERATURE` | `0.2` | Temperature khi sinh câu trả lời |
| `OLLAMA_NUM_PREDICT` | `192` (`512` trong `.env.example`) | Giới hạn token mặc định |
| `ANALYSIS_TIMEOUT_SECONDS` | `100` | Deadline phân tích |

Model embedding hiện được đặt là `nomic-embed-text` trong
`src/ai_engine/services/rag/embedding.py`.

## Chạy kiểm thử

```powershell
uv run pytest -q
```

`uv.lock` được đưa vào Git để người khác cài đúng tập phiên bản dependency.
Sau khi cập nhật `pyproject.toml`, chạy `uv lock` rồi commit cả hai file.

## Cấu trúc source

```text
src/ai_engine/
  api/          REST routes và dependency injection
  core/         cấu hình, logging và exceptions
  schemas/      request/response contracts
  services/
    analysis/   static analyzers và pipeline tổng hợp bằng chứng
    guardrails/ kiểm tra đầu ra theo hint level
    llm/        prompt, Ollama client và response validation
    rag/        nạp tài liệu, chunking, embedding và retrieval
tests/          unit và integration tests của Module 3
```

## Git và dữ liệu local

- Commit source, tests, `pyproject.toml`, `uv.lock`, `.python-version` và
  `.env.example`.
- Không commit `.env`, `.venv/`, cache kiểm thử hoặc `data/chroma/`.
- `data/chroma/` chứa vector database sinh ra khi chạy. Nếu xóa dữ liệu này,
  cần nạp lại tài liệu để tạo vector.
- Module 3 hiện chưa có Dockerfile/Compose riêng; hướng dẫn trên chạy trực tiếp
  bằng `uv`.
