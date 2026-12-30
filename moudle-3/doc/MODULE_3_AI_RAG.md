# Module 3 — AI & RAG Engine

**Trạng thái** · Bản đề xuất để nhóm Module 3 và Module 2 chốt phạm vi, giao tiếp và tiêu chí nghiệm thu.

Module 3 chẩn đoán lỗi từ đoạn code và thông tin do Backend gửi, rồi tạo hướng dẫn giúp người học hiểu lỗi và tự kiểm tra. Sản phẩm chung là tiện ích VS Code. Phần nhóm Module 3 bàn giao là dịch vụ AI nội bộ, luồng lập chỉ mục tài liệu và bộ kiểm thử hai luồng đó.

## 1. Đánh giá và phạm vi

Chia sản phẩm thành VS Code Extension, Backend và AI Engine là hợp lý. Backend có một đầu mối quản lý phiên, danh tính và metadata tài liệu. Nhóm AI có thể kiểm thử chất lượng chẩn đoán bằng request mẫu trong lúc hai nhóm còn lại triển khai.

| Bên sở hữu | Phần việc |
| --- | --- |
| Module 1 — VS Code | Thu thập đoạn code, diagnostics và log. Hiển thị hướng dẫn. Xin xác nhận trước khi áp dụng bản sửa. |
| Module 2 — Backend | Xác thực người dùng, chuẩn hóa thông tin lỗi, chọn đoạn code và số dòng, quản lý phiên và lịch sử, tiếp nhận tài liệu và quản lý metadata. Điều phối request và ánh xạ response ra VS Code. |
| Module 3 — AI & RAG Engine | Xác thực payload nội bộ, đối chiếu bằng chứng, phân tích tĩnh, truy xuất tri thức theo phạm vi, tạo hướng dẫn theo cấp, kiểm tra output. Trích xuất, chia đoạn, embedding và lưu/xóa chunk. |

Các điểm cần xử lý trước khi triển khai song song:

- **Mã yêu cầu.** SRS Module 3 dùng FR-04 cho truy xuất tài liệu cá nhân và FR-11 cho trả kết quả. SRS BE dùng FR-11 khi mô tả bàn giao quản trị kho tri thức. Giữ nghĩa của FR-11 trong SRS Module 3 và đặt mã riêng cho lập chỉ mục, xóa và truy xuất tri thức chung. Ánh xạ chúng sang `FR-BE-13..18`.
- **Kiểu giao tiếp.** Mục 4.2 của SRS BE mô tả diagnose đồng bộ. Cập nhật FR-11 của Module 3 theo mô hình trả kết quả trên cùng HTTP request.
- **Khả năng chẩn đoán.** Bắt đầu với Python và bằng chứng trong phạm vi snippet. Khi thiếu code, log hoặc thông tin file, trả giả thuyết có điều kiện hoặc hỏi thêm dữ liệu. Đưa phân tích đa ngôn ngữ, liên file và execution trace đầy đủ vào giai đoạn mở rộng.
- **Quyền truy xuất.** Đồng bộ SRS Module 3 để hỗ trợ `GLOBAL` và `USER`. Trong môi trường nhiều người dùng, Module 2 lấy `user_id` từ danh tính đã xác thực. Module 3 nhận danh tính qua giao tiếp nội bộ được xác thực và lọc ngay trong truy vấn vector.
- **Nghiệm thu.** Chốt một OpenAPI và bộ fixture dùng chung. Đo độ chính xác, độ khớp vị trí, chất lượng hướng dẫn và độ trễ riêng trên máy demo. Ghi nhận đó là kết quả đo trên cấu hình cụ thể.

## 2. Kiến trúc phân tầng Module 3

Triển khai một service FastAPI nội bộ với bốn tầng logic. Dùng hai use case độc lập cho chẩn đoán lỗi và quản lý chỉ mục tài liệu.

