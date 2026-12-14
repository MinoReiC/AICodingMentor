# PoC Module 3 — Hướng dẫn gỡ lỗi bằng Ollama cục bộ

**Mục tiêu.** Kiểm chứng Module 3 có thể nhận JSON lỗi theo cấu trúc Backend, phân tích bằng model Ollama cục bộ và trả hướng dẫn theo cấp gợi ý.

## Luồng demo

```text
JSON mẫu Backend → main.py hoặc HTTP → Module 3 → Ollama trên máy local → JSON hướng dẫn
```

Module 3 đọc quy tắc từ `runtime-policy.json` trong đặc tả Spec Kit. Level 1 gợi mở để người học tự tìm lỗi. Level 2 giải thích nguyên nhân và cách xác nhận. Level 3 có thể đề xuất bản sửa và cách kiểm chứng.

## Hành vi cần kiểm tra

Với [ca thống kê đơn hàng ở Level 3](../test-data/requests/type-and-logic-errors.level-3.json), model cần nhận ra hai vấn đề có bằng chứng trong cùng một request:

- `TypeError` ở dòng 34 do cộng chuỗi `amount` vào biến số nguyên `total`.
- Hàm đếm tất cả đơn hàng, dù yêu cầu chỉ đếm đơn có trạng thái `paid`.

Một hướng sửa hợp lệ là chuyển `amount` sang số nguyên và chỉ tăng biến đếm với đơn `paid`. Với dữ liệu mẫu, kết quả mong đợi sau khi sửa là `total = 150` và `paid_count = 2`. Kết quả model có thể khác cách diễn đạt; cần kiểm tra mã đề xuất trước khi áp dụng.

## Chạy lại

Từ thư mục `module-3`, sau khi cài và tải model theo [README](../README.md):

```powershell
.\.venv\Scripts\python.exe .\main.py .\test-data\requests\type-and-logic-errors.level-3.json
```

`main.py` lưu JSON vào `output/<request_id>.json`. Để demo qua HTTP, gửi cùng file đến `POST /internal/v1/ai/diagnose` theo [README](../README.md). Kết quả chạy trên xác nhận luồng PoC riêng của Module 3. Việc kết nối Backend và Extension cần kiểm thử riêng.
