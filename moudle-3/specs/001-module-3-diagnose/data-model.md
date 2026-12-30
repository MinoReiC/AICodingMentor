# Mô hình dữ liệu hai module

| Thực thể | Chủ sở hữu | Dữ liệu/quy tắc |
| --- | --- | --- |
| Contract 1 request | Module 2 | UUID v4 `request_id`; tùy chọn `session_id`; `message`, code, diagnostics, log, `file_context`, cấp hướng dẫn và cờ RAG. Tối đa 100 KB. |
| Client identity | Module 2 | Header `X-Client-Id` phải là UUID v4; dùng nhất quán cho session ownership và scope tài liệu USER. |
| ParsedError | Module 2 | `error_category`, `error_type`, `error_message`, `error_line`; kết hợp diagnostics với log thay vì dùng tên IDE tool làm loại lỗi. |
| Contract 2 request | Module 3 | UUID v4, level, code snippet, relative path/line offset, language, diagnostics/log, history, execution trace tùy chọn và danh tính đã được Module 2 xác thực. |
| AST report | Module 3 | Ngôn ngữ, hỗ trợ parser, cú pháp, lỗi/vị trí, symbols, control flow và assignment; giới hạn số node/kết quả. |
| KnowledgeChunk | Module 3 | ID xác định từ document/content version/index; text và metadata `scope`, `user_id`, file, trang, language. |
| Session/history | Module 2 | Session gắn `client_id`; storage bật thì PostgreSQL/SQLite, tắt thì memory TTL 30 phút, tối đa năm lượt. |
| DiagnoseResponse | Module 3 | ID, level, answer, nullable suggested code, references từ chunk thật, qualitative confidence/basis, validation checks/warnings và `error: null`. |
| ErrorResponse | Module 2/3 | `status: error`, correlation ID nếu xác định được và `error.code/message`; không trả success-shaped fallback. |

`line_offset` là dòng 1-based tương ứng dòng đầu snippet; `file_line = line_offset + snippet_line - 1`. References chỉ chứa nguồn Chroma thực sự được model chọn. Confidence không phải xác suất; validation không bao gồm thực thi runtime. Module 2 sở hữu metadata/file gốc; Module 3 sở hữu index vector.