| Tầng | Thư mục gợi ý | Trách nhiệm |
| --- | --- | --- |
| API | `app/api/` | Endpoint, schema Pydantic, xác thực service và ánh xạ ngoại lệ HTTP. |
| Application | `app/application/` | Điều phối `DiagnoseCode`, `IngestDocument`, `DeleteDocument`. Quản lý deadline và xử lý khi một phụ thuộc lỗi. |
| Domain | `app/domain/` | Mô hình bằng chứng, quy tắc cấp độ, phạm vi truy xuất và kiểm tra kết quả. |
| Infrastructure | `app/infrastructure/` | Adapter Python AST, Ollama, embedding, ChromaDB, PyMuPDF và python-docx. |

```mermaid
flowchart LR
    BE["Module 2 · Backend"] --> API["Module 3 · FastAPI"]
    API --> D["Diagnose · Thu thập bằng chứng"]
    D --> R["Truy xuất theo phạm vi"]
    R --> G["Ollama · Sinh hướng dẫn"]
    G --> V["Kiểm tra cấp độ, bằng chứng và schema"]
    V -->|HTTP response| BE
    API --> I["Ingest và Delete · Quản lý chunk"]
    I --> C[("ChromaDB")]
    R --> C
```

### Luồng chẩn đoán

1. Chuẩn hóa input và đối chiếu `parsed_error` với snippet, diagnostics và log. Dùng AST và quy tắc cục bộ khi parser đọc được đoạn Python. Mã nguồn được xử lý như dữ liệu.
2. Tạo truy vấn từ câu hỏi, tên lỗi, ngôn ngữ và symbol liên quan. Truy xuất `GLOBAL` và chỉ bổ sung `USER` khi `use_user_docs=true` và có danh tính đáng tin cậy. Khi Chroma không khả dụng hoặc thiếu đoạn phù hợp, tiếp tục bằng code và log.
3. Gọi LLM một lần trên luồng thông thường để sinh kết quả theo schema nội bộ. Kiểm tra cấp độ, dòng code và ID bằng chứng. Tạo `references` từ metadata của các chunk được sử dụng. Giới hạn nội dung từ log, history, code và tài liệu trong phần dữ liệu tham chiếu của prompt.
4. Trả HTTP response cho BE. Ghi `request_id`, thời lượng từng bước và mã lỗi để tra cứu. Giữ raw code, log và nội dung tài liệu ngoài nhật ký vận hành.

| Cấp | Nội dung người học nhận |
| --- | --- |
| Level 1 | Vùng nên xem và một câu hỏi gợi mở. `suggested_code` là `null`. |
| Level 2 | Cơ chế gây lỗi, bằng chứng và bước kiểm tra. `suggested_code` là `null`. |
| Level 3 | Bản sửa khi đủ ngữ cảnh, lý do sửa và cách kiểm tra. Nếu chưa đủ bằng chứng, trả `suggested_code: null` kèm thông tin cần bổ sung. |

Áp dụng quy tắc Level 1–2 lên `answer` và trích dẫn hiển thị. Lọc lời giải Level 3 khỏi lịch sử đưa vào prompt khi người dùng hạ cấp.

### Luồng tài liệu

Đọc PDF/DOCX, chia đoạn theo trang hoặc tiêu đề, sinh embedding và lưu chunk kèm `document_id`, `scope`, `user_id` nếu có, vị trí nguồn và phiên bản embedding. Dùng cùng phiên bản embedding cho index và query. Lưu code gửi để chẩn đoán trong bộ nhớ xử lý của request, còn chỉ mục vector dành cho tài liệu tri thức.

Dùng ID chunk xác định theo tài liệu, phiên bản nội dung và vị trí. Lập chỉ mục phiên bản mới trước khi chuyển truy xuất sang bản mới. Chốt cách đối soát theo `document_id` và phiên bản khi BE hết thời gian chờ, vì vector có thể đã được ghi. Tuần tự hóa ingest, sync và delete trên cùng tài liệu. Các quy tắc phiên bản và đối soát là bổ sung cho luồng quản lý tài liệu, sau PoC diagnose.

## 3. Contract 2 và các JSON cần thống nhất

Đối với Module 3, dữ liệu từ BE là **request**. Kết quả gửi lại BE là **response**. Module 2 tiếp tục ánh xạ response sang Contract 1 cho VS Code.

