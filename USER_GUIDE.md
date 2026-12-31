# Hướng Dẫn Sử Dụng Chi Tiết — AI Coding Mentor for Guided Debugging and Error Explanation

Tài liệu này mô tả đầy đủ **tất cả các tính năng hiện có** của hệ thống (gồm **Module 1 — VS Code Extension**, **Module 2 — Backend Orchestrator**, **Module 3 — AI & RAG Engine**) và hướng dẫn sử dụng chi tiết từng tính năng.

---

## 1. Tổng quan kiến trúc & Phạm vi hỗ trợ

```text
VS Code Extension (Module 1)
   │  REST + X-Client-Id (UUID v4)
   ▼
Backend Orchestrator (Module 2 — FastAPI :8000) ──► PostgreSQL 16 (:5434 host / :5432 container)
   │  Contract 2 + Bearer Token nội bộ
   ▼
AI & RAG Engine (Module 3 — FastAPI :8001)
   ├── Tree-sitter AST (Python, Java, C++, JavaScript)
   ├── ChromaDB + SentenceTransformer (all-MiniLM-L6-v2)
   └── Ollama Local (qwen2.5-coder:3b @ 127.0.0.1:11435)
```

- **Ngôn ngữ lập trình hỗ trợ**: `Python`, `Java`, `C++` (`c`, `cpp`, `c++`), `JavaScript` (`js`, `javascript`, `javascriptreact`). Ngôn ngữ khác (ví dụ Ruby, Rust, Go) sẽ trả về lỗi `400 UNSUPPORTED_LANGUAGE`.
- **Phạm vi đọc mã nguồn**: Chỉ thu thập **1 file đang mở** (`ACTIVE_FILE`) hoặc **đoạn code đang bôi đen** (`SELECTION`) kèm IDE Diagnostics của file đó — không tự động quét toàn bộ thư mục workspace.
- **Phạm vi kiểm chứng**: Phân tích tĩnh (AST + đối chiếu log/diagnostics) và kiểm tra cú pháp cho bản sửa đề xuất; hệ thống **không thực thi code người dùng** lúc runtime.

---

## 2. Cách khởi động hệ thống

### Bước 1: Chạy Ollama cục bộ (cổng `11435`)
Mở PowerShell giữ riêng cho Ollama (trỏ vào kho model ở ổ D để không làm đầy ổ C):
```powershell
$env:OLLAMA_MODELS = 'D:\RAG_AI_MENTOR\ollama_models'
$env:OLLAMA_HOST = '127.0.0.1:11435'
ollama serve
```

### Bước 2: Chạy Docker Compose (PostgreSQL + AI Engine + Backend)
Tại `D:\HKDN_MAIN`:
```powershell
docker compose up -d --wait
Invoke-RestMethod http://127.0.0.1:8000/api/v1/health | ConvertTo-Json -Depth 5
```
Kiểm tra trường `"status"` là `"healthy"` (`postgres: "up"`, `ai_engine: "up"`, `ollama_status: "up"`, `rag_status: "ready"`).

### Bước 3: Mở VS Code Extension (`F5`)
1. Mở thư mục `D:\HKDN_MAIN` (hoặc `D:\HKDN_MAIN\module-1`) trong VS Code.
2. Nhấn **`F5`** để mở cửa sổ **Extension Development Host**.
3. Trong cửa sổ mới, mở thư mục test mẫu [extension-test-samples/](extension-test-samples/README.md) và bấm biểu tượng **AI Coding Mentor** trên **Activity Bar** bên trái.

---

## 3. Chi tiết các tính năng & Hướng dẫn sử dụng

### Tính năng 1: Theo dõi trạng thái kết nối (`Status Badge`)
- **Mô tả**: Hiển thị trạng thái thực tế của Backend, PostgreSQL, AI Engine, Ollama và ChromaDB ngay trên đầu Sidebar.
- **Các trạng thái**:
  - `Sẵn sàng` (xanh lá): Toàn bộ Backend + PostgreSQL + AI Engine + Ollama + RAG đang hoạt động bình thường.
  - `Cảnh báo: ...` (vàng — `degraded`): Backend vẫn chạy nhưng một thành phần suy giảm (ví dụ dùng SQLite fallback hoặc RAG/Ollama chưa sẵn sàng).
  - `Backend Offline` (đỏ): Không kết nối được Backend tại `aiCodingMentor.backendBaseUrl`.
  - `MOCK MODE` (xanh dương): Chạy giả lập độc lập không cần Backend (`aiCodingMentor.useMockMode = true`).
