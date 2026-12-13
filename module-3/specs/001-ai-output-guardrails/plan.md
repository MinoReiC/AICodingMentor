# Kế hoạch tích hợp bộ kiểm duyệt đầu ra

1. **Dùng lại bằng chứng hiện có.** Nhận kết quả AST–Log từ `code_analysis.analyzer.analyze()` và chunk từ `knowledge_rag.retrieval.retrieve()`. Đưa tài liệu RAG qua `render_context()` với hướng dẫn system hiện có; chỉ cấp cho bước sinh các nguồn và bằng chứng thuộc request hiện tại.
2. **Sinh ứng viên có cấu trúc.** Gửi chính sách tương ứng với cấp độ đã xác thực vào system prompt. Yêu cầu mô hình sinh JSON với nội dung câu trả lời, mã đề xuất, mức tin cậy và ID nguồn mà ngữ cảnh đã cấp. Có thể dùng chế độ structured output nếu adapter hỗ trợ. Giữ request ID, level, trạng thái và bộ đếm retry ở tầng điều phối.
3. **Kiểm tra tại runtime.** Parse và validate ứng viên bằng Pydantic. Kiểm tra riêng mức độ lộ mã trong `answer`, sự phù hợp với cấp độ, ID nguồn và mức độ chắc chắn. Dựng `references` từ metadata thực tế. Dựng response Contract 2 rồi kiểm tra kiểu và các hằng số của contract trước khi trả Backend. Kiểm tra văn bản tự do dựa trên bằng chứng và các ca kiểm thử sư phạm; JSON Schema kiểm tra được hình dạng và kiểu dữ liệu.
4. **Áp dụng deadline và retry.** Dùng đồng hồ monotonic cho deadline của cả yêu cầu. Truyền ngân sách còn lại cho lần gọi mô hình; chỉ retry nếu còn thời gian. Khi không đạt, trả lỗi theo SRS và chỉ log mã vi phạm không kèm đầu vào thô.
5. **Kiểm thử trước khi nối Extension.** Dùng adapter LLM giả lập để kiểm thử đủ ba cấp, sai kiểu, lộ mã, nguồn sai, retry và timeout. Sau đó thử mô hình chạy thực tế với cùng bộ tình huống sư phạm và prompt injection gián tiếp.

Schema trong thư mục `contracts/` mô tả **response thành công** giữa AI Engine và Backend. Mã lỗi và hình dạng response thất bại theo SRS mục 4.5–4.7. Endpoint `/internal/v1/analyze-code` hiện trả chẩn đoán AST–Log để dùng làm đầu vào cho luồng sinh.

Endpoint `/internal/v1/diagnose` tiếp nhận cùng request và dùng Ollama cục bộ để phân loại lỗi, xác định nguyên nhân và trả `findings[]` đã kiểm tra bằng chứng. Kết quả này là đầu vào cho bước sinh `answer` và `suggested_code` theo cấp độ. [Hướng dẫn runtime](../../RAG/README.md#chẩn-đoán-nguyên-nhân-với-ollama)