Spec Kit dùng OpenAPI, các JSON mẫu và tiêu chí nghiệm thu làm đầu vào cho quá trình phát triển. Service FastAPI xử lý JSON khi sản phẩm chạy. Đề xuất dưới đây giữ các endpoint, enum cấp độ và bốn trường response thành công của SRS BE để hai nhóm dễ tích hợp. Phần bổ sung cần được thống nhất qua bước Clarify trước khi đưa vào OpenAPI dùng chung.

### 3.1. BE gửi Module 3 — `POST /internal/v1/ai/diagnose`

Ví dụ theo SRS BE §4.2, bổ sung `relative_path` để nối snippet với traceback hoặc diagnostic đúng file. Snippet bắt đầu ở dòng 20 và truy cập `arr[i]` ở dòng 23.

```json
{
  "request_id": "550e8400-e29b-41d4-a716-446655440000",
  "session_id": "98a7b6c5-4d3e-41f0-a1b2-c3d4e5f60708",
  "user_id": null,
  "use_user_docs": false,
  "message": "Vì sao vòng lặp bị IndexError?",
  "code_snippet": "def sum_elements(arr):\n    total = 0\n    for i in range(len(arr) + 1):\n        total += arr[i]\n    return total",
  "relative_path": "src/main.py",
  "line_offset": 20,
  "language": "python",
  "hint_level": "Level 2",
  "parsed_error": {
    "error_category": "RUNTIME",
    "error_type": "IndexError",
    "error_message": "list index out of range",
    "error_line": 23
  },
  "raw_diagnostics": [],
  "terminal_log": "Traceback (most recent call last):\n  File \"src/main.py\", line 23, in sum_elements\nIndexError: list index out of range",
  "conversation_history": [],
  "execution_trace": null
}
```

| Nội dung | Đề xuất chốt với BE |
| --- | --- |
| Tọa độ nguồn | `line_offset` là dòng đầu snippet theo hệ 1-based. Ví dụ dòng thứ 4 trong snippet ở trên là `20 + 4 - 1 = 23`. Chấp nhận dòng lỗi có thể nằm ngoài snippet. |
| Đường dẫn snippet | `relative_path` là đường dẫn tương đối trong workspace, tùy chọn và có thể `null` khi chưa biết. Trường này là bổ sung. Khi file hoặc dòng không khớp, đánh dấu giới hạn và dùng bằng chứng còn lại. |
| Trường bắt buộc | `request_id` và `session_id` là UUID v4. `hint_level` là một trong ba giá trị quy định. `message` là chuỗi. Nếu UI để trống câu hỏi, Backend gửi `message: ""`. |
| Giá trị thiếu | Đề xuất chuẩn hóa `language` về `plaintext`, các mảng thiếu về `[]`, và giữ `parsed_error` hoặc `terminal_log` là `null` khi thiếu. `line_offset` là số nguyên từ 1 nếu biết dòng đầu, hoặc `null` nếu chưa biết. Nếu chưa biết dòng đầu, mô tả vị trí tương đối trong snippet. PoC chấp nhận `execution_trace: null`. |
| Diagnostic và lịch sử | Đề xuất tái sử dụng các trường diagnostic của Contract 1. Mỗi phần tử lịch sử có `role`, `content` và `hint_level` nếu đã biết. BE gửi tối đa năm lượt gần nhất theo thứ tự cũ đến mới. Hai nhóm chốt enum và quy tắc lọc lời giải cũ theo cấp độ. |
| Danh tính và cờ RAG | Chỉ truy xuất `USER` khi `use_user_docs=true` và có `user_id` từ BE đã xác thực. Thiếu danh tính thì dùng `GLOBAL` nếu có. |
| Deadline và lỗi | Giữ thứ tự Extension 30 giây, BE 25 giây, LLM tối đa 20 giây. Module 3 đặt deadline tổng nhỏ hơn 25 giây và dành thời gian cho phân tích, RAG, kiểm tra output và trả kết quả. |

#### Tạo request từ log

