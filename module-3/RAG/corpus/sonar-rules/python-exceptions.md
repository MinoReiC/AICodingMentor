# Sonar Rules — Xử lý ngoại lệ trong Python

## S5754 — Phát sinh lại SystemExit

`sys.exit()` phát sinh `SystemExit`. Nếu chương trình bắt ngoại lệ này để
ghi log hoặc dọn tài nguyên, dùng `raise` trong nhánh xử lý để quá trình
thoát vẫn tiếp tục với mã thoát ban đầu. Có thể dùng `finally` để dọn tài
nguyên khi cùng một thao tác dọn cũng cần chạy lúc chương trình thành công.

`except:` và `except BaseException:` có thể chặn `SystemExit` ngoài ý muốn.
Bắt kiểu lỗi mà chương trình biết cách xử lý, chẳng hạn `ValueError` khi
chuyển một chuỗi thành số. Khi kiểm thử CLI, kiểm tra cả mã thoát và thông
báo khi nhập tham số không hợp lệ.

[source]: https://community.sonarsource.com/t/python-analysis-helps-to-correctly-deal-with-exceptions/21441
