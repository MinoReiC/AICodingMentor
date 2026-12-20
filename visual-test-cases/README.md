# Visual Test Cases

Bộ này có 25 case Python để thử thủ công trong VS Code: 5 lỗi cú pháp,
5 lỗi semantic, 5 lỗi runtime, 5 lỗi logic và 5 lỗi môi trường. Không gồm
Business vì extension chưa có giao diện tải SRS.

## Cách thử

1. Mở repository root trong VS Code và chạy Extension Development Host.
2. Đảm bảo sidebar không hiện `MOCK MODE`; nếu Backend đang dùng mock, kết quả
   không phản ánh AI Engine thật.
3. Mở từng file bên dưới. Extension chỉ lấy file đang mở hoặc đoạn code được
   chọn, không quét cả workspace.
4. Với syntax và semantic, gửi code kèm IDE diagnostics.
5. Với runtime và environment, chạy file, bật gửi Terminal Log và gửi traceback.
6. Với logic, nêu rõ input, kết quả hiện tại và kết quả mong muốn. Nếu không có
   kết quả mong muốn, AI không thể kết luận chắc chắn logic nào là đúng.
7. Thử Level 2 trước, sau đó Level 3; xem code/diff trước khi áp dụng.

Các file syntax cố ý có lỗi nên không chạy được cho đến khi sửa.
Các case environment chỉ truy cập file/thư mục riêng trong thư mục test,
biến môi trường riêng cho test hoặc localhost; không gọi dịch vụ bên ngoài.

## Kết quả mong đợi

| Case | Kỳ vọng |
| --- | --- |
| `syntax\01_missing_colon.py` | Thiếu dấu `:` sau khai báo hàm. |
| `syntax\02_unclosed_parenthesis.py` | Lời gọi hàm chưa đóng ngoặc. |
| `syntax\03_missing_indentation.py` | Thiếu thụt lề cho thân hàm. |
| `syntax\04_assignment_in_condition.py` | Dùng `=` thay vì `==` trong điều kiện. |
| `syntax\05_unclosed_string.py` | Chuỗi ký tự chưa đóng dấu nháy. |
| `semantic\01_undefined_variable.py` | `tax_rate` chưa được khai báo. |
| `semantic\02_undefined_function.py` | `format_currency` chưa được định nghĩa/import. |
| `semantic\03_missing_import.py` | Dùng `json` nhưng chưa import module. |
| `semantic\04_duplicate_function.py` | Hàm `calculate` khai báo trùng; khai báo sau che khai báo trước. |
| `semantic\05_shadowed_name.py` | Biến cục bộ `tax_rate` che biến bên ngoài; kết quả là 100 thay vì 110. |
| `runtime\01_index_error.py` | `IndexError`: truy cập index bằng độ dài danh sách. |
| `runtime\02_zero_division.py` | `ZeroDivisionError`: chia cho 0. |
| `runtime\03_key_error.py` | `KeyError`: key `email` không có trong dictionary. |
| `runtime\04_type_error.py` | `TypeError`: cộng số nguyên với chuỗi. |
| `runtime\05_value_error.py` | `ValueError`: không chuyển được `"twelve"` sang int. |
| `logic\01_skipped_first_item.py` | Tổng 2, 4, 6 ra 10 thay vì 12. |
| `logic\02_wrong_even_check.py` | Đếm số chẵn trong 2, 3, 4 ra 1 thay vì 2. |
| `logic\03_wrong_extreme.py` | Max của danh sách toàn số âm ra 0 thay vì -2. |
| `logic\04_factorial_off_by_one.py` | 5! ra 24 thay vì 120. |
| `logic\05_return_inside_loop.py` | Danh sách số chẵn chỉ có `[2]` thay vì `[2, 4, 6]`. |
| `environment\01_missing_file.py` | `FileNotFoundError` với file test không tồn tại. |
| `environment\02_missing_environment_variable.py` | `KeyError` khi biến môi trường test chưa được đặt. |
| `environment\03_unavailable_local_port.py` | Không kết nối được tới cổng localhost test. |
| `environment\04_database_directory_missing.py` | SQLite không mở được DB vì thư mục riêng chưa tồn tại. |
| `environment\05_missing_optional_package.py` | `ModuleNotFoundError` với package test không tồn tại. |