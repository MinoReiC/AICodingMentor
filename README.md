# AICodingMentor

Repository hiện chứa **Module 3 — AI Engine**. Module nhận tài liệu và yêu cầu phân tích từ Backend, truy xuất tri thức bằng RAG, đối chiếu mã Python với log, rồi dùng Ollama để sinh phản hồi đã kiểm duyệt.

## Chạy Module 3

Cần **Python 3.12** và **Ollama**. Các lệnh dưới đây dùng PowerShell trên Windows.

**1. Cài thư viện và tạo cấu hình** từ thư mục gốc của repository.

```powershell
cd module-3/RAG
python -m venv .venv
.\.venv\Scripts\activate
pip install -r requirements.txt
if (-not (Test-Path .env)) { Copy-Item .env.example .env }
```

Mở `.env` và đặt `RAG_INTERNAL_TOKEN` cùng giá trị với Backend. Điền `LLM_MODEL` theo bước 2.

**2. Cài Ollama và lấy `LLM_MODEL`.** Cài Ollama cho Windows, rồi mở PowerShell mới và chạy `ollama --version`. Nếu đang dùng terminal tích hợp, mở lại VS Code để nạp `PATH` mới. [Tải Ollama cho Windows](https://ollama.com/download/windows)

Để chạy Ollama ở chế độ local, thoát Ollama từ khay hệ thống nếu ứng dụng đang chạy, rồi chạy hai lệnh này trong một terminal riêng:

```powershell
$env:OLLAMA_NO_CLOUD = '1'
ollama serve
```

Giữ terminal trên mở. Trong terminal khác, dùng `ollama ls` để xem mô hình đã tải. Nếu chưa có mô hình, có thể tải bản mẫu sau. [Qwen2.5 Coder 3B](https://ollama.com/library/qwen2.5-coder:3b)

```powershell
ollama pull qwen2.5-coder:3b
ollama ls
```

Chép nguyên tên trong cột `NAME`, gồm cả tag, vào `module-3/RAG/.env`. Nếu dùng mô hình ở ví dụ trên thì cấu hình là:

```dotenv
LLM_MODEL=qwen2.5-coder:3b
```

Nếu PowerShell vẫn báo `ollama is not recognized` sau khi cài, kiểm tra thư mục mặc định và thêm nó vào `PATH` của terminal đang mở. [Vị trí cài đặt Ollama](https://docs.ollama.com/windows#troubleshooting)

```powershell
$ollamaDir = Join-Path $env:LOCALAPPDATA 'Programs\Ollama'
if (Test-Path (Join-Path $ollamaDir 'ollama.exe')) {
    $env:Path = "$ollamaDir;$env:Path"
    ollama --version
}
```

**3. Nạp kho mẫu và mở API** từ `module-3/RAG`. Lần seed đầu có thể tải mô hình embedding từ Hugging Face.

```powershell
.\.venv\Scripts\python.exe -m knowledge_rag seed --device cpu
.\.venv\Scripts\python.exe -m uvicorn knowledge_rag.api:create_app --factory --host 127.0.0.1 --port 8001
```

Mở [Swagger UI](http://127.0.0.1:8001/docs), chọn **Authorize** và nhập token nội bộ từ `.env`. Backend dùng cùng token trong header Bearer.

| API | Dùng để |
| --- | --- |
| `POST /internal/v1/documents` | Upload một tài liệu, lưu file gốc và lập chỉ mục theo người dùng và dự án. |
| `POST /internal/v1/analyze-code` | Phân tích AST, Data Flow và đối chiếu log. |
| `POST /internal/v1/diagnose` | Chẩn đoán bằng Ollama và trả `findings[]` có bằng chứng. |
| `POST /internal/v1/ai/diagnose` | Trả phản hồi theo cấp độ đã qua Guardrail. Đây là API chính để Backend gọi khi người dùng yêu cầu gợi ý hoặc xem lời giải. |

Xem [payload JSON mẫu và lệnh gọi API](module-3/RAG/README.md#phân-tích-mã-nguồn-python-và-log) và [schema phản hồi cho Backend](module-3/specs/001-ai-output-guardrails/contracts/ai-success-response.schema.json).

## Cấu trúc dự án

```text
AICodingMentor/
├── README.md                        Hướng dẫn chạy và kiểm thử
├── AGENTS.md                        Nơi ghi hướng dẫn cho coding agent
├── doc/                             SRS tích hợp của Extension, Backend và AI Engine
└── module-3/
    ├── README.md                    Hướng dẫn GitHub Spec Kit
    ├── .specify/                    Constitution, template, script và workflow Spec Kit
    ├── specs/
    │   └── 001-ai-output-guardrails/
    │       ├── spec.md              Yêu cầu và tiêu chí nghiệm thu
    │       ├── plan.md              Kế hoạch tích hợp kiểm duyệt đầu ra
    │       └── contracts/           JSON Schema cho Backend
    └── RAG/
        ├── README.md                Tài liệu API và ví dụ chi tiết
        ├── .env.example             Mẫu cấu hình token, Ollama và RAG
        ├── requirements.txt         Thư viện Python
        ├── .gitignore               Bỏ qua môi trường local, secret và dữ liệu ChromaDB
        ├── corpus/                  Tài liệu mẫu dùng chung, chia theo chủ đề
        ├── data/uploads/            File gốc do API lưu theo phạm vi dự án
        ├── .chroma/                 Chunk và embedding, được tạo khi lập chỉ mục
        ├── knowledge_rag/
        │   ├── __main__.py          Điểm chạy python -m knowledge_rag
        │   ├── cli.py               Lệnh seed và query
        │   ├── api.py               FastAPI và các endpoint nội bộ
        │   ├── extract.py           Đọc PDF, DOCX, Markdown và TXT
        │   ├── chunk.py             Chia văn bản thành chunk theo token
        │   ├── embedding.py         Tạo vector bằng Sentence Transformers
        │   ├── seed.py              Lập chỉ mục và cập nhật tài liệu
        │   ├── store.py             Kết nối ChromaDB và định nghĩa phạm vi dự án
        │   ├── retrieval.py         Tìm, xếp hạng và loại trùng chunk
        │   └── prompt_context.py    Đóng gói tài liệu tham khảo cho prompt
        ├── code_analysis/
        │   ├── analyzer.py          AST, Data Flow và dấu hiệu lỗi
        │   ├── evidence.py          Đối chiếu traceback, diagnostics và vị trí
        │   ├── models.py            Kiểu dữ liệu đầu vào và kết quả AST–Log
        │   ├── diagnosis.py         Kết hợp AST–Log, RAG và chẩn đoán có bằng chứng
        │   ├── diagnosis_models.py  Schema chẩn đoán của LLM
        │   ├── ollama_runtime.py    Gọi Ollama cục bộ với JSON Schema
        │   ├── ai_diagnosis.py      Phản hồi theo cấp độ, retry và deadline
        │   ├── ai_response.py       Kiểu dữ liệu trả về cho Backend
        │   └── guardrail.py         Phát hiện lộ mã ở Level 1–2
        └── tests/                   Kiểm thử pipeline và API bằng pytest
```

`__init__.py` đánh dấu các package Python. File `.env`, cơ sở dữ liệu `.chroma/` và nội dung upload được lưu local và bỏ qua trong Git.

## Chạy test

Từ `module-3/RAG`, sau khi đã cài `requirements.txt`:

```powershell
.\.venv\Scripts\python.exe -m pip install pytest
.\.venv\Scripts\python.exe -m pytest -q
```

Test dùng ChromaDB tạm, embedding giả lập và Ollama mô phỏng. Có thể chạy offline sau khi đã cài thư viện.

| File test | Nội dung |
| --- | --- |
| `test_pipeline.py` | Trích xuất tài liệu, giữ metadata, chia chunk và khôi phục seed khi ghi gián đoạn. |
| `test_retrieval.py` | Cách ly theo user/project, xếp hạng, loại trùng và giữ ranh giới prompt. |
| `test_upload_api.py` | Xác thực, giới hạn upload, lưu file gốc, lập chỉ mục và retry cùng UUID. |
| `test_analyze_code.py` | AST, Data Flow, quy đổi dòng và đối chiếu traceback. |
| `test_diagnosis_api.py` | Schema Ollama, kiểm tra bằng chứng, xử lý thiếu ngữ cảnh, timeout và lỗi runtime. |
| `test_ai_guardrail.py` | Contract Backend, chặn lộ mã ở Level 1–2 và giới hạn hai retry trong deadline 22 giây. |

Để chạy riêng Guardrail, dùng `.\.venv\Scripts\python.exe -m pytest -q tests/test_ai_guardrail.py`.

### Test toàn luồng trên trình duyệt

Chạy Ollama và seed kho mẫu như phần trên, rồi mở API từ `module-3/RAG` với chế độ test:

```powershell
$env:RAG_TEST_UI = '1'
.\.venv\Scripts\python.exe -m uvicorn knowledge_rag.api:create_app --factory --host 127.0.0.1 --port 8001
```

Đợi Uvicorn khởi động. Chế độ test nạp trước mô hình embedding nếu có kho ChromaDB, nên lần khởi động đầu có thể lâu hơn. Mở [trang test Module 3](http://127.0.0.1:8001/test-ui/), nhập `RAG_INTERNAL_TOKEN` từ `.env` và bấm **Gửi request**. Form có sẵn JSON mô phỏng lỗi `IndexError`. Em có thể sửa câu hỏi, đoạn code, dự án hoặc `hint_level` ngay trong ô JSON.

- **HTTP / Ollama** hiển thị mã HTTP và thời gian của request thật vào `POST /internal/v1/ai/diagnose`.
- **RAG** hiển thị trạng thái truy xuất, số chunk thực sự đưa vào prompt và số nguồn được viện dẫn trong response.
- **Schema Spec Kit** kiểm tra response thành công theo JSON Schema Contract 2. Đây là cách kiểm tra contract của đặc tả trong luồng chạy.
- **Guardrail** hiển thị kết quả kiểm duyệt và số lần retry. Khung **Response** giữ cấu trúc JSON mà Backend nhận được.

## Luồng xử lý request từ Backend

Luồng dưới đây áp dụng cho **`POST /internal/v1/ai/diagnose`**, API chính để Backend lấy phản hồi theo cấp độ.

```mermaid
sequenceDiagram
    participant BE as Backend
    participant M3 as Module 3
    participant DB as ChromaDB
    participant LLM as Ollama
    BE->>M3: POST /internal/v1/ai/diagnose + Bearer token
    M3->>M3: Kiểm tra request, phân tích AST–Log
    M3->>DB: Tìm chunk theo câu hỏi, code, user và project
    DB-->>M3: Chunk kho chung và đúng dự án
    loop Lần sinh đầu và tối đa hai lần retry nếu đầu ra không hợp lệ
        M3->>LLM: Chính sách cấp độ, bằng chứng, RAG và JSON Schema
        LLM-->>M3: JSON ứng viên
        M3->>M3: Kiểm tra schema, bằng chứng, vị trí và Guardrail
    end
    M3-->>BE: JSON Contract 2 hoặc phản hồi lỗi
```

### 1. Backend gửi request

Backend xác thực người dùng, kiểm tra quyền truy cập dự án, rồi gửi Bearer token nội bộ và JSON. Request gồm `request_id`, `user_id`, `project_id`, `language`, `hint_level`, câu hỏi `user_message` và `code_context` chứa đoạn mã, đường dẫn tương đối và khoảng dòng. Gửi thêm `parsed_error`, `raw_diagnostics`, `terminal_log` và `execution_trace` khi có dữ liệu. [Xem payload mẫu](module-3/RAG/README.md#phân-tích-mã-nguồn-python-và-log)

### 2. Module 3 xử lý nội bộ

1. **Xác thực và kiểm tra đầu vào.** `knowledge_rag/api.py` kiểm tra token, kiểu dữ liệu JSON và cặp ID người dùng/dự án. Điểm vào dùng cùng mô hình request với API AST–Log.
2. **Phân tích mã và đối chiếu log.** `code_analysis/analyzer.py` dựng AST, theo dõi dữ kiện đơn giản qua các phép gán và nhánh `if/else`, rồi liên kết với dấu hiệu từ diagnostics và traceback. Ví dụ đoạn trích bắt đầu ở dòng 21 thì dòng 3 của AST là dòng 23 trong file gốc. Nếu traceback trỏ sang file khác hoặc chưa đủ mã nguồn, kết quả ghi giới hạn phân tích.
3. **Truy xuất tri thức.** `knowledge_rag/retrieval.py` dùng câu hỏi và code để tạo embedding. ChromaDB tìm tối đa hai chunk cho mỗi kho trong lượt gọi API này, gồm kho chung và kho dự án khớp cả `user_id` lẫn `project_id`. Kết quả được lọc và loại trùng. Kho gặp lỗi hoặc quá 4 giây thì pipeline tiếp tục với AST–Log và ghi `RAG_UNAVAILABLE`.
4. **Chuẩn bị prompt và gọi Ollama.** `diagnosis.py` đóng gói đoạn code, bằng chứng có ID và chunk tham khảo vào các khối dữ liệu. `ai_diagnosis.py` chọn hướng dẫn system theo `hint_level`. `ollama_runtime.py` gửi prompt và JSON Schema cho Ollama local, nhận bản dự thảo gồm câu trả lời, mã đề xuất và các finding.
5. **Kiểm duyệt trước khi trả kết quả.** Module 3 kiểm tra cấu trúc JSON, xác nhận ID bằng chứng có trong request và kiểm tra vị trí có nằm trong đoạn code gửi xuống. `guardrail.py` yêu cầu `suggested_code: null` ở Level 1–2 và rà nội dung có thể làm lộ mã sửa trong câu trả lời, nguyên nhân và ngữ cảnh cần bổ sung. Level 3 chỉ có mã thay thế khi có finding đủ căn cứ và vùng thay thế hợp lệ.
6. **Retry khi bản dự thảo vi phạm.** Module 3 loại bản dự thảo đó và chỉ sinh lại nếu còn thời gian. Có tối đa một lần sinh đầu và hai lần retry. AST–Log, truy xuất RAG, gọi Ollama và kiểm duyệt dùng chung deadline nội bộ 22 giây.

### 3. Trả response cho Backend

Ví dụ **HTTP 200** ở Level 2 khi câu lệnh dòng 23 truy cập list bằng chỉ số bằng độ dài list:

```json
{
  "request_id": "request-1",
  "hint_level": "Level 2",
  "status": "success",
  "answer": "Chỉ số truy cập đã vượt phần tử cuối. Hãy so sánh giá trị chỉ số và độ dài list tại dòng 23.",
  "suggested_code": null,
  "findings": [
    {
      "error_type": "RUNTIME_ERROR",
      "error_code": "IndexError",
      "error_location": {"relative_path": "src/main.py", "line": 23},
      "root_cause": "Chỉ số dùng để truy cập bằng độ dài của list.",
      "finding_status": "CORROBORATED",
      "confidence": 0.85,
      "evidence": ["AST [ast-1] (src/main.py:23)", "Runtime log [e1] (src/main.py:23)"]
    }
  ],
  "target_range": {"relative_path": "src/main.py", "start_line": 21, "end_line": 23},
  "required_context": [],
  "analysis_limitations": ["CODE_EXCERPT", "STATIC_ANALYSIS_ONLY"],
  "references": [],
  "validation": {"status": "passed", "retries": 0},
  "error": null
}
```

`error_location` là vị trí lỗi của từng finding. `target_range` là phạm vi đoạn code do Backend gửi và là vùng áp dụng khi có `suggested_code`. `references` chỉ chứa nguồn RAG đã được truy xuất và viện dẫn hợp lệ. Backend dùng `hint_level`, `answer` và `suggested_code` để hiển thị phản hồi phù hợp trong Extension.

| HTTP | Response lỗi |
| --- | --- |
| `401`, `413`, `422` | Lỗi kiểm tra đầu vào như token sai, request quá lớn hoặc JSON không hợp lệ. |
| `502` | `GUARDRAIL_VIOLATION` khi đầu ra vẫn vi phạm sau số lần sinh lại cho phép. |
| `503` | `LLM_UNAVAILABLE` khi cấu hình Ollama sai hoặc dịch vụ không phản hồi. |
| `504` | `LLM_TIMEOUT` khi xử lý vượt ngân sách thời gian. |

Với lỗi `502`, `503` và `504`, JSON có `status: "error"`, `validation.status: "failed"` và `error.code` kèm thông báo. Backend có thể ánh xạ `GUARDRAIL_VIOLATION` sang `AI_INVALID_RESPONSE` trước khi trả lỗi cho Extension.
