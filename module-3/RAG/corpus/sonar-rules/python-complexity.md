# Sonar Rules — Độ phức tạp nhận thức trong Python

## S3776 — Hàm có độ phức tạp nhận thức quá cao

Nhiều điều kiện và vòng lặp lồng nhau làm người đọc phải giữ nhiều nhánh
trong đầu cùng lúc. Xem từng nhánh đang kiểm tra đầu vào, tính nghiệp vụ
hay xử lý tác dụng phụ. Có thể dùng guard clause cho trường hợp đầu vào
không hợp lệ và đặt tên hàm theo hành vi nếu một nhóm điều kiện giải quyết
một bài toán riêng.

Khi chỉnh sửa, dùng kiểm thử để giữ nguyên hành vi ở các điều kiện biên và
kiểm tra thứ tự tác dụng phụ. Ngưỡng cảnh báo phụ thuộc cấu hình Quality
Profile của dự án.

[source]: https://github.com/SonarSource/sonar-python/blob/master/python-checks/src/main/resources/org/sonar/l10n/py/rules/python/S3776.html
