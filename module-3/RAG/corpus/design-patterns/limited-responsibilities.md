# Design Patterns — Phân tách xử lý dữ liệu và I/O

Giữ phần tính toán có đầu vào và đầu ra rõ ràng. Ví dụ, hàm chuẩn hóa tên
file nhận một chuỗi rồi trả về chuỗi, còn việc duyệt thư mục nằm ở tầng gọi.
Khi có lỗi, người đọc traceback có thể xác định lỗi do quy tắc chuẩn hóa
hay do file bị thiếu hoặc thiếu quyền truy cập.

Dependency injection trong Python có thể thực hiện bằng tham số hàm.
Ví dụ, truyền đối tượng lưu trữ vào hàm nhập liệu, để bản chạy thực tế
dùng ChromaDB và ca kiểm thử lỗi dùng một đối tượng mô phỏng lần ghi thất
bại. Giao diện có thể đơn giản như phương thức `upsert`.

Mỗi lớp nên gom các thao tác thay đổi vì cùng một lý do. Nếu thay một
định dạng file đòi sửa cả mã truy vấn, xem lại cấu trúc dữ liệu chung mà
tầng trích xuất đang truyền sang tầng lưu trữ.
