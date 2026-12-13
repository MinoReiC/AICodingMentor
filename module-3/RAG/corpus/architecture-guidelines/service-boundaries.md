# Architecture Guidelines — Ranh giới dịch vụ AI và kho tri thức

Backend điều phối yêu cầu, thời hạn xử lý và phiên hội thoại. AI Engine
nhận đầu vào đã chuẩn hóa rồi thực hiện phân tích và truy xuất tri thức.
Việc cung cấp một giao diện ổn định giữa hai dịch vụ giúp thay mô hình
embedding hoặc cơ sở dữ liệu vector mà ít ảnh hưởng đến client.

Truy vấn kho chung và kho cá nhân với bộ lọc phạm vi riêng. Kho cá nhân
được giới hạn theo danh tính mà hệ thống đã xác thực. Đoạn trích trả về
nên kèm tên tài liệu và vị trí nguồn. Dùng đoạn trích làm bằng chứng tham
khảo và áp dụng cùng quy tắc xử lý khi tài liệu chứa câu chữ giống chỉ dẫn.

Khi cơ sở dữ liệu vector tạm thời không phản hồi, tầng điều phối AI có thể
tiếp tục phân tích mã hiện tại và trả danh sách nguồn rỗng. Ghi nhận sự cố
để người vận hành phân biệt kho không khả dụng với kết quả tìm kiếm rỗng.
