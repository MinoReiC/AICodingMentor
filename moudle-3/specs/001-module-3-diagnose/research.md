# Quyết định thiết kế và giả định tích hợp

| Quyết định | Lý do | Khi nào xem lại |
| --- | --- | --- |
| Giữ Contract 2 REST đồng bộ, thêm đường dẫn snippet tùy chọn | Đối chiếu đúng file mà không thêm callback. BE hiện chờ response trên cùng request. | Kiểm file BE thật và các ca traceback chứa đường dẫn tuyệt đối. |
| Chọn Python AST theo ngôn ngữ cho PoC | Đủ để trích cấu trúc vòng lặp và kiểm chứng ca off-by-one. Snippet bị cắt cần dùng log và diagnostics. | Sau khi đo độ bao phủ của các ca Python đầu tiên. |
| Một API call LLM thông thường, output có cấu trúc | Giảm khâu điều phối và dễ truy vết bằng chứng. | Nếu baseline trên máy demo cho thấy chất lượng hoặc thời gian không đạt. |
| ChromaDB ở adapter riêng, seed tri thức chung trước | Bám sát SRS và có thể test suy giảm khi retrieval lỗi. | Khi triển khai ingest và tri thức cá nhân. |
| Giới hạn 23 giây cho Module 3 trong PoC | Có khoảng đệm trước deadline 25 giây ở BE. Giới hạn Ollama 20 giây hoặc phần ngân sách còn lại, tùy mốc nào tới trước. | Khi đo p95 trên CPU/GPU demo và kiểm tra thời gian BE chuyển đổi response. |

Các giá trị trên là lựa chọn thiết kế cho fixture. Giữ đường dẫn, trường nullable, hình dạng lịch sử và envelope lỗi trong danh sách cần xác nhận ở [spec.md](spec.md#clarifications).

Nguồn nội bộ: [SRS BE §4.2](../../doc/SRS_Backend_Orchestrator_Module2_Nhom3.3_v4.0.docx) và [SRS AI & RAG](../../doc/SRS_AI-Powered_RAG_Engine_for_Guided_Code_Debugging_and_Error_Explanation.docx).
