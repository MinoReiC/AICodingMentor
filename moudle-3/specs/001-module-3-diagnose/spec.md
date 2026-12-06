# Đặc tả PoC — Hướng dẫn gỡ lỗi Python

**Trạng thái** · Bản nháp dựa trên Contract 2 trong SRS BE §4.2 và JSON mẫu trong tài liệu Module 3. File chính thức từ BE sẽ được dùng để kiểm tra tương thích trước khi tích hợp.

## User Scenarios & Testing

### Câu chuyện người dùng

### US1 — Hiểu và sửa lỗi theo cấp độ (P1)

Khi người học gửi code, lỗi hoặc kết quả sai, họ nhận được hướng dẫn vừa đủ với cấp đã chọn để tự kiểm tra. `IndexError` là một ca hồi quy.

1. Với ca mẫu, Level 1 chỉ hướng người học kiểm tra giới hạn của vòng lặp. `suggested_code` là `null`.
2. Cùng ca đó, Level 2 giải thích điều kiện ở dòng 22 dẫn đến truy cập vượt giới hạn ở dòng 23 và đưa bước xác nhận. `suggested_code` là `null`.
3. Level 3 đề xuất thay đổi trong phạm vi snippet, giải thích thay đổi và gợi ý kiểm tra với danh sách rỗng và có phần tử.
4. Khi hạ từ Level 3 xuống Level 1–2, câu trả lời và nguồn hiển thị giữ đúng mức gợi ý dù BE gửi lịch sử có lời giải.
5. Với ca thống kê đơn hàng, traceback chỉ có `TypeError`. Level 3 còn chỉ ra lỗi đếm đơn chưa thanh toán và đề xuất một bản sửa cho cả hai vấn đề có bằng chứng.

### US2 — Nhận phản hồi hữu ích khi dữ liệu thiếu (P1)

Khi log và snippet thiếu hoặc mâu thuẫn, người học cần biết bằng chứng nào còn dùng được và cần kiểm tra gì tiếp.

1. `execution_trace: null`, mảng rỗng và `plaintext` là đầu vào hợp lệ. Yêu cầu chỉ có câu hỏi đi qua luồng tư vấn.
2. Khi traceback chỉ đến file khác hoặc số dòng vượt phạm vi snippet, phản hồi nêu giới hạn và dùng dữ liệu còn lại.
3. Khi payload sai, Module 3 trả lỗi có cấu trúc. Khi hết deadline, BE nhận mã timeout để ánh xạ `504`.

### US3 — Dùng tài liệu làm nguồn tham chiếu (P2)

Người học muốn thấy nguồn đã hỗ trợ lời giải để có thể tra cứu.

1. Khi truy xuất được đoạn tri thức chung đã hỗ trợ câu trả lời, `references` chứa nguồn do Module 3 dựng từ chunk đó.
2. Khi kho vector lỗi hoặc không có đoạn phù hợp, tiếp tục chẩn đoán bằng code/log và trả `references: []` nếu không dùng nguồn.
3. Việc dùng kho cá nhân cần danh tính do BE xác thực và bộ lọc ở tầng truy vấn. Trong PoC, fixture sử dụng nguồn chung; nghiệm thu riêng tư là điều kiện của giai đoạn mở rộng.

## Requirements

### Functional Requirements

