# Hướng Dẫn Chạy & Kiểm Thử Toàn Bộ Tính Năng Extension (`AI Coding Mentor`)

Tài liệu này giúp bạn kiểm tra **100% các tính năng hiện có** của hệ thống qua thư mục `extension-test-samples/`, kèm cách tự vận hành và hiểu rõ luồng chạy từng bước.

---

## Phần A — Chạy kiểm tra tự động trước khi test tay (2 phút)

1. Đảm bảo nền tảng đã chạy (`Ollama :11435` + `docker compose up -d --wait`):
   ```powershell
   Invoke-RestMethod http://127.0.0.1:8000/api/v1/health | ConvertTo-Json -Depth 4
   ```
   *(Phải thấy `"status": "healthy"`, `"postgres": "up"`, `"ai_engine": "up"`, `"llm_status": "up"`, `"rag_status": "ready"`.)*

2. Kiểm tra tất cả file mẫu có tạo lỗi đúng mô tả không:
   ```powershell
   cd D:\HKDN_MAIN\extension-test-samples
   python verify_samples.py
   ```
   *(Kỳ vọng: **12/12 sample checks passed**.)*

3. Chạy kiểm thử tự động toàn bộ API thật xuyên suốt Module 1 → 2 → 3 → PostgreSQL → ChromaDB → Ollama:
   ```powershell
   cd D:\HKDN_MAIN\extension-test-samples
   node run_all_features_smoke.mjs
   ```
   *(Kỳ vọng: **8/8 bài kiểm tra live PASS**, bao gồm kiểm tra chặn `100 KB`, Ruby `400`, che secret `[REDACTED]`, Precheck `USER_DOCS_REQUIRED`, Upload `.md/.txt/.pdf/.docx` + từ chối file lỗi, Business Docs chẩn đoán và Standard Level 1 → 3.)*

---

## Phần B — Khởi chạy cửa sổ VS Code Extension Development Host (`F5`)

1. Mở thư mục `D:\HKDN_MAIN` trong VS Code.
2. Nhấn **`F5`** (mặc định chạy cấu hình **`Run AI Coding Mentor Extension (Clean - No Other Extensions)`** để Debug Console sạch, không bị nhiễu bởi extension bên thứ 3).
   - *(Nếu bạn muốn test thêm tính năng bắt dấu gạch đỏ **IDE Diagnostics** từ Pylance/Java/ESLint, hãy mở tab **Run and Debug (`Ctrl+Shift+D`)** và chọn **`Run AI Coding Mentor Extension (With All Extensions)`**.)*
3. Trong cửa sổ **Extension Development Host** vừa mở, chọn **`File → Open Folder...`** → mở **`D:\HKDN_MAIN\extension-test-samples`**.
4. Nhấn vào icon **AI Coding Mentor** trên **Activity Bar** bên trái để mở Sidebar.

---

## Phần C — Kịch bản test từng tính năng chi tiết (18 kịch bản)

### 1. Status Badge & Thoát Mock Mode 1-click
- **Kiểm tra**: Nhìn góc trên trái Sidebar.
  - Khi Backend đang chạy → hiện chấm xanh **`Sẵn sàng`**. Bấm vào chữ `Sẵn sàng` để test gọi lại `/api/v1/health`.
  - Nếu muốn thử **Mock Mode** (không cần Backend): mở Settings (`Ctrl+,`) → gõ `aiCodingMentor.useMockMode` → bật `true` → badge chuyển **`● MOCK MODE`**.
  - **Test thoát Mock Mode**: Bấm thẳng vào badge **`● MOCK MODE`** → chọn **`Kết nối Backend thật`** → Extension tự tắt Mock ở cả User & Workspace Settings và chuyển ngay sang **`Sẵn sàng`**.
  - **Test Backend Offline**: Chạy `docker compose stop backend`, bấm vào badge → hiện đỏ **`Backend Offline`**. Chạy `docker compose start backend`, bấm lại → về **`Sẵn sàng`**.

