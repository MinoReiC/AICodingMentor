# Architecture IDE local

## Chạy trên Windows

Mở PowerShell tại `architecture-ide` với Git và Python 3.12.

```powershell
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
.\.venv\Scripts\python.exe .\app.py
```

Mở [http://127.0.0.1:8765](http://127.0.0.1:8765). Dán đường dẫn tuyệt đối tới thư mục cần review rồi bấm **Mở và quét dự án**. Để demo với Module 3, lấy đường dẫn bằng lệnh sau.

```powershell
(Resolve-Path -LiteralPath ..\moudle-3).Path
```

## Sử dụng

1. Chọn tệp ở cột trái hoặc trên sơ đồ. Mũi tên chỉ từ tệp phụ thuộc sang tệp được dùng. Màu xanh là import, màu tím là gọi hàm. Kéo sơ đồ để di chuyển và cuộn để thu phóng.
2. Xem mã nguồn ở khung bên dưới. Xem vòng phụ thuộc import hoặc các tệp có nhiều kết nối ở cột **Đề xuất kiến trúc**.
3. Bấm **Tải JSON** để lưu danh sách tệp, các cạnh có tên hàm hoặc import kèm dòng nếu có, và đề xuất cải thiện. Sau khi sửa code trong editor của em, bấm **Mở và quét dự án** lần nữa.

## Phạm vi quét

- CodeGraphContext lập chỉ mục **Python, JavaScript và TypeScript** vào Kùzu nhúng. IDE dùng lại kết quả quét gần nhất nếu mã nguồn và thư mục giống nhau.
- IDE đọc bản sao trong `.state/`, bỏ qua đường dẫn ẩn, dependency và build, áp dụng `.gitignore` cùng `.cgcignore` ở gốc dự án. Giới hạn mỗi lần quét là 1.200 tệp, 25 MiB tổng, tối đa 512 KiB mỗi tệp. Sơ đồ hiển thị tối đa 60 tệp một lúc. Danh sách và báo cáo chứa toàn bộ tệp đã lập chỉ mục.
- Đề xuất được tạo từ đồ thị. Vòng import và số liên kết là tín hiệu để review. Các quan hệ động hoặc cuộc gọi qua mạng cần đối chiếu thêm với cấu hình và log.
- IDE chỉ đọc mã nguồn và chạy tại loopback. Cài dependency hoặc khởi tạo parser lần đầu có thể cần mạng. Ứng dụng chạy riêng với Module 3 và không cần API key.
- Khi quét lỗi, xem terminal hoặc `.state/scans/<scan_id>/index.log`.

[CodeGraphContext](https://github.com/CodeGraphContext/CodeGraphContext)