| ID | Yêu cầu |
| --- | --- |
| FR-P01 | Nhận request diagnose theo Contract 2, kiểm tra kiểu, UUID v4, cấp độ và `message` là chuỗi có thể rỗng. Khi người dùng chỉ gửi log hoặc code, Backend có thể gửi `message: ""`. |
| FR-P02 | Đối chiếu vị trí từ đoạn code, lỗi đã chuẩn hóa, diagnostics và log. Quy ước `line_offset` 1-based. Khi không biết đường dẫn hoặc dòng đầu, ghi rõ giới hạn phân tích. |
| FR-P03 | Gọi Gemini để sinh nội dung cho từng bước của cấp được chọn theo [cấu hình chạy](runtime-policy.json). Rà lỗi cú pháp, lỗi khi chạy và lỗi logic có bằng chứng trong ngữ cảnh; phân biệt lỗi đã thấy với lỗi dự đoán sau khi xử lý lỗi chặn. Kiểm tra số bước, nội dung rỗng, đề xuất code và các giới hạn của Level 1–2. Gộp các bước vào `answer` theo thứ tự cấu hình. |
| FR-P04 | Truy xuất tài liệu theo phạm vi, chỉ trích nguồn đã dùng, tiếp tục xử lý khi nguồn tri thức không khả dụng. |
| FR-P05 | Trả envelope thành công bốn trường hoặc lỗi HTTP có cấu trúc. Giới hạn thời gian gọi AI tối đa 20 giây và trả `504` khi hết thời gian để BE nhận được trước deadline 25 giây. |
| FR-P06 | Giữ `request_id` để đối chiếu và chỉ ghi metadata vận hành. Dùng code, log và tài liệu làm dữ liệu tham chiếu trong quá trình phân tích. |

Đối chiếu SRS Module 3 FR-01..03 với FR-P01..02; FR-04 với FR-P04; FR-05..10 với FR-P02..04; FR-11 với FR-P05. Ingest/delete, CRUD tri thức, kho cá nhân và quản lý phiên bản index có thiết kế trong kế hoạch, triển khai sau PoC diagnose.

## Success Criteria

- SC-01 · Ba mẫu từ cùng ca `IndexError` đúng schema. Level 2 trỏ đúng biểu hiện dòng 23 và giải thích điều kiện dòng 22.
- SC-02 · Các ca Level 1–2 không cung cấp lời giải hoàn chỉnh, kể cả khi lịch sử chứa bản sửa.
- SC-03 · Ca có RAG trỏ đúng nguồn được sử dụng; ca RAG lỗi vẫn trả hướng dẫn hữu ích.
- SC-04 · Ca payload sai và ca quá deadline khớp HTTP status và error code trong contract.
- SC-05 · Thu thập độ trễ p50/p95 trên máy demo. Ngưỡng chất lượng và độ trễ được chọn sau baseline. Giới hạn chờ là Extension 30 giây, BE 25 giây, Module 3 đề xuất 23 giây và cuộc gọi AI tối đa 20 giây.
- SC-06 · Cùng một bản triển khai đọc được thay đổi tiêu đề, thứ tự và hướng dẫn từ `runtime-policy.json`. CLI và HTTP trả đủ nội dung các bước cấp đã chọn. Phản hồi thiếu bước hoặc có bước rỗng trả lỗi.

## Clarifications

### Giả định cần đối chiếu với file BE

| Câu hỏi Clarify | Giả định hiện tại |
| --- | --- |
| BE gửi tọa độ và đường dẫn nào? | `line_offset` là dòng đầu snippet 1-based. Chấp nhận `relative_path` tùy chọn. |
| Khi không có bằng chứng, trường nào có thể rỗng? | Mảng mặc định `[]`; lỗi đã chuẩn hóa, log, tọa độ và trace có thể `null`. PoC chấp nhận trace `null`. |
| History dùng dạng nào? | Tối đa năm lượt theo quy ước BE, từ cũ đến mới, mỗi phần tử có vai trò, nội dung và cấp độ nếu có. Xác nhận một lượt gồm bao nhiêu message. |
| Ánh xạ lỗi như thế nào? | Đề xuất `400 INVALID_PAYLOAD`, `502 AI_ENGINE_UNAVAILABLE`, `504 AI_TIMEOUT`. Response public do BE sở hữu. |
| RAG dùng định danh nào? | `GLOBAL` dùng được khi đã có index; chỉ dùng `USER` khi BE xác thực và phát cờ cho phép. Xác nhận xác thực service khi tích hợp. |
