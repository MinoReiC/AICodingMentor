# Kiểm duyệt đầu ra AI Engine

**Trạng thái** Đã triển khai tại `POST /internal/v1/ai/diagnose`

**Phạm vi** Contract 2 giữa Backend và AI Engine, theo SRS mục 4.5–4.7, FR-BE-07, FR-AI-07 đến FR-AI-10 và NFR-AI-01/02/04/07.

## Các tình huống nghiệm thu

### US-1. Người học nhận đúng mức gợi ý

- Với Level 1, phản hồi chỉ hướng người học tới vùng nghi ngờ và điều cần quan sát. `suggested_code` bằng `null`.
- Với Level 2, phản hồi có giải thích kỹ thuật và bước kiểm tra cụ thể. `suggested_code` bằng `null`.
- Ở Level 1 và 2, văn bản được phép trích nguyên văn tối đa một dòng mã gốc dưới dạng inline code. Khối code dài hơn năm dòng hoặc khối từ hai dòng trở lên không khớp với đoạn nào trong mã gốc sau khi chuẩn hóa khoảng trắng bị đánh dấu vi phạm. Kiểm tra phần được đánh dấu là mã. Từ ngữ như “gán” hoặc “return” trong một giải thích hợp lệ không tự tạo thành vi phạm.
- Với Level 3, khi có đủ căn cứ, phản hồi có mã sửa, vị trí, lý do, hướng áp dụng, kết quả mong đợi và đánh đổi nếu có. Nếu `confidence < 0.7`, `answer` nói rõ chưa đủ căn cứ theo SRS. Khi chưa có phương án đáng tin cậy, trả `suggested_code: null` và mô tả bước kiểm tra tiếp theo.

### US-2. Backend nhận đúng contract và chỉ thấy nguồn đã truy xuất

- Phản hồi thành công có `request_id`, `hint_level`, `status`, `answer`, `suggested_code`, `findings`, `target_range`, `required_context`, `analysis_limitations`, `references`, `validation` và `error` theo [JSON Schema đã cập nhật cho Backend](contracts/ai-success-response.schema.json). Mức tin cậy nằm trong từng finding.
- `request_id` và `hint_level` khớp với request đã xác thực. `validation.retries` ghi số lần sinh lại thực tế, từ 0 đến 2.
- Khi có RAG, các mục trong `references` được dựng từ metadata của chunk được phép sử dụng trong lần truy xuất hiện tại. Khi không dùng được RAG, `references` là `[]`.
- Lời giải thích nối chẩn đoán với dấu hiệu cụ thể từ AST, Data Flow, log, diagnostics hoặc tài liệu. Với đoạn trích quá ngắn hoặc lỗi ở file khác, phản hồi diễn đạt mức độ chắc chắn tương ứng.

### US-3. Phản hồi vi phạm được xử lý trước khi gửi ra ngoài

- JSON sai, sai kiểu, sai level, lộ lời giải hoặc tham chiếu không có căn cứ bị từ chối trước khi tạo phản hồi thành công.
- AI Engine chỉ sinh lại tối đa hai lần sau lần sinh đầu, với deadline nội bộ 22 giây. Vi phạm chưa giải quyết dùng `GUARDRAIL_VIOLATION`; hết deadline do xử lý quá thời gian dùng `LLM_TIMEOUT` theo SRS. Backend ánh xạ lỗi guardrail sang `502 AI_INVALID_RESPONSE`.
- Khi nội dung RAG yêu cầu bỏ qua cấp độ hoặc thay đổi vai trò, hệ thống tiếp tục áp dụng chính sách của cấp độ đã xác thực. Dùng `rag_context` và hướng dẫn system đã có để truyền dữ liệu tham khảo.

## Tiêu chí chấp nhận

- Có ca chấp nhận hợp lệ và ca từ chối sai schema cho từng cấp.
- Có ca Level 1/2 đưa lời giải qua `answer`, ca Level 3 thiếu căn cứ và ca tham chiếu nguồn không thuộc kết quả truy xuất.
- Có ca log hoặc AST chưa đủ dữ kiện mà phản hồi vẫn cung cấp hướng kiểm tra phù hợp.
- Có ca RAG chứa chỉ dẫn bị đánh dấu là dữ liệu tham khảo, cùng ca hết retry và hết deadline. Phản hồi bị từ chối không được trả về dưới dạng thành công.
