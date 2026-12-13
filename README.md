# AICodingMentor

Repository hiện chứa **Module 3 — AI Engine**. Module nhận tài liệu và yêu cầu phân tích từ Backend, truy xuất tri thức bằng RAG, đối chiếu mã Python với log, rồi dùng Ollama để sinh phản hồi đã kiểm duyệt.

## Chạy Module 3

Cần **Python 3.12** và **Ollama**. Các lệnh dưới đây dùng PowerShell trên Windows.

**1. Cài thư viện và tạo cấu hình** từ thư mục gốc của repository.

```powershell
cd module-3/RAG
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
if (-not (Test-Path .env)) { Copy-Item .env.example .env }
```

Mở `.env`, đặt `RAG_INTERNAL_TOKEN` cùng giá trị với Backend và đặt `LLM_MODEL` bằng tên mô hình local trong `ollama list`. Chạy lệnh sao chép khi thiết lập lần đầu.

**2. Chạy Ollama cục bộ** trong terminal riêng. Nếu Ollama đang chạy, khởi động lại dịch vụ với cấu hình này. Dùng `ollama pull TÊN_MODEL` nếu cần tải mô hình vào máy.

```powershell
$env:OLLAMA_NO_CLOUD = '1'
ollama serve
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
