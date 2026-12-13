# Architecture Guidelines — Nhập liệu có thể chạy lại

Một tác vụ nhập liệu idempotent cho cùng kết quả logic khi chạy lại trên
cùng đầu vào. Gán ID ổn định cho tài liệu, băm nội dung và phiên bản cấu
hình xử lý, rồi dùng upsert với ID chunk xác định được. Băm theo nội dung
hữu ích khi thời gian sửa file thay đổi nhưng tài liệu giữ nguyên.

Khi cập nhật tài liệu, tạo dữ liệu mới trước khi dọn dữ liệu cũ. Nếu tác vụ
dừng giữa nhiều lần ghi, lần chạy lại cần nhận diện lần ghi còn dang dở
và hoàn tất dọn dẹp. Hợp đồng giữa các tiến trình nên nêu rõ thời điểm
được đọc dữ liệu để tránh phản hồi chứa cả hai phiên bản trong lúc cập nhật.

Lưu nguồn và vị trí cùng nội dung chunk để người dùng kiểm tra lại tài
liệu gốc. Khi thay mô hình embedding, tạo chỉ mục tương ứng cho toàn bộ
kho và tạo vector truy vấn bằng đúng mô hình của chỉ mục đó.