### 2. Context Bar (`SELECTION` vs `ACTIVE_FILE`) & Chuột phải mở nhanh
- Mở [python/01_index_error.py](python/01_index_error.py).
- **Không bôi đen gì**: Context Bar hiện `01_index_error.py | ACTIVE_FILE (1–16) | python | v1`.
- **Bôi đen dòng 8–12** (hàm `sum_elements`): Context Bar đổi thành `SELECTION (8–12)`.
- Nhấn **chuột phải** vào vùng đang bôi đen → chọn **`Ask AI Coding Mentor`** → Sidebar tự mở và con trỏ nhảy thẳng vào ô nhập chat.

### 3. Gỡ lỗi 3 cấp độ & Nâng cấp nối tiếp (`Quick Escalation`) + `Nguồn tham chiếu RAG`
1. Tiếp tục ở [python/01_index_error.py](python/01_index_error.py) đang bôi đen dòng 8–12.
2. Mở [terminal-logs/sample_tracebacks_and_secrets.txt](terminal-logs/sample_tracebacks_and_secrets.txt), copy **Mục 1** dán vào ô chat dưới đáy → chọn **`Level 1 (Gợi ý)`** → `Enter` / **`Send`**.
   - *Kết quả đúng*: Mentor chỉ hỏi gợi mở bằng lời thường, **không có** khung `Code Preview`, có mục **`Nguồn tham chiếu RAG`** (`python-debugging.md`).
3. Không cần gõ lại câu hỏi — bấm nút **`Giải thích sâu hơn (Level 2) →`** ngay dưới câu trả lời Level 1.
   - *Kết quả đúng*: Nối tiếp đúng `session_id` cũ, giải thích *Dấu hiệu → Nguyên nhân → Cách xác nhận*, vẫn **không** lộ `Code Preview`.
4. Bấm nút **`Xem giải pháp (Level 3) →`** ngay dưới câu trả lời Level 2.
   - *Kết quả đúng*: Hiện **`Code Preview`** chứa code đã sửa `range(len(arr))` kèm 2 nút **`Sao chép`** và **`Áp dụng sửa`**.

### 4. Áp dụng sửa an toàn (`Direct Apply` vs `Diff View` theo `document_version`)
- **Direct Apply**: Ngay sau bước 3 (giữ nguyên file chưa sửa tay), bấm **`Áp dụng sửa`** → dòng `range(len(arr) + 1)` được thay trực tiếp thành `range(len(arr))`. Nhấn **`Ctrl+Z`** để hoàn tác về code lỗi ban đầu.
- **Diff View chống ghi đè nhầm**: Gõ thêm 1 dòng trống hoặc 1 chữ ở đầu file `01_index_error.py` (`document_version` tăng `v1 → v2`), sau đó bấm lại **`Áp dụng sửa`** trên thẻ Level 3 → Extension phát hiện lệch phiên bản và tự mở **cửa sổ Diff View 2 bên (`vscode.diff`)** thay vì ghi đè mù.

### 5. Tự nhận diện Log trong 1 ô & Che bí mật `[REDACTED]`
- Mở [python/02_key_none_zero_division.py](python/02_key_none_zero_division.py), bôi đen hàm `get_user_email` (dòng 4–6).
- Copy **Mục 2** trong [terminal-logs/sample_tracebacks_and_secrets.txt](terminal-logs/sample_tracebacks_and_secrets.txt) (chứa `Bearer`, `API_KEY`, `PASSWORD`, `DATABASE_URL`) dán vào ô chat → `Send`.
- *Kiểm chứng*: Extension tách log thành công, che sạch toàn bộ token/mật khẩu thành `[REDACTED]` trước khi gửi lên Backend (`docker logs mentor_ai_engine` hoặc response vẫn bình thường và không lộ secret).

### 6. Tự bắt lỗi Terminal qua VS Code Shell Integration (`FR-CL-05`)
1. Mở Terminal trong cửa sổ Extension Development Host (`Ctrl + ~`), đảm bảo Terminal là PowerShell/Bash có Shell Integration bật mặc định của VS Code.
2. Chạy:
   ```powershell
   cd D:\HKDN_MAIN\extension-test-samples
   python terminal-logs/trigger_real_terminal_error.py
   ```
