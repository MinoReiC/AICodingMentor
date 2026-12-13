# AICodingMentor Constitution

## Nguyên tắc

### I. Contract giữa các module

Thay đổi đầu vào hoặc đầu ra của Backend và AI Engine phải có đặc tả, schema và tiêu chí nghiệm thu tương ứng. Mỗi trường dùng để điều phối, xác thực hoặc định danh do tầng ứng dụng xác định từ dữ liệu đã kiểm tra.

### II. Gợi ý phù hợp cấp độ

Level 1 giúp người học định vị vấn đề. Level 2 giải thích cơ chế và hướng kiểm tra. Hai cấp này luôn trả `suggested_code: null` và chỉ trích mã gốc trong giới hạn của SRS. Level 3 có thể đề xuất mã sửa nếu có đủ căn cứ, kèm vị trí, lý do và cách kiểm tra.

### III. Chẩn đoán có căn cứ

Phát hiện phải có căn cứ từ phân tích mã, log, diagnostics hoặc tài liệu đã truy xuất. Khi dữ liệu chưa đủ, phản hồi nói rõ giới hạn. Tài liệu RAG, mã nguồn và log là dữ liệu tham khảo. Nguồn xuất hiện trong phản hồi phải khớp với lần truy xuất đã cấp cho yêu cầu.

### IV. Kiểm tra đầu ra tại AI Engine

Phản hồi sinh tự động phải qua kiểm tra schema, cấp độ gợi ý và bằng chứng trước khi được gửi sang Backend. Bộ điều phối tuân thủ giới hạn retry và deadline trong SRS, đồng thời dùng mã lỗi chuẩn khi không thể trả phản hồi hợp lệ.

## Quản lý thay đổi

Khi quy tắc thay đổi, cập nhật đặc tả tính năng, contract và kịch bản kiểm thử trong cùng lượt thay đổi. Đối chiếu các ràng buộc giữa nhóm Extension, Backend và AI Engine với SRS tích hợp.

**Phiên bản** 1.0.0
