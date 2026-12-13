# Design Patterns — Strategy và Adapter trong Python

## Strategy

Strategy giúp thay thuật toán tại nơi gọi thông qua một giao diện chung.
Ví dụ, một hàm sắp xếp điểm có thể nhận hàm tính điểm qua tham số thay
vì chứa một nhánh riêng cho từng loại điểm. Trong Python, callable thường
là đủ khi chiến lược chỉ có một thao tác. Dùng `Protocol` khi cần mô tả
nhiều thao tác hoặc quy ước kiểu rõ hơn.

## Adapter

Adapter chuyển lời gọi hoặc dữ liệu giữa hai giao diện. Ví dụ, lớp đọc tài
liệu có thể trả về cùng cấu trúc `Section` cho PDF và DOCX. Adapter PDF ánh
xạ nội dung từng trang sang `Section`, trong khi adapter DOCX ánh xạ nhóm
đoạn theo tiêu đề. Tầng chia chunk chỉ cần làm việc với `Section`.

Kiểm thử theo giao diện chung, ví dụ cả hai adapter đều cung cấp văn bản
và vị trí nguồn nếu định dạng có dữ liệu tương ứng.