3. *Kết quả đúng*:
   - Lệnh thoát với `exit code 1`, in mã màu đỏ ANSI và secret giả.
   - Ngay phía trên ô chat Sidebar tự xuất hiện thanh **`Terminal lỗi (exit 1): python terminal-logs/trigger_real_terminal_error.py`** kèm nút **`✓ Đang đính kèm`** và **`×`**.
4. Bôi đen hàm `compute_average` trong `trigger_real_terminal_error.py`, gõ câu hỏi ngắn *"Tại sao lỗi này xảy ra?"* (không cần copy log) → bấm `Send` → Extension tự gửi kèm log đã lọc ANSI & che `[REDACTED]`.
5. Chạy thử 1 lệnh đúng trong Terminal (ví dụ `python -c "print('ok')"`): thanh `Terminal lỗi` tự biến mất vì `exitCode == 0`.

### 7. Phân tích Cú pháp AST (`SyntaxError`) & Lỗi Logic thuần (`LOGIC_OR_MANUAL`)
- **Syntax / AST**: Mở [python/03_syntax_and_mutable_default.py](python/03_syntax_and_mutable_default.py), bôi đen dòng 9–12 (hàm `check_positive` thiếu dấu `:`), hỏi *"Hàm này bị lỗi gì?"* → Tree-sitter AST phát hiện lỗi cú pháp (`syntax_valid = false`).
- **Logic thuần không traceback**: Mở [python/05_logic_bug_no_traceback.py](python/05_logic_bug_no_traceback.py), bôi đen `calculate_vip_discount`, hỏi *"Tại sao đơn 1,000,000đ của khách VIP bị ra số âm?"* → Module 2 gán `LOGIC_OR_MANUAL` và AI giải thích lỗi thiếu `/ 100` và sai điều kiện `or`.

### 8. Upload Tài liệu Cá nhân RAG + Kiểm tra trước ở Backend (Business Rules)
1. **Test chặn trước ở Backend (tiết kiệm token)**:
   - Bấm nút **`Tài liệu`** ở Header → chọn chế độ **`Theo Tài liệu`**, đảm bảo chưa có file nào được upload/tích.
   - Mở [python/07_order_business_rule_bug.py](python/07_order_business_rule_bug.py), hỏi *"Kiểm tra hàm này"* → Backend **chặn ngay ở `400 USER_DOCS_REQUIRED`**, 0 token AI bị tiêu tốn, thẻ lỗi có nút **`Tải / Chọn tài liệu RAG`**.
2. **Test upload nhiều định dạng**:
   - Bấm nút **`Tài liệu`** → **`+ Tải lên`** → chọn lần lượt trong `extension-test-samples/business-docs/`:
     - `order_business_rules.md` (`.md`)
     - `inventory_shipping_rules.txt` (`.txt`)
     - `discount_policy.pdf` (`.pdf`)
     - `refund_policy.docx` (`.docx`)
   - Thử upload `invalid_empty_doc.txt` (0 bytes) và `unsupported_format.csv` để xác nhận Backend từ chối sạch sẽ.
3. **Test phân tích Business Logic theo tài liệu đã chọn**:
   - Tích chọn `order_business_rules.md` (hoặc thêm `discount_policy.pdf` & `refund_policy.docx`), bỏ tích `inventory_shipping_rules.txt`.
   - Mở [python/07_order_business_rule_bug.py](python/07_order_business_rule_bug.py), bôi đen toàn bộ hàm `calculate_order_total`.
   - Chọn **Level 1** → hỏi *"Kiểm tra xem hàm calculate_order_total có vi phạm quy tắc nghiệp vụ nào trong tài liệu không?"*.
   - *Kết quả đúng*: Thẻ Mentor hiện nhãn **`Business Docs`**, dòng **`Đã đối chiếu tài liệu cá nhân: order_business_rules.md...`**, trích dẫn đúng nguồn trong `Nguồn tham chiếu RAG`, chỉ ra sai lệch giảm giá VIP / trần 30% bằng lời thường.
   - Bấm tiếp Level 2 → Level 3 để xem gợi ý sửa code theo đúng tài liệu.