- **Cách dùng**: Bấm trực tiếp vào badge trạng thái bất kỳ lúc nào để kiểm tra lại `/api/v1/health`. Nếu đang kẹt ở `MOCK MODE` do User Settings cũ, bấm vào badge `MOCK MODE` → chọn **`Kết nối Backend thật`** (hoặc chạy lệnh `AI Coding Mentor: Switch Backend / Mock Mode`).

---

### Tính năng 2: Thu thập ngữ cảnh thông minh (`Context Bar` & `IDE Diagnostics`)
- **Mô tả**: Extension tự động theo dõi editor đang mở và cập nhật thanh ngữ cảnh phía trên khung chat gồm: tên file tương đối, phạm vi (`SELECTION` hoặc `ACTIVE_FILE`), khoảng dòng, `document_version`, số lượng lỗi `Error` từ IDE Diagnostics.
- **Hai chế độ thu thập**:
  1. **`SELECTION` (Khuyên dùng)**: Bôi đen đúng hàm/đoạn code nghi ngờ lỗi trong editor. Extension chỉ gửi đoạn đã chọn và cho phép **Áp dụng sửa trực tiếp** ở Level 3.
  2. **`ACTIVE_FILE`**: Không bôi đen gì. Extension tự lấy toàn bộ nội dung file đang mở (nếu file vượt `aiCodingMentor.maxCodeLines = 2000` dòng hoặc gói tin vượt **512 KB / 524,288 bytes**, Extension sẽ cảnh báo và yêu cầu bôi đen thu gọn). File dài hơn 300 dòng vẫn gửi được: AI engine dựng lược đồ file (danh sách hàm/class kèm số dòng) và chỉ gửi các cửa sổ code trọng tâm quanh lỗi/breakpoint/vị trí con trỏ để phân tích.
- **Chuột phải mở nhanh**: Trong editor, bôi đen đoạn code → chuột phải → chọn **`Ask AI Coding Mentor`** để mở Sidebar và tự focus vào ô nhập.
- **Xử lý file ngoài workspace**: Nếu mở file lẻ ngoài thư mục dự án, Extension tự chuẩn hóa `relative_path` về tên file để Backend không từ chối đường dẫn tuyệt đối.

---

### Tính năng 3: Hướng dẫn gỡ lỗi sư phạm 3 cấp độ (`Pedagogical Scaffolding`)
Người học có thể chọn cấp độ ở 3 nút dưới đáy khung chat trước khi gửi:
1. **`Level 1 — Gợi ý` (`BASIC_HINT`)**:
   - Chỉ nêu dấu hiệu cần quan sát và câu hỏi gợi mở bằng lời thường.
   - Không tiết lộ code sửa (`suggested_code = null`), không dùng code block hay biểu thức thay thế.
2. **`Level 2 — Giải thích` (`DETAILED_EXPLANATION`)**:
   - Trình bày 3 phần: *Dấu hiệu → Nguyên nhân → Cách xác nhận*.
   - Không trả về bản sửa (`suggested_code = null`).
3. **`Level 3 — Giải pháp` (`SOLUTION`)**:
   - Trình bày 4 phần: *Dấu hiệu → Nguyên nhân → Hướng sửa → Kiểm chứng*.
   - Trả về mã nguồn đã sửa tối thiểu trong khung **`Code Preview`** (`suggested_code`), được Module 3 kiểm tra hợp lệ cú pháp bằng Tree-sitter AST trước khi trả về.

---

### Tính năng 4: Nâng cấp cấp độ nhanh 1-click (`Quick Escalation`)
- **Mô tả**: Sau khi nhận câu trả lời từ Mentor, không cần gõ lại câu hỏi từ đầu nếu bạn muốn đi sâu hơn trên cùng vấn đề đó.
- **Cách dùng**:
  - Ngay dưới câu trả lời **Level 1** gần nhất, bấm nút **`Giải thích sâu hơn (Level 2) →`**.
  - Ngay dưới câu trả lời **Level 2** gần nhất, bấm nút **`Xem giải pháp (Level 3) →`**.
- **Cơ chế**: Extension tự động giữ nguyên `session_id` hiện tại, câu hỏi gốc ban đầu, đoạn code/vùng `SELECTION` và Terminal Log (ngay cả khi bạn đã tạm chuyển sang tab khác) rồi gửi yêu cầu ở cấp độ kế tiếp.

---

### Tính năng 5: Tự nhận diện & lọc bảo mật Terminal Log trong 1 ô nhập duy nhất
- **Mô tả**: Giao diện chỉ dùng **1 ô nhập duy nhất** ở đáy khung chat. Bạn có thể:
  - Chỉ gõ câu hỏi (*"Tại sao hàm này bị lỗi?"*)
  - Chỉ dán thẳng đoạn traceback/lỗi từ Terminal (*`Traceback... IndexError: list index out of range`*)
  - Hoặc gõ câu hỏi ở trên rồi xuống dòng (`Shift+Enter`) dán kèm traceback ngay bên dưới.