1. Extension gửi log và câu hỏi nếu người dùng có nhập. Backend kiểm tra và che đường dẫn máy cá nhân, chuỗi kết nối, token hoặc mật khẩu. Giữ nguyên mã lỗi, stack frame liên quan và chuỗi `cause`.
2. Backend tự đặt `request_id` và `session_id` theo UUID v4, lấy `hint_level` từ UI và dùng mặc định của sản phẩm nếu UI chưa chọn. Nếu câu hỏi trống, gửi `message: ""`.
3. Backend lưu log đã lọc vào `terminal_log`. Có thể dùng parser hoặc AI để trích `language`, `relative_path` và `parsed_error` gồm `error_category`, `error_type`, `error_message`, `error_line`. Kiểm tra thông tin trích xuất với log và để `null` khi chưa xác định. `code_snippet` và `line_offset` có thể để `null` nếu chỉ có log.
4. Backend kiểm tra JSON rồi gửi đến `POST /internal/v1/ai/diagnose`. Module 3 dùng cấu hình Spec Kit và Ollama chạy cục bộ để sinh hướng dẫn; ChromaDB/RAG trong tài liệu này vẫn là thiết kế, chưa có trong runtime hiện tại. Ca Prisma cần giữ cả lỗi pool `45028` và nguyên nhân lồng `45044` về khóa RSA. [Cách tạo request từ log](../README.md)

### 3.2. Module 3 trả BE — HTTP 200

```json
{
  "level": "Level 2",
  "answer": "Ở dòng 22, vòng lặp cho phép i bằng len(arr). Khi đó truy cập arr[i] ở dòng 23 vượt chỉ số cuối cùng. Em có thể kiểm tra giá trị của i và len(arr) ở lượt cuối để xác nhận.",
  "suggested_code": null,
  "references": []
}
```

Yêu cầu đủ bốn trường `level`, `answer`, `suggested_code`, `references`. `level` khớp với `hint_level` trong request, `answer` là chuỗi có nội dung, `suggested_code` là chuỗi hoặc `null`, `references` luôn là mảng. Khi có nguồn RAG, đề xuất chốt từng phần tử gồm `title`, `source`, `programming_language`, `snippet` theo mẫu public của BE. `source` dùng URL hoặc mã tài liệu phù hợp để hiển thị. Có thể đối chiếu log qua `X-Request-Id` nếu hai nhóm thống nhất header này.

Module 3 có thể giữ loại lỗi, vị trí và các ID bằng chứng trong schema nội bộ để kiểm tra đầu ra. Chỉ mở rộng response public khi Extension có use case cụ thể cần các trường đó.

### 3.3. Module 3 trả BE — ngoại lệ

Đây là **schema đề xuất** để hai nhóm chốt cùng OpenAPI. Ví dụ timeout trả HTTP `504`.

```json
{
  "request_id": "550e8400-e29b-41d4-a716-446655440000",
  "error": {
    "code": "AI_TIMEOUT",
    "message": "Dịch vụ phân tích đã hết thời gian xử lý."
  }
}
```

| Tình huống | Xử lý đề xuất |
| --- | --- |
| Payload sai schema hoặc `hint_level` sai | Module 3 trả `400 INVALID_PAYLOAD`. `request_id` ở envelope lỗi có thể `null` nếu body thiếu định danh hợp lệ. BE ghi nhận lỗi hợp đồng nếu request lỗi do bước ánh xạ nội bộ. |
| Diagnose hết deadline | Module 3 trả `504 AI_TIMEOUT`. BE ánh xạ thành `504` cho VS Code. |
| Kết nối model lỗi hoặc model trả output không hợp lệ | Module 3 trả lỗi có cấu trúc. BE ánh xạ thành `502`, với mã nội bộ đã thống nhất để tra cứu. |
| Thiếu bằng chứng hoặc RAG không trả đoạn phù hợp | Khi vẫn tạo được hướng dẫn có ích, trả `200` với giới hạn trong `answer` và `references: []` nếu không dùng nguồn nào. |

### 3.4. BE trả VS Code — HTTP 200

