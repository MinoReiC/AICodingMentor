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
- Nhận tối đa 6 file project được extension tự tìm, người dùng chọn hoặc cho
  phép đọc để bổ sung ngữ cảnh cho LLM;
  mỗi file tối đa 8 KB; tổng code chính và file bổ sung bị giới hạn 12 KB.
- Nhận sơ đồ project gồm tối đa 80 đường dẫn (4 KB), không tự đọc nội dung
  những file đó. Nếu cần thêm nội dung, LLM chỉ có thể yêu cầu tối đa 3 đường
  dẫn chính xác từ sơ đồ qua `status=need_more_context`; extension sẽ xin phép
  người dùng trước khi đọc file. Backend kiểm tra lại đường dẫn và lượt yêu cầu
  ngữ cảnh chưa được lưu vào lịch sử hội thoại.
- Trong luồng debug, Module 3 không yêu cầu chạy terminal và không đề xuất
  lệnh. Người dùng có thể tự chạy chương trình rồi gửi traceback/output để
  AI phân tích.
- Nạp TXT/MD/PDF/DOCX (tối đa 10 MB), chia tài liệu thành chunks, tạo
  embedding và lưu vector cục bộ.
- Truy xuất đoạn tài liệu liên quan rồi gửi cùng bằng chứng cho LLM.
- Trả lời theo ba mức: gợi ý, giải thích và giải pháp.
- Trả lời câu hỏi ngày/thứ bằng ngày hệ thống; tra cứu thời tiết hiện tại
  theo thành phố người dùng nêu qua Open-Meteo. Nếu chưa có vị trí, hỏi lại
  thành phố/khu vực; không suy đoán vị trí của người dùng.
- Tra cứu thời tiết cần kết nối Internet. Chỉ tên thành phố được gửi tới
  Open-Meteo để tìm tọa độ và dữ liệu dự báo; không cần API key.
- Nhận diện một số câu xã giao ngắn (như lời chào, cảm ơn, hỏi thăm) để phản
  hồi trực tiếp thay vì phân tích code đang mở; với các yêu cầu khác, ưu tiên
  ý định trong câu nhắn và chỉ dùng findings liên quan.
- Định tuyến tin nhắn thành debug, hỏi về code, yêu cầu tính năng, hỏi về
  project, thời tiết, ngày/giờ, xã giao hoặc chung chung. Chỉ luồng debug chạy
  analyzer tĩnh; câu hỏi không liên quan code không nhận code đang mở làm ngữ
  cảnh và không trình bày findings tĩnh như nguyên nhân lỗi. Định tuyến dựa
  trên nội dung tin nhắn và bằng chứng lỗi được gửi; trường hợp chưa rõ sẽ để
  model trả lời theo câu hỏi thay vì tự kết luận là lỗi.
- Trước khi gọi LLM, tổng hợp diagnostics, traceback và evidence từ các analyzer
  thành findings có category, vị trí, confidence, trạng thái và nguồn bằng chứng.
  Taxonomy gồm cú pháp, kiểu, tên chưa định nghĩa, runtime, logic, nghiệp vụ và
  môi trường/phụ thuộc. LLM chỉ dùng findings này để giải thích; không tự tạo
  hoặc nâng mức xác nhận. Phân tích heuristic là nghi vấn; trạng thái xác nhận
  cần có lỗi IDE hoặc bằng chứng runtime phù hợp. Confidence là điểm heuristic,
  chưa được hiệu chuẩn như xác suất thống kê.

Analyzer phân tích file code chính và các file project có nội dung được gửi
trong request nếu phần mở rộng được hỗ trợ (`.py/.pyi`, `.java`,
`.c/.cc/.cpp/.cxx/.h/.hh/.hpp/.hxx`, `.js/.jsx/.mjs/.cjs`). Các import trỏ tới file đã phân tích được nối thành dependency
evidence; với Python, analyzer kiểm tra thêm tên được import có khai báo ở
top-level file đích hay không. Chỉ kết luận nghi vấn nếu thiếu symbol; không
báo thiếu module chỉ vì nội dung module chưa được cung cấp. Các trường hợp
dynamic import, re-export hoặc cấu trúc package phức tạp vẫn cần review thủ
công; TypeScript chưa có analyzer tĩnh; sơ đồ đường dẫn đơn thuần không được
coi là bằng chứng nội dung.
Request API có giới hạn tổng payload 100 KB; giới hạn này là giới
hạn truyền tải, không phải số token model chắc chắn có thể xử lý. Analyzer là
các bộ kiểm tra tĩnh/heuristic, không thực thi mọi chương trình và không đảm bảo
phát hiện tất cả lỗi. Để xác định lỗi runtime cần diagnostics hoặc traceback;
để đánh giá đúng sai theo business cần có SRS liên quan.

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
| `OLLAMA_TEMPERATURE` | `0.2` | Temperature khi sinh câu trả lời |
| `OLLAMA_NUM_PREDICT` | `192` (`512` trong `.env.example`) | Giới hạn token mặc định |
| `OLLAMA_NUM_CTX` | `12288` | Cửa sổ ngữ cảnh Ollama; giá trị lớn hơn dùng thêm RAM/VRAM |

Phân tích dùng giới hạn đầu ra riêng theo cấp độ: 256 token cho Level 1, 512
cho Level 2 và 768 cho Level 3. Khi Ollama trả JSON không hợp lệ, tối đa hai
lần thử lại sẽ tăng giới hạn đầu ra theo bội số và nhắc model hoàn tất JSON.

Luồng phân tích không áp dụng timeout cứng; người dùng có thể dừng phân tích từ
Extension. Kết nối health check vẫn có timeout riêng.

Ollama nhận cấu hình cửa sổ ngữ cảnh `num_ctx` mặc định 12.288 token. Ngữ cảnh
lớn hơn có thể tăng bộ nhớ và độ trễ; giảm `OLLAMA_NUM_CTX` nếu máy thiếu RAM.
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