- **Cách xử lý tự động**:
  - Extension tự phát hiện dấu hiệu stack trace / lỗi biên dịch (Python, Java, C++, JavaScript, mã màu ANSI) để tách thành `message` + `terminal_log`.
  - Tự động **xóa mã màu ANSI**, **che dữ liệu nhạy cảm** (`Bearer ...`, `API_KEY=...`, `PASSWORD=...`, `SECRET=...`, URI database `postgres://...` → `[REDACTED]`) và cắt gọn tối đa **50 dòng cuối / 4.000 ký tự**.
  - Module 2 dùng `terminal_log` để bóc chính xác `error_type` và `error_line`, cắt cửa sổ code ±20 dòng quanh dòng lỗi và nâng độ tin cậy (`confidence`) lên `HIGH` nếu khớp với code/diagnostics.

---

### Tính năng 6: Code Preview, Sao chép & Áp dụng sửa an toàn (`document_version` & `Diff View`)
Ở kết quả **Level 3** có khung **Code Preview**:
- **`Sao chép`**: Copy toàn bộ `suggested_code` vào clipboard.
- **`Áp dụng sửa`** với 2 cơ chế bảo vệ chống ghi đè nhầm:
  1. **Áp dụng trực tiếp (`WorkspaceEdit`)**: Chỉ chạy khi bạn giữ nguyên vùng **`SELECTION`**, file gốc vẫn đang mở và **`document_version` chưa thay đổi** kể từ lúc gửi câu hỏi. Sửa xong có thể nhấn `Ctrl+Z` để hoàn tác ngay.
  2. **Mở Diff View 2 bên (`vscode.diff`)**: Tự động kích hoạt khi `document_version` đã thay đổi (do bạn sửa thêm code trong lúc chờ AI), khi phạm vi là toàn file (`ACTIVE_FILE`), hoặc khi file gốc đã đóng — giúp bạn tự đối chiếu và ghép thay đổi an toàn.

---

### Tính năng 7: Nguồn tham chiếu RAG (`Nguồn tham chiếu RAG`)
- **Mô tả**: Khi câu trả lời trích dẫn tài liệu từ kho vector ChromaDB, bên dưới nội dung Mentor sẽ hiện mục thu gọn **`Nguồn tham chiếu RAG (N)`** liệt kê tên tài liệu (ví dụ `python-debugging.md`), vị trí nguồn (`#page=1`) và ngôn ngữ lập trình tương ứng.
- **Cách dùng**: Bấm vào dòng `Nguồn tham chiếu RAG (...)` để mở xem các nguồn đã dùng làm căn cứ.

---

### Tính năng 8: Dừng giữa chừng & Thử lại khi lỗi (`AbortController` & `Retry`)
- **Nút `Dừng`**: Khi đang gửi request (spinner quay), bấm **`Dừng`** để hủy ngay HTTP request đang chờ thông qua `AbortController`.
- **Nút `Thử lại`**: Khi gặp lỗi tạm thời (như `504 Gateway Timeout`, `503 Service Unavailable`, lỗi mạng), bong bóng lỗi có nút **`Thử lại`** để gửi lại đúng yêu cầu vừa trượt.

---

### Tính năng 9: Quản lý phiên hội thoại & Lịch sử trên PostgreSQL (`Lịch sử` & `New Session`)
- **`New Session`**: Bắt đầu cuộc hội thoại hoàn toàn mới (`session_id = null`), xóa khung chat hiện tại trên giao diện.
- **`Lịch sử`**: Bấm nút **`Lịch sử`** ở góc trên phải Sidebar để:
  - Xem danh sách các phiên đã lưu trên PostgreSQL (lọc riêng theo `X-Client-Id` của máy bạn).
  - Bấm vào 1 phiên để tải lại toàn bộ tin nhắn cũ và tiếp tục hỏi nối tiếp trong phiên đó.
  - Bấm **`Làm mới`** để cập nhật danh sách hoặc bấm xóa phiên không cần nữa (`DELETE /api/v1/sessions/{session_id}`).
- Nếu một phiên không còn tồn tại hoặc thuộc `X-Client-Id` khác (`404 SESSION_NOT_FOUND`), Extension tự reset `session_id` để lượt tiếp theo tạo phiên mới an toàn.

---

### Tính năng 10: Danh tính Client ẩn danh (`X-Client-Id`)
- Extension tự sinh và lưu bền vững một UUID v4 làm `X-Client-Id` trong `globalState` của VS Code, gắn vào mọi request gửi lên Backend để phân tách lịch sử và tài liệu cá nhân giữa các người dùng.
- Mở Command Palette (`Ctrl+Shift+P`) để dùng:
  - **`AI Coding Mentor: View / Copy Client ID`**: Xem hoặc sao chép `X-Client-Id` hiện tại.
  - **`AI Coding Mentor: Reset / Set Client ID`**: Sinh UUID mới (tách phiên mới) hoặc nhập lại `X-Client-Id` cũ để khôi phục lịch sử phiên.