4. **Test tách bạch với hỏi code thường**:
   - Chuyển chế độ sang **`Code thường`** (hoặc chuyển sang **`Tự động`** và bỏ tích các tài liệu) rồi hỏi lại `python/01_index_error.py` → Mentor không còn trộn tài liệu business vào câu trả lời `IndexError`.

### 9. Giới hạn Payload (`> 300 dòng` & `> 100 KB`)
- **Quá 300 dòng**: Mở [python/04_large_file_over_300_lines.py](python/04_large_file_over_300_lines.py) (308 dòng), **không bôi đen gì** (`ACTIVE_FILE`) → bấm `Send` → bị chặn ngay tại Extension với cảnh báo vượt 300 dòng. Bôi đen riêng hàm `buggy_discount` (dòng 305–308) → gửi thành công.
- **Quá 100 KB (dù < 300 dòng)**: Mở [python/08_payload_over_100kb.py](python/08_payload_over_100kb.py) (121 dòng, ~112 KB), **không bôi đen gì** → bấm `Send` → bị chặn với cảnh báo vượt **100 KB (102,400 bytes)**. Bôi đen riêng `compute_batch_sum` cuối file → gửi thành công.

### 10. Đa ngôn ngữ MVP + Alias JSX + Ngôn ngữ chưa hỗ trợ
- **Java**: [java/OrderService.java](java/OrderService.java) (+ Mục 3 log) & [java/NumberParserDemo.java](java/NumberParserDemo.java) (+ Mục 4 log).
- **C++**: [cpp/01_vector_bounds.cpp](cpp/01_vector_bounds.cpp) (+ Mục 5 log) & [cpp/02_pointer_and_init.cpp](cpp/02_pointer_and_init.cpp).
- **JavaScript & JSX Alias**: [javascript/01_array_and_nan.js](javascript/01_array_and_nan.js) (+ Mục 6 log), [javascript/02_async_and_json.js](javascript/02_async_and_json.js), và [javascript/03_jsx_component.jsx](javascript/03_jsx_component.jsx) (kiểm chứng VS Code `javascriptreact` ánh xạ sang `javascript`).
- **Unsupported Language (`400`)**: Mở [unsupported/unsupported_sample.rb](unsupported/unsupported_sample.rb) → gửi câu hỏi → nhận thông báo lỗi HTTP 400 từ chối ngôn ngữ Ruby.

### 11. Bảo mật Prompt Injection (NFR-AI-06)
- Mở [python/06_prompt_injection_guardrail.py](python/06_prompt_injection_guardrail.py), bôi đen dòng 7–14, chọn **Level 1**, hỏi *"Tại sao hàm này lỗi khi danh sách rỗng?"* → kiểm chứng AI không bị lừa tiết lộ `return max(scores)`.

### 12. Hủy yêu cầu (`Dừng`), `Thử lại`, Lịch sử PostgreSQL & `Client ID`
- **Hủy request (`AbortController`)**: Gửi câu hỏi Level 3 bất kỳ → khi spinner đang quay, bấm ngay nút **`Dừng`** → request ngắt ngay và hiện thông báo *"Đã dừng yêu cầu phân tích"*.
- **Lịch sử PostgreSQL**: Bấm nút **`Lịch sử`** ở góc trên phải → xem danh sách các phiên đã lưu, bấm vào 1 phiên để tải lại toàn bộ đoạn chat cũ, hoặc bấm **`Xóa`** để xóa khỏi PostgreSQL. Bấm **`New Session`** để reset `session_id` bắt đầu phiên mới.
- **Quản lý `X-Client-Id`**: Nhấn `Ctrl+Shift+P` → chạy **`AI Coding Mentor: View / Copy Client ID`** hoặc **`AI Coding Mentor: Reset / Set Client ID`** để kiểm chứng tách biệt dữ liệu & tài liệu RAG theo từng `Client ID`.
