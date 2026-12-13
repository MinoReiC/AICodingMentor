# Python — Đọc traceback và tái hiện lỗi

Đọc loại ngoại lệ và thông báo ở cuối traceback. Xem các frame ngay phía trên
để tìm dòng thuộc mã của mình và xác định dữ liệu nào đi vào dòng đó.
Traceback cho biết lỗi phát sinh ở đâu. Giá trị sai có thể đã xuất hiện ở bước
đọc dữ liệu, chuyển kiểu hoặc tính toán trước đó.

- `TypeError` thường liên quan đến kiểu đối tượng hoặc chữ ký gọi hàm.
- `ValueError` thường báo một giá trị không phù hợp dù kiểu đầu vào được chấp nhận.
- `AttributeError` khi truy cập thuộc tính trên `None` có thể bắt nguồn từ
  một nhánh quên trả kết quả hoặc một phép tra cứu trả về `None`.

Tạo đầu vào nhỏ nhất vẫn gây lỗi, viết một ca kiểm thử cho hành vi mong đợi,
rồi sửa nguyên nhân. Dùng debugger hoặc log các biến liên quan để kiểm tra giả
thuyết. Với lỗi chỉ xuất hiện ở một máy, ghi thêm phiên bản Python, phiên bản
thư viện và lệnh chạy để người khác tái hiện.

[source]: https://docs.python.org/3/tutorial/errors.html