---

### Tính năng 11: Tự động bắt lỗi Terminal qua VS Code Shell Integration (`FR-CL-05`)
- **Mô tả**: Khi chạy lệnh trong Terminal tích hợp của VS Code bị lỗi (`exit code != 0`), Extension tự thu thập đầu ra lỗi, lọc mã màu ANSI và ẩn secret/API key (`[REDACTED]`), sau đó hiện thanh thông báo ngay trên ô chat (`Terminal lỗi (exit X): ...`).
- **Cách dùng**: Bấm nút **`Đính kèm log`** (hoặc **`×`** để bỏ qua) trước khi nhấn `Send` — không cần tự copy-paste từ Terminal.

---

### Tính năng 12: Upload Tài liệu Cá nhân RAG & Bắt lỗi Business Logic (Kiểm tra trước ở Backend)
- **Mô tả**: Bấm nút **`Tài liệu`** ở góc trên Sidebar để mở trình quản lý tài liệu cá nhân (`.pdf`, `.docx`, `.md`, `.txt`, tối đa 10 MB) gắn theo `X-Client-Id` của riêng bạn, dùng để kiểm tra lỗi nghiệp vụ (**Business Rules / Specs**) song song với debug kỹ thuật thông thường.
- **Ba chế độ phân tích**:
  1. **`Code thường` (`STANDARD`)**: Chỉ kiểm tra code/AST/log thông thường, không truy vấn tài liệu cá nhân.
  2. **`Theo Tài liệu` (`BUSINESS_DOCS`)**: Bắt buộc đối chiếu code với các tài liệu cá nhân đang tích chọn; Backend kiểm tra trước trạng thái tài liệu trong CSDL — **nếu chưa tải tài liệu hợp lệ sẽ chặn ngay với `400 USER_DOCS_REQUIRED` để không tốn 1 token AI nào**.
  3. **`Tự động` (`AUTO`)**: Nếu đã tích chọn tài liệu hoặc câu hỏi nhắc đến quy định/nghiệp vụ/tài liệu, Backend tự chuyển `BUSINESS_DOCS`; ngược lại giữ `STANDARD`.
- **REST API quản lý tài liệu (Module 2)**:
  - `POST /api/v1/documents` (`multipart/form-data`, `.pdf`/`.docx`/`.md`/`.txt`), `GET /api/v1/documents`, `DELETE /api/v1/documents/{document_id}` (theo `X-Client-Id`).
  - Admin `GLOBAL` scope (header `X-Admin-Key`): `GET/POST/PUT/DELETE /api/v1/admin/knowledge`, `POST /api/v1/admin/knowledge/sync`.

---

## 4. Cấu hình Extension trong VS Code Settings (`Ctrl+,`)

Tìm từ khóa **`AI Coding Mentor`** trong Settings:

| Tên setting | Mặc định | Ý nghĩa |
| --- | --- | --- |
| `aiCodingMentor.useMockMode` | `false` | `false`: kết nối Backend thật; `true`: chạy Mock Mode offline không cần server |
| `aiCodingMentor.backendBaseUrl` | `http://localhost:8000` | Địa chỉ Backend Orchestrator (Module 2) |
| `aiCodingMentor.requestTimeoutMs` | `190000` | Thời gian chờ tối đa (ms) cho mỗi yêu cầu phân tích |
| `aiCodingMentor.maxCodeLines` | `2000` | Số dòng tối đa cho phép gửi `ACTIVE_FILE` (vùng chọn `SELECTION` luôn bị giới hạn tối đa 300 dòng) |
| `aiCodingMentor.autoCollectDiagnostics` | `true` | Tự động đính kèm lỗi IDE Diagnostics của file đang mở |

---

## 5. Bộ kiểm thử tự động & file test mẫu

- **Thư mục file test tương tác trong Extension**: [extension-test-samples/](extension-test-samples/README.md) (đủ Python, Java, C++, JavaScript/JSX, Ruby unsupported, file mẫu >300 dòng cho giới hạn `SELECTION`, traceback + mẫu lọc bí mật).
- **Lệnh kiểm thử tự động toàn hệ thống**:
  - Module 1: `cd module-1 && npm run typecheck && npm test && npm run test:live`
  - Module 2: `cd module-2 && .\.venv\Scripts\python.exe -m pytest -q`
  - Module 3: `cd moudle-3 && .\.venv\Scripts\python.exe -m unittest discover -s tests -v`
