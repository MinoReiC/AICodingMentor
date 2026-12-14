# Checklist rà Contract 2

Đối chiếu OpenAPI và code Module 2 hiện có. Tệp SRS snapshot có trong workspace kết thúc giữa Contract 1 nên không thể xác nhận toàn bộ điều khoản còn lại.

- [x] CHK101 · Đặc tả đề cập kiểu request, UUID, enum cấp độ và điều kiện có code hoặc câu hỏi.
- [x] CHK102 · Có quy ước tọa độ, trường thay thế khi thiếu và cách xử lý file hoặc dòng mâu thuẫn.
- [x] CHK103 · Có response thành công, lỗi HTTP, điều kiện dùng nguồn và giới hạn timeout.
- [x] CHK104 · Đã định nghĩa nguyên tắc hạ cấp, phạm vi tài liệu cá nhân và fallback khi RAG lỗi.
- [x] CHK105 · Đối chiếu schema hiện tại của Module 2 cho `file_context`, diagnostics, history, trường nullable, `execution_trace` và UUID v4.
- [x] CHK106 · Thống nhất trong code hiện tại: Contract 2 nội bộ dùng Bearer token; response có references/confidence/validation; Module 3 deadline 22 giây, Module 2 timeout 25 giây; mapping lỗi được ghi trong OpenAPI và hướng dẫn tích hợp.

CHK105–106 chỉ xác nhận contract triển khai giữa hai module trong workspace; không thay thế xác nhận với phần SRS snapshot bị thiếu.
