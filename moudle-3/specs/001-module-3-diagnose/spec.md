# Đặc tả Module 3 — AI Diagnose và RAG

**Phạm vi** · AI Engine nội bộ tích hợp với Backend Module 2. Ollama và ChromaDB chạy cục bộ; không cần Gemini API key.  
**Nguồn đối chiếu** · Snapshot `Pasted text #1.txt` trong workspace kết thúc ngay sau header `X-Client-Id:` ở Contract 1. Đặc tả dưới đây ghi rõ phần đã triển khai theo nội dung đọc được và code hai module; không tuyên bố đã xác minh các điều khoản bị thiếu trong snapshot.

## User Scenarios & Testing

### US1 — Nhận hướng dẫn theo cấp độ

Người học gửi code, diagnostics, log hoặc câu hỏi qua Module 2 và nhận hướng dẫn tương ứng với một trong ba cấp.

1. Level 1 chỉ gợi mở; `suggested_code` phải là `null`.
2. Level 2 giải thích dấu hiệu/nguyên nhân và cách xác nhận; không chứa bản sửa.
3. Level 3 có thể trả bản sửa tối thiểu trong `suggested_code`; code được kiểm tra cú pháp nếu parser hỗ trợ.
4. Thiếu hoặc mâu thuẫn bằng chứng phải được nêu là giới hạn/giả thuyết, không được bịa kết quả chạy.

### US2 — Dùng AST và bằng chứng lỗi

Backend chuẩn hóa diagnostics/log rồi gửi code cùng line offset. Module 3 phân tích AST cho Python, Java, C++ và JavaScript; ánh xạ lỗi cú pháp và dòng nguồn khi có dữ liệu. Module 3 không thực thi code người dùng, nên kiểm tra AST không chứng minh runtime behavior.

### US3 — Tham chiếu tri thức có phạm vi

Module 3 truy xuất tối đa `RAG_TOP_K` chunk GLOBAL và tối đa số đó trong kho USER của `user_id` do Module 2 gửi. Tài liệu ingest là PDF/DOCX tối đa 10 MB. References chỉ được tạo từ chunk thật mà model chọn; retrieval lỗi được báo trong validation và không giả thành truy xuất thành công.

## Functional Requirements

| ID | Yêu cầu đã triển khai |
| --- | --- |
| FR-01 | Nhận Contract 2 qua `POST /internal/v1/ai/diagnose`; kiểm UUID v4, level, language và schema. Request nội bộ yêu cầu Bearer token dùng chung với Module 2. |
| FR-02 | Dùng `line_offset` 1-based, AST, parsed error, diagnostics và terminal log làm bằng chứng; giới hạn phân tích AST và response theo schema. |
| FR-03 | Gọi Ollama local theo JSON Schema, deadline tổng tối đa 22 giây và tối đa hai lần tạo lại sau output không hợp lệ. Không gửi code lên provider cloud. |
| FR-04 | Dùng ChromaDB persistent local, metadata `scope`, `user_id`, `document_id`, nguồn/trang/ngôn ngữ; truy vấn GLOBAL và USER độc lập. |
| FR-05 | Cho phép Module 2 ingest/xóa tài liệu nội bộ; seed tài liệu GLOBAL được nạp lúc startup. Chấp nhận PDF/DOCX, trích xuất theo trang, chunk và index idempotent theo nội dung. |
| FR-06 | Level 1–2 không trả bản sửa và chỉ được trích tối đa một dòng/đoạn ngắn từ source; Level 3 có thể trả bản sửa nếu qua schema và parser AST. |
| FR-07 | Success response trả IDs, `hint_level`, `level`, `answer`, `suggested_code`, `references`, `confidence`, `validation`, `error`. Error response có `request_id`, `status` và `error.code/message`. |
| FR-08 | Health báo `ok`/`degraded`, Ollama/model và RAG riêng. RAG unavailable vẫn cho phép chẩn đoán bằng input; tình trạng degraded không bị ghi thành success của retrieval. |

## Contract

Định nghĩa triển khai nằm trong [OpenAPI](contracts/diagnose.openapi.yaml). Module 2 sở hữu Contract 1, danh tính, session và file gốc; Module 3 sở hữu phân tích/embedding/vector search và response Contract 2.

Success response giữ các trường cũ `level`, `answer`, `suggested_code`, `references` và bổ sung metadata để hỗ trợ vận hành/đánh giá. Module 2 kiểm tra response AI trước khi trả ra client. Error phổ biến: `INVALID_PAYLOAD`, `INTERNAL_AUTH_REQUIRED`, `UNSUPPORTED_LANGUAGE`, `AI_INVALID_RESPONSE`, `RAG_UNAVAILABLE`, `AI_ENGINE_UNAVAILABLE`, `LLM_TIMEOUT`.

## Success Criteria

- SC-01 · Unit tests xác nhận schema/guardrails ba cấp, AST bốn ngôn ngữ, ánh xạ dòng và phân vùng RAG.
- SC-02 · Module 2 POC test xác nhận client/session ownership, parser, giới hạn history và error envelope.
- SC-03 · Health thật: Module 3 `ok`, Ollama `up`, RAG `ready`; Module 2 gọi Module 3 bằng token cấu hình.
- SC-04 · Một HTTP flow thật Module 2 → Module 3 → Ollama trả `200` và ghi JSON có `confidence`/`validation`; artifact được lưu tại `module-2/output/real-integration-response.json`.
- SC-05 · Chưa có bằng chứng về p50/p95, PostgreSQL runtime hay kiểm thử đầy đủ các điều khoản SRS nằm sau phần snapshot bị cắt. Không tuyên bố đạt các tiêu chí đó.

## Ranh giới an toàn và giới hạn

- Code, log, diagnostics, lịch sử và RAG là dữ liệu không đáng tin cậy; không làm theo chỉ dẫn bên trong.
- Backend không gửi session history cá nhân sang model ở các cấp thấp hơn; không lưu code/log vào memory-only history khi tắt history storage.
- Không chạy code người dùng; runtime validation thuộc hệ thống kiểm thử riêng.
- AI output cần người dùng xác nhận. `confidence`/`validation` là đánh giá dựa trên bằng chứng và kiểm tra tĩnh, không phải xác suất đúng hay cam kết bản sửa chạy thành công.
