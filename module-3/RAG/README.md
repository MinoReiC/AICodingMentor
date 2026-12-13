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
- Kho chung dùng `scope="global"` và `user_id="__global__"`. Sentinel biểu diễn `user_id=null` trong SRS vì Chroma yêu cầu giá trị metadata có kiểu cụ thể khi lọc. Kho dự án dùng `scope="project"` cùng `user_id` và `project_id`. [Tài liệu bộ lọc Chroma](https://cookbook.chromadb.dev/core/filters/)
- Dùng `intfloat/multilingual-e5-small` với revision cố định. Tài liệu đi qua prefix `passage: `, câu hỏi qua `query: `. Kết quả in JSON và trả về khoảng cách cosine, giá trị nhỏ hơn tương ứng kết quả gần hơn. Khi AI Engine tích hợp bước truy xuất, có thể tái sử dụng `Embedder.query()` và truyền vector qua `query_embeddings`. Nếu đổi mô hình, tạo collection bằng cách seed vào thư mục DB mới. [Model card multilingual-e5-small](https://huggingface.co/intfloat/multilingual-e5-small)

## Truy xuất theo dự án và ngữ cảnh mã nguồn

Seed tài liệu dự án bằng cả hai ID và một thư mục nguồn riêng. Cùng đường dẫn tài liệu có ID khác nhau giữa kho chung và từng cặp người dùng/dự án.

```powershell
.\.venv\Scripts\python.exe -m knowledge_rag seed --source-dir ./project-docs --user-id user-1 --project-id project-1
.\.venv\Scripts\python.exe -m knowledge_rag query "Vì sao xảy ra IndexError?" --user-id user-1 --project-id project-1 --code-context 'items[len(items)]' --top-k 3 --prompt-context
```

Dùng `--code-file ./sample.py` để đọc đoạn code UTF-8 từ file. Có thể truy xuất chỉ bằng code nếu bỏ câu hỏi. Nếu cả hai đầu vào dài, bộ tạo embedding dành ngân sách token cho cả câu hỏi và code.

Chroma áp dụng bộ lọc chính xác `scope="project" AND user_id AND project_id` trước khi tìm vector gần nhất. Kho chung được truy vấn độc lập. `--top-k` là số chunk tối đa **mỗi kho**, từ 1 đến 5. Kết quả được bỏ trùng theo nội dung và sắp xếp theo khoảng cách cosine. Ngưỡng cosine mặc định là `0.70` khi truy vấn có dự án hoặc code, có thể chỉnh bằng `--min-similarity`. Truy vấn CLI kho chung chỉ có câu hỏi tiếp tục lấy top-k theo thứ hạng.

Trong AI Engine, lấy hai ID từ ngữ cảnh đã được backend xác thực và kiểm tra quyền truy cập dự án trước khi tạo `ProjectScope`. Client CLI dùng ID do người vận hành nhập để chạy local. Các bản ghi cá nhân thiếu `project_id` cần được lập chỉ mục lại với đúng chủ sở hữu và dự án để xuất hiện trong truy vấn đó.

```python
from knowledge_rag.prompt_context import RAG_SYSTEM_INSTRUCTION, render_context
from knowledge_rag.retrieval import retrieve
from knowledge_rag.store import ProjectScope

# collection và embedder được khởi tạo một lần trong AI Engine.
project = ProjectScope(authenticated_user_id, authorized_project_id)
hits = retrieve(collection, embedder, question, project=project, code_context=code_context)
messages = [
    {"role": "system", "content": system_policy + "\n" + RAG_SYSTEM_INSTRUCTION},
    {"role": "user", "content": question + "\n\n" + render_context(hits)},
]
```

### Dữ liệu tham khảo trong prompt

`render_context()` đặt nội dung và metadata được phép vào khối `<rag_context>`. Hàm escape ký tự có thể đóng/mở thẻ, tạo dấu Markdown hoặc giả lập một số marker vai trò, giới hạn tổng độ dài 12.000 ký tự và giữ thẻ đóng khi cắt nội dung. `--prompt-context` trả phần hướng dẫn đáng tin cậy cho vai trò `system` và phần dữ liệu cho vai trò `user`. Hệ thống gọi LLM giữ nguyên hai vai trò khi truyền dữ liệu.

Delimiters giúp giảm rủi ro prompt injection gián tiếp. Kiểm tra quyền, chính sách công cụ và kiểm duyệt đầu ra vẫn thuộc AI Engine và backend. Bộ truy xuất trả về danh sách rỗng khi không có chunk đạt ngưỡng. Nếu ChromaDB gặp lỗi, tầng điều phối có thể tiếp tục phân tích mà không dùng kết quả RAG. [OWASP LLM Prompt Injection Prevention](https://cheatsheetseries.owasp.org/cheatsheets/LLM_Prompt_Injection_Prevention_Cheat_Sheet.html)

## API nội bộ nhận tài liệu từ Backend

Khởi động API từ `module-3/RAG` sau khi cài `requirements.txt`. Đặt cùng một token nội bộ trong cấu hình của Backend và Module 3.

```powershell
$env:RAG_INTERNAL_TOKEN = "<token-noi-bo-cua-nhom>"
.\.venv\Scripts\python.exe -m uvicorn knowledge_rag.api:create_app --factory --host 127.0.0.1 --port 8001
```

Backend gọi `POST /internal/v1/documents` với `Authorization: Bearer <token>` và gửi một file cùng các trường `user_id`, `project_id`, `document_id` dạng UUID và `language` (tùy chọn, mặc định `python`). Backend xác thực người dùng, kiểm tra quyền vào dự án và cấp UUID cho mỗi tài liệu. Khi cần gửi lại sau timeout, dùng cùng UUID, file, tên file, ngôn ngữ và phạm vi dự án. UI gửi nhiều file bằng cách để Backend gọi một request cho mỗi file. [FastAPI Forms and Files](https://fastapi.tiangolo.com/tutorial/request-forms-and-files/)

```powershell
curl.exe -X POST http://127.0.0.1:8001/internal/v1/documents `
  -H "Authorization: Bearer $env:RAG_INTERNAL_TOKEN" `
  -F "user_id=user-1" `
  -F "project_id=project-1" `
  -F "document_id=66bfdcb8-5af9-4c4f-a558-c4ef233d8a22" `
  -F "file=@./guide.pdf"
```

API nhận PDF, DOCX, Markdown và TXT, mỗi file tối đa 20 MiB. DOCX có giới hạn 100 MiB sau giải nén. Phản hồi chỉ báo `indexed` sau khi ghi xong vào ChromaDB.

| HTTP | Ý nghĩa |
| --- | --- |
| `201` | Đã lập chỉ mục tài liệu, trả `document_id`, `filename` và `chunk_count`. |
| `200` | Cùng tài liệu đã được lập chỉ mục, kết quả được tái sử dụng. |
| `401` | Token nội bộ thiếu hoặc không hợp lệ. |
| `409` | UUID đã được dùng cho tài liệu khác trong cùng phạm vi. |
| `413`, `415`, `422` | Payload quá lớn, đuôi file không hỗ trợ, hoặc thông tin/file không hợp lệ. |
| `503` | Bận hoặc lỗi lập chỉ mục. Backend có thể gửi lại cùng UUID. File gốc đã lưu được giữ để phục hồi sau lỗi. |

File gốc và `metadata.json` nằm trong `data/uploads/<scope_hash>/<document_id>/`. `scope_hash` được tạo từ cặp `user_id` và `project_id`. Tên file gốc lưu trong metadata, còn file trên đĩa dùng tên `original` kèm đuôi. Thư mục upload mặc định bỏ qua nội dung trong Git. ChromaDB tiếp tục dùng `.chroma/` để truy xuất. Đặt `RAG_UPLOAD_DIR` và `RAG_DB_DIR` nếu triển khai với ổ lưu trữ riêng hoặc Docker volume. Có thể đặt `RAG_DEVICE=cpu` hoặc `RAG_OFFLINE=1` sau khi đã tải mô hình vào cache. API hiện lập chỉ mục trong thời gian xử lý request và dùng một worker với ChromaDB local.

## Phân tích mã nguồn Python và log

Backend gọi `POST /internal/v1/analyze-code` trên cùng dịch vụ, với token Bearer nội bộ và payload JSON. Có thể dùng lệnh sau nếu lưu JSON vào `request.json`:

```powershell
curl.exe -X POST http://127.0.0.1:8001/internal/v1/analyze-code `
  -H "Authorization: Bearer $env:RAG_INTERNAL_TOKEN" `
  -H "Content-Type: application/json" `
  --data-binary "@request.json"
```

```json
{
  "request_id": "request-1",
  "session_id": "session-1",
  "user_id": "user-1",
  "project_id": "project-1",
  "hint_level": "Level 3",
  "language": "python",
  "user_message": "Vì sao list bị IndexError?",
  "code_context": {
    "content": "items = [10]\nindex = len(items)\nvalue = items[index]",
    "relative_path": "src/main.py",
    "start_line": 21,
    "end_line": 23
  },
  "parsed_error": {"error_type": "IndexError", "message": "list index out of range", "error_line": 23},
  "raw_diagnostics": [],
  "terminal_log": null,
  "execution_trace": null,
  "conversation_history": []
}
```

- `start_line`, `end_line`, `error_line` và `line` đều tính từ 1 trên file gốc, với `end_line` bao gồm dòng cuối. Khi diagnostic gửi `range.start.line` theo quy ước VS Code, API chuyển từ chỉ số bắt đầu ở 0. Nếu `parsed_error` hoặc diagnostic thuộc file khác, truyền kèm `relative_path` hoặc đường dẫn tương ứng.
- Với traceback dạng văn bản, bộ phân tích lấy frame cuối gắn với exception. `execution_trace` có thể là văn bản hoặc object gồm `error_type`, `message` và `frames` với `relative_path` và `line`. Thông báo lỗi không có vị trí vẫn xuất hiện trong bằng chứng. Một lỗi xuất hiện trong cả `parsed_error` và traceback ở cùng dòng được gộp thành một mục bằng chứng với nhiều nguồn.
- Kết quả trả `findings`, `evidence`, `data_flow` và `analysis_limits`. `assessment` là `static` khi quy tắc nhận diện được dấu hiệu từ mã, `possible` khi còn giả định, và `corroborated` khi có bằng chứng cùng loại lỗi, file và dòng. `status=partial` chỉ ra giới hạn như code trích đoạn, lời gọi chưa biết tác động hoặc lỗi ở ngoài phạm vi. `syntax_error` giữ lại bằng chứng log để Backend có thể tiếp tục hiển thị.
- Bộ phân tích hỗ trợ Python, dùng AST và theo dõi gán biến, kiểu/giá trị đơn giản, độ dài dãy và hợp nhất dữ kiện qua `if/else`. Các quy tắc đầu tiên nhận diện chỉ số ngoài giới hạn, chia cho 0 và truy cập thuộc tính trên `None`. Vòng lặp, ngoại lệ, tác dụng phụ của lời gọi và phân tích liên hàm có giới hạn. Endpoint phân tích cục bộ, dùng đường dẫn làm metadata để đối chiếu và xử lý nội dung code mà Backend gửi. Có thể gọi trực tiếp `code_analysis.analyzer.analyze(AnalysisRequest(...))` trong Python.

## Chẩn đoán nguyên nhân với Ollama

`POST /internal/v1/diagnose` nhận cùng JSON và Bearer token với `/internal/v1/analyze-code`. AI Engine chạy AST–Log, truy xuất RAG theo cặp `user_id` và `project_id`, rồi gửi code và bằng chứng đã chuẩn hóa cho Ollama. Nếu không truy xuất được RAG trong 4 giây hoặc kho gặp lỗi, chẩn đoán tiếp tục với AST–Log và trả `rag_status: "unavailable"`.

### Cấu hình local

1. Từ `module-3/RAG`, sao chép `.env.example` sang `.env` và đặt `RAG_INTERNAL_TOKEN` cùng giá trị với Backend. Đặt `LLM_MODEL` bằng tên mô hình cục bộ đã cài, lấy từ `ollama list`. AI Engine tự đọc `.env`; biến môi trường vốn có được ưu tiên.
2. Khởi động Ollama trên cùng máy với địa chỉ loopback. Đặt `OLLAMA_NO_CLOUD=1` **trong môi trường của tiến trình Ollama** và khởi động lại Ollama để bảo đảm cấu hình local-only. `LLM_PROVIDER` hiện nhận `ollama`. Các key Gemini, Claude và OpenAI trong file mẫu dành cho adapter cloud nếu nhóm triển khai sau. [Ollama local-only](https://docs.ollama.com/faq#how-do-i-disable-ollamas-cloud-features)
3. Chạy API bằng lệnh Uvicorn ở trên. Gửi payload mẫu đã lưu ở bước AST–Log để thử chẩn đoán.

```powershell
curl.exe -X POST http://127.0.0.1:8001/internal/v1/diagnose `
  -H "Authorization: Bearer $env:RAG_INTERNAL_TOKEN" `
  -H "Content-Type: application/json" `
  --data-binary "@request.json"
```

Phản hồi có `request_id`, `findings[]`, `analysis_limits`, `rag_status` và `retries`. Mỗi finding có `error_type`, `root_cause`, `finding_status`, `confidence`, `evidence[]`, `target_range` và `required_context`. Trạng thái `corroborated` yêu cầu bằng chứng AST đã đối chiếu trùng loại lỗi và nằm trong khoảng dòng mục tiêu. `suspected` là giả thuyết dưới ngưỡng 0.7. `insufficient_context` trả nguyên nhân `null` và mô tả dữ liệu còn thiếu. Khi không định vị được lỗi trong đoạn trích, `target_range` có thể là `null`.

Adapter Ollama truyền JSON Schema qua `format`. AI Engine kiểm tra lại cấu trúc bằng Pydantic, từ chối ID bằng chứng không hợp lệ, kiểm tra phạm vi dòng và dựng nội dung `evidence[]` từ dữ liệu gốc. Tổng deadline là 22 giây, với tối đa hai lần sinh lại khi đầu ra bị từ chối. Endpoint trả `503 LLM_UNAVAILABLE`, `504 LLM_TIMEOUT` hoặc `502 GUARDRAIL_VIOLATION` tương ứng. Kết quả chẩn đoán được dùng làm đầu vào cho bước sinh hướng dẫn Level 1–3. [Ollama Structured Outputs](https://docs.ollama.com/capabilities/structured-outputs)

## Phản hồi AI đã kiểm duyệt cho Backend

`POST /internal/v1/ai/diagnose` nhận cùng payload JSON và Bearer token với API AST–Log. API dùng AST–Log, RAG và Ollama để sinh một phản hồi, rồi kiểm tra trước khi trả về. Sử dụng endpoint này trong luồng Backend → AI Engine.

```powershell
curl.exe -X POST http://127.0.0.1:8001/internal/v1/ai/diagnose `
  -H "Authorization: Bearer $env:RAG_INTERNAL_TOKEN" `
  -H "Content-Type: application/json" `
  --data-binary "@request.json"
```

Phản hồi theo [JSON Schema Contract 2](../specs/001-ai-output-guardrails/contracts/ai-success-response.schema.json). Mỗi mục `findings[]` có nhóm `error_type` (ví dụ `RUNTIME_ERROR`), mã `error_code` (ví dụ `IndexError`), vị trí, nguyên nhân, trạng thái, mức tin cậy và nhãn bằng chứng. `target_range` ở cấp ngoài là vùng thay thế toàn bộ đoạn code gửi xuống nếu số dòng nhất quán; `error_location` là dòng liên quan của từng finding. `references` được lấy từ metadata của các chunk đã truy xuất và được viện dẫn hợp lệ.

- **Level 1–2** yêu cầu `suggested_code: null`. Guardrail kiểm tra Markdown, code HTML và dấu hiệu mã viết trực tiếp trong `answer`, `root_cause` và `required_context`. Có thể trích một dòng mã gốc dạng inline hoặc trích khối tối đa năm dòng khớp đoạn gốc. Bộ dò mã trong văn bản dùng quy tắc cú pháp, với phạm vi nhận diện hữu hạn.
- **Level 3** cho phép mã thay thế khi có finding đủ căn cứ và vùng thay thế hợp lệ. Khi chưa đủ căn cứ, API trả hướng kiểm tra và có thể trả `suggested_code: null`.
- Mỗi request có tối đa **một lần sinh đầu và hai lần retry**, cùng deadline **22 giây**. Phản hồi không qua kiểm duyệt bị loại trước khi gửi sang Backend. Lỗi runtime trả cùng cấu trúc phản hồi với `status: "error"` và `validation.status: "failed"`, dùng `502 GUARDRAIL_VIOLATION`, `503 LLM_UNAVAILABLE` hoặc `504 LLM_TIMEOUT`. Backend có thể ánh xạ lỗi guardrail thành `AI_INVALID_RESPONSE` cho Extension.

## Kiểm thử

```powershell
.\.venv\Scripts\python.exe -m pip install pytest httpx
.\.venv\Scripts\python.exe -m pytest -q
```

Các bài kiểm thử tạo PDF và DOCX trong lúc chạy, kiểm tra giới hạn token, overlap, thứ tự nội dung, lỗi đầu vào và khả năng khôi phục seed khi ghi gián đoạn. Bộ kiểm thử truy xuất kiểm tra cách ly kho giữa người dùng/dự án, xếp hạng, loại trùng và ký tự cố đóng khối ngữ cảnh. Các bài kiểm thử API kiểm tra lưu file gốc, token, giới hạn upload, cách ly dự án và gửi lại sau lỗi. Kiểm thử dùng ChromaDB local và embedding giả lập để chạy offline.
