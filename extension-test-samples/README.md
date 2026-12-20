# Bộ File Test Đầy Đủ Cho AI Coding Mentor Extension (`extension-test-samples/`)

Thư mục này chứa toàn bộ mã nguồn mẫu, traceback giả lập và kịch bản test để kiểm tra đầy đủ các tính năng của **Module 1 (VS Code Extension) → Module 2 (Backend) → Module 3 (AI/RAG Engine + PostgreSQL + Ollama)**.

> Mở thư mục `D:\HKDN_MAIN\extension-test-samples` trong cửa sổ **Extension Development Host (`F5`)** để test thuận tiện nhất.

## Danh sách file & tính năng tương ứng

| Thư mục / File | Ngôn ngữ / Loại | Tính năng & Tiêu chí kiểm thử |
| --- | --- | --- |
| [python/01_index_error.py](python/01_index_error.py) | Python | Luồng **Level 1 → Level 2 → Level 3** (bằng nút nâng cấp nhanh), **Direct Apply (`SELECTION`)**, **Diff View** khi đổi `document_version`, lưu PostgreSQL |
| [python/02_key_none_zero_division.py](python/02_key_none_zero_division.py) | Python | `KeyError`, `AttributeError` (`NoneType`), `ZeroDivisionError`; đối chiếu **RAG** nhiều mục trong `python-debugging.md` |
| [python/03_syntax_and_mutable_default.py](python/03_syntax_and_mutable_default.py) | Python | Kiểm tra **Tree-sitter AST** phát hiện `SyntaxError` (`syntax_valid = false`) và lỗi logic tham số mặc định `[]` |
| [python/04_large_file_over_300_lines.py](python/04_large_file_over_300_lines.py) | Python (>300 dòng) | Kiểm tra **giới hạn `aiCodingMentor.maxCodeLines = 300`**: gửi cả file bị chặn tại client, bôi đen riêng hàm `buggy_discount` ở cuối file (`SELECTION`) sẽ gửi thành công |
| [java/OrderService.java](java/OrderService.java) | Java | `NullPointerException`, `IndexOutOfBoundsException`, `ArithmeticException` + RAG `java-debugging.md` + Java AST |
| [java/NumberParserDemo.java](java/NumberParserDemo.java) | Java | `NumberFormatException`, `ConcurrentModificationException` + bản sửa Level 3 |
| [cpp/01_vector_bounds.cpp](cpp/01_vector_bounds.cpp) | C++ | Truy cập ngoài biên `std::vector` + vòng lặp vô tận `size_t` (`i >= 0`) + RAG `cpp-debugging.md` |
| [cpp/02_pointer_and_init.cpp](cpp/02_pointer_and_init.cpp) | C++ | Con trỏ `nullptr`, biến chưa khởi tạo, dangling pointer trả về địa chỉ biến stack |
| [javascript/01_array_and_nan.js](javascript/01_array_and_nan.js) | JavaScript | Vòng lặp `i <= items.length` sinh `NaN` và `TypeError: Cannot read properties of undefined` + RAG `javascript-debugging.md` |
| [javascript/02_async_and_json.js](javascript/02_async_and_json.js) | JavaScript | Quên `await` trước Promise và `JSON.parse` không bọc `try/catch` |
| [javascript/03_jsx_component.jsx](javascript/03_jsx_component.jsx) | JSX (`javascriptreact`) | Kiểm tra ánh xạ `javascriptreact -> javascript` giữa VS Code và Module 3 |
| [unsupported/unsupported_sample.rb](unsupported/unsupported_sample.rb) | Ruby | Kiểm tra luồng báo lỗi **`422 → 400 UNSUPPORTED_LANGUAGE`** cho ngôn ngữ ngoài 4 ngôn ngữ MVP |
| [terminal-logs/sample_tracebacks_and_secrets.txt](terminal-logs/sample_tracebacks_and_secrets.txt) | Terminal Log | Chứa sẵn traceback Python/Java/C++/JS + mẫu có `API_KEY`, `Bearer`, `PASSWORD`, DB URI để test tự tách & che `[REDACTED]` từ 1 ô chat duy nhất |

## Thứ tự test đề xuất nhanh (5 phút)
1. Mở [python/01_index_error.py](python/01_index_error.py), bôi đen hàm `sum_elements` (dòng 8–12).
2. Copy **Mục 1** trong [terminal-logs/sample_tracebacks_and_secrets.txt](terminal-logs/sample_tracebacks_and_secrets.txt) dán thẳng vào ô chat → `Enter` → nhận **Level 1**.
3. Bấm **`Giải thích sâu hơn (Level 2) →`** → nhận **Level 2**.
4. Bấm **`Xem giải pháp (Level 3) →`** → nhận **Level 3** + **Code Preview**.
5. Bấm **`Áp dụng sửa`** → xem sửa trực tiếp (`Ctrl+Z` hoàn tác, sửa 1 chữ trong file rồi bấm lại **`Áp dụng sửa`** để xem **Diff View**).
6. Mở **Lịch sử** kiểm tra phiên đã lưu trong PostgreSQL, sau đó thử lần lượt file Java, C++, JS, Ruby và file > 300 dòng!


# cấu trúc thư mục Test luồng
extension-test-samples/
├── README.md                                  # Bảng hướng dẫn & thứ tự test từng ca
├── python/
│   ├── 01_index_error.py                      # Test Level 1 -> 2 -> 3, Direct Apply & Diff View (document_version)
│   ├── 02_key_none_zero_division.py           # Test KeyError, AttributeError (NoneType), ZeroDivisionError + RAG
│   ├── 03_syntax_and_mutable_default.py       # Test Tree-sitter AST phát hiện SyntaxError & mutable default []
│   └── 04_large_file_over_300_lines.py        # Test 308 dòng: chặn ACTIVE_FILE > 300 dòng & cho phép khi SELECTION
├── java/
│   ├── OrderService.java                      # Test NullPointerException, IndexOutOfBoundsException, ArithmeticException
│   └── NumberParserDemo.java                  # Test NumberFormatException, ConcurrentModificationException
├── cpp/
│   ├── 01_vector_bounds.cpp                   # Test std::vector out-of-bounds & vòng lặp vô tận size_t
│   └── 02_pointer_and_init.cpp                # Test nullptr, biến chưa khởi tạo, dangling pointer
├── javascript/
│   ├── 01_array_and_nan.js                    # Test off-by-one sinh NaN & TypeError undefined/null
│   ├── 02_async_and_json.js                   # Test quên await Promise & JSON.parse không try/catch
│   └── 03_jsx_component.jsx                   # Test ánh xạ languageId javascriptreact -> javascript
├── unsupported/
│   └── unsupported_sample.rb                  # Test luồng báo lỗi 422 -> 400 UNSUPPORTED_LANGUAGE (Ruby)
└── terminal-logs/
    └── sample_tracebacks_and_secrets.txt      # Mẫu traceback Python/Java/C++/JS + mẫu có ANSI/API_KEY/DB URI để test [REDACTED]