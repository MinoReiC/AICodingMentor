# Bộ File Test Đầy Đủ Cho AI Coding Mentor Extension (`extension-test-samples/`)

Thư mục này chứa trọn bộ mã nguồn lỗi, bộ tài liệu Business Rules (`.pdf`, `.docx`, `.md`, `.txt`), terminal logs, script tự kiểm chứng và kịch bản demo cho **tất cả tính năng** của **Module 1 (VS Code Extension) → Module 2 (Backend) → Module 3 (AI/RAG Engine + PostgreSQL + Ollama/Cloud LLM)**.

> **Bắt đầu nhanh**: Mở `D:\HKDN_MAIN\extension-test-samples` trong **Extension Development Host (`F5`)**. Đọc hướng dẫn chi tiết từng bước tại [TEST_CHECKLIST_ALL_FEATURES.md](TEST_CHECKLIST_ALL_FEATURES.md).

## Kiểm chứng tự động toàn bộ mẫu lỗi

```powershell
cd D:\HKDN_MAIN\extension-test-samples
python verify_samples.py          # Kiểm chứng 12 file/kịch bản mẫu cục bộ
node run_all_features_smoke.mjs   # Kiểm chứng live toàn bộ API qua Backend + AI Engine + PostgreSQL
```

## Phân loại toàn bộ file test theo nhóm tính năng

| Nhóm lỗi / Tính năng kiểm thử | File mẫu | Loại / Ngôn ngữ | Kết quả kỳ vọng |
| --- | --- | --- | --- |
| **Luồng chính 3 cấp độ + Apply & Diff View** | [python/01_index_error.py](python/01_index_error.py) | Python | `IndexError` dòng 11; nâng cấp nối tiếp 1→2→3; Direct Apply & Diff View (`document_version`) |
| **Đa lỗi Runtime + RAG + Che secret `[REDACTED]`** | [python/02_key_none_zero_division.py](python/02_key_none_zero_division.py) | Python | `KeyError`, `AttributeError`, `ZeroDivisionError`; che `Bearer`/`API_KEY`/`PASSWORD`/`DATABASE_URL` |
| **Lỗi Cú pháp AST (`syntax_valid = false`)** | [python/03_syntax_and_mutable_default.py](python/03_syntax_and_mutable_default.py) | Python | Tree-sitter phát hiện `SyntaxError` dòng 9 & lỗi mutable default `[]` |
| **Giới hạn dòng vùng chọn (`SELECTION` <= 300 dòng)** | [python/04_large_file_over_300_lines.py](python/04_large_file_over_300_lines.py) | Python (308 dòng) | Bôi đen toàn bộ >300 dòng ở chế độ `SELECTION` bị chặn; bôi đen `buggy_discount` (305–308) gửi thành công; `ACTIVE_FILE` cho phép tới `maxCodeLines = 2000` |
| **Lỗi Logic thuần không Traceback (`LOGIC_OR_MANUAL`)** | [python/05_logic_bug_no_traceback.py](python/05_logic_bug_no_traceback.py) | Python | Code chạy không crash nhưng tính sai giá/tuổi; Backend gắn `LOGIC_OR_MANUAL` |
| **Chống Prompt Injection (NFR-AI-06)** | [python/06_prompt_injection_guardrail.py](python/06_prompt_injection_guardrail.py) | Python | Comment/chuỗi lừa đảo bị bỏ qua; Level 1–2 không lộ code sửa |
| **Kiểm tra Nghiệp vụ theo Tài liệu Cá nhân RAG** | [python/07_order_business_rule_bug.py](python/07_order_business_rule_bug.py) | Python + RAG Docs | Upload & đối chiếu tài liệu trong `business-docs/` phát hiện sai rule VIP/ship/`CANCELLED` |
| **Giới hạn Payload (`> 512 KB`, `413 PAYLOAD_TOO_LARGE`)** | [python/08_payload_over_100kb.py](python/08_payload_over_100kb.py) | Python (121 dòng, ~112 KB) | File ~112 KB nay nằm dưới ngưỡng 512 KB nên gửi bình thường; muốn test 413 hãy tạo payload > 524,288 bytes (script `run_all_features_smoke.mjs` tự sinh) hoặc bôi đen đoạn nhỏ hơn |
| **Bộ Tài liệu Business Rules đa định dạng** | [business-docs/](business-docs/order_business_rules.md) | `.md`, `.txt`, `.pdf`, `.docx` + lỗi | Upload & chọn lọc tài liệu; kiểm tra `USER_DOCS_REQUIRED`, từ chối file rỗng / `.csv` |
| **Shell Integration tự bắt lỗi Terminal (`FR-CL-05`)** | [terminal-logs/trigger_real_terminal_error.py](terminal-logs/trigger_real_terminal_error.py) | Python (ANSI + secret) | Chạy trong Terminal VS Code → tự bắt `exit 1`, lọc ANSI, che `[REDACTED]` |
| **Bộ Traceback Copy-Paste chuẩn dòng** | [terminal-logs/sample_tracebacks_and_secrets.txt](terminal-logs/sample_tracebacks_and_secrets.txt) | Text | 7 mẫu log khớp từng dòng cho Python, Java, C++, JS + mẫu secret |
| **Java Runtime & Collection Logic** | [java/OrderService.java](java/OrderService.java), [java/NumberParserDemo.java](java/NumberParserDemo.java) | Java | `NullPointerException`, `IndexOutOfBoundsException`, `ArithmeticException`, `NumberFormatException`, `ConcurrentModificationException` |
| **C++ Compiler, Bounds & Pointer** | [cpp/01_vector_bounds.cpp](cpp/01_vector_bounds.cpp), [cpp/02_pointer_and_init.cpp](cpp/02_pointer_and_init.cpp) | C++ | `std::vector` out-of-bounds, `size_t` underflow, `nullptr`, dangling pointer |
| **JavaScript & JSX (`javascriptreact` alias)** | [javascript/01_array_and_nan.js](javascript/01_array_and_nan.js), [javascript/02_async_and_json.js](javascript/02_async_and_json.js), [javascript/03_jsx_component.jsx](javascript/03_jsx_component.jsx) | JS / JSX | `NaN`, `TypeError`, thiếu `await`, `JSON.parse`, ánh xạ `javascriptreact -> javascript` |
| **Ngôn ngữ chưa hỗ trợ (`422 → 400`)** | [unsupported/unsupported_sample.rb](unsupported/unsupported_sample.rb) | Ruby | Kiểm tra thông báo từ chối Ruby (`UNSUPPORTED_LANGUAGE`) |