BE dùng `request_id` và `session_id` do BE quản lý, bổ sung `status` và `error`, và dịch `level` về enum của Extension. Với Level 1–2, BE giữ `suggested_code: null` như lớp kiểm tra cuối. Đây là response public tham chiếu để kiểm tra tích hợp.

```json
{
  "request_id": "550e8400-e29b-41d4-a716-446655440000",
  "session_id": "98a7b6c5-4d3e-41f0-a1b2-c3d4e5f60708",
  "status": "success",
  "level": "DETAILED_EXPLANATION",
  "answer": "Ở dòng 22, vòng lặp cho phép i bằng len(arr). Khi đó truy cập arr[i] ở dòng 23 vượt chỉ số cuối cùng. Em có thể kiểm tra giá trị của i và len(arr) ở lượt cuối để xác nhận.",
  "suggested_code": null,
  "references": [],
  "error": null
}
```

Ánh xạ cấp độ theo thứ tự `Level 1 → BASIC_HINT`, `Level 2 → DETAILED_EXPLANATION` và `Level 3 → SOLUTION`. Sau đây là ví dụ **đề xuất** cho response public khi Module 3 hết deadline sau lúc BE đã tạo phiên. HTTP status đi kèm là `504`.

```json
{
  "request_id": "550e8400-e29b-41d4-a716-446655440000",
  "session_id": "98a7b6c5-4d3e-41f0-a1b2-c3d4e5f60708",
  "status": "error",
  "level": "DETAILED_EXPLANATION",
  "answer": null,
  "suggested_code": null,
  "references": [],
  "error": {
    "code": "AI_TIMEOUT",
    "message": "Dịch vụ phân tích đã hết thời gian xử lý."
  }
}
```

Module 2 và Module 1 cần xác nhận cùng một schema public cho lỗi, đặc biệt `answer: null` và trạng thái `error`. Nếu Extension đã có error envelope khác, BE ánh xạ theo envelope đã thống nhất.

### 3.5. Health và tài liệu

| Endpoint nội bộ | BE gửi | Module 3 trả theo ví dụ SRS BE |
| --- | --- | --- |
| `GET /internal/v1/health` | Không có body. | `status` và `service`, ví dụ `ok` và `module3-ai-rag-engine`. |
| `POST /internal/v1/rag/documents/ingest` | `multipart/form-data` gồm `document_id`, `scope`, `user_id` khi `USER`, và `file` PDF/DOCX. | `document_id`, `status`, `chunk_count`, `error`. Chốt kiểu `error` và thời điểm trả `SUCCESS` hoặc `FAILED`. |
| `DELETE /internal/v1/rag/documents/{document_id}` | `document_id` trên URL. Module 2 kiểm tra quyền trước khi gọi. | `document_id` và `deleted`. Chốt kết quả khi gọi lại sau khi chunk đã được xóa. |

## 4. PoC đề xuất và tiêu chí nghiệm thu

PoC chứng minh một lỗi Python đi được từ HTTP request đến hướng dẫn đúng cấp. Dùng FastAPI, Ollama local và Postman hoặc fixture HTTP để giả lập BE. Nạp trước một đoạn tài liệu Python vào ChromaDB để chứng minh RAG.

| Ca kiểm thử | Kết quả đạt |
| --- | --- |
| Cùng input `IndexError` qua ba cấp | JSON đúng schema, ánh xạ dòng 22 và 23 đúng. Level 1 hỏi gợi mở, Level 2 giải thích cơ chế lỗi, Level 3 gợi ý sửa và cách kiểm tra. |
| Level 1–2 có lịch sử Level 3 | `suggested_code` là `null` và nội dung hiển thị giữ đúng mức gợi ý. |
| `execution_trace: null` và input thiếu ngữ cảnh | Vẫn trả phản hồi hợp lệ. Khi thiếu bằng chứng, nêu giả thuyết hoặc dữ liệu cần bổ sung. |
| Có đoạn RAG phù hợp | `references` khớp nguồn đã nạp. |
| RAG không khả dụng hoặc không có nguồn phù hợp | Luồng diagnose vẫn hoạt động bằng code và log, với `references: []`. |
| Model hết deadline | Trả lỗi có cấu trúc theo contract, trước deadline của BE. Ghi lại thời lượng trên máy demo. |

Sau PoC, hoàn thiện ingest/delete, thêm `USER`, cập nhật tri thức chung và kiểm thử cô lập tài liệu giữa hai người dùng. Sau đó mới mở rộng danh mục lỗi và ngôn ngữ dựa trên kết quả đo.

## 5. Dùng GitHub Spec Kit trong nhóm

Áp dụng đầy đủ chín bước của luồng Spec-Driven Development cho feature PoC. Chạy Constitution một lần ở cấp dự án. [GitHub Spec Kit Quickstart](https://github.github.com/spec-kit/quickstart) · [Tham chiếu các lệnh](https://github.com/github/spec-kit/blob/main/docs/reference/agentic-sdd.md)

| Bước | Việc cần làm và kết quả cần có |
| --- | --- |
| 1. Constitution | Chốt nguyên tắc về Contract 2, bằng chứng, mức hướng dẫn và quyền truy xuất dữ liệu. |
| 2. Specify | Viết `spec.md` cho ca `IndexError`, ba cấp, nguồn RAG và hành vi khi thiếu bằng chứng. Dùng JSON ở mục 3 làm ví dụ và mục 4 làm tiêu chí nghiệm thu. |
| 3. Clarify | Đưa các điểm về `relative_path`, `line_offset`, nullability, lịch sử, references và lỗi cho hai nhóm chốt. Ghi quyết định trở lại đặc tả. |
| 4. Plan | Viết `plan.md` cho kiến trúc bốn tầng, lựa chọn công nghệ và chiến lược kiểm thử. Tạo bản OpenAPI và fixture dựa trên các quyết định đã chốt. |
| 5. Checklist | Rà yêu cầu có đủ điều kiện pass/fail cho ba cấp, lỗi, nguồn trích dẫn, dữ liệu rỗng và quyền truy xuất. |
| 6. Tasks | Viết `tasks.md` theo thứ tự hợp đồng và fixture, chẩn đoán, LLM và validator, RAG, tích hợp BE. Gắn mỗi task với một yêu cầu hoặc ca nghiệm thu. |
| 7. Analyze | Đối chiếu `spec.md`, `plan.md` và `tasks.md` để phát hiện yêu cầu bị thiếu hoặc mâu thuẫn. Ví dụ, `Level 2` cấm code sửa trong response thì phải có task kiểm cả `answer` và `suggested_code`. |
| 8. Implement | Triển khai theo task và chạy fixture ở từng mốc. Kiểm thử BE ánh xạ đúng cấp độ và mã lỗi public. |
| 9. Converge | Đối chiếu mã nguồn và kết quả kiểm thử với đặc tả. Ghi lại các hạng mục còn thiếu và thực hiện vòng sửa cho đến khi đủ tiêu chí PoC. |

Spec Kit còn có các luồng riêng cho đánh giá ý tưởng, sửa lỗi và cập nhật sản phẩm đang vận hành. Dùng luồng đánh giá khi cân nhắc một hướng như mở rộng sang JavaScript, và luồng sửa lỗi khi một fixture từng đạt bắt đầu thất bại. [Tài liệu Spec Kit](https://github.github.com/spec-kit/)

**Thứ tự bàn giao đề xuất** · Chốt Contract 2 và fixture chung → chạy PoC độc lập → chạy PoC qua BE thật → hoàn thiện luồng tài liệu và quyền truy xuất → mở rộng bộ ca kiểm thử.

## Tài liệu đối chiếu

- [SRS Module 2 v4.0](SRS_Backend_Orchestrator_Module2_Nhom3.3_v4.0.docx), đặc biệt §4.2, §5 và các yêu cầu `FR-BE-13..18`.
- [SRS Module 3 v2.0](SRS_AI-Powered_RAG_Engine_for_Guided_Code_Debugging_and_Error_Explanation.docx), đặc biệt §1.5, §2.5, §3 và §6.2.
