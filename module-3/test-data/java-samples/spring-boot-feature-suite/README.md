# Bộ kiểm thử lỗi Spring Boot cho Module 3

Đây là ứng dụng Maven/Spring Boot độc lập, cố ý có lỗi runtime và logic để tạo dữ liệu thật cho các luồng chẩn đoán của Module 3. Ứng dụng này chỉ dành cho test; không dùng exception handler hoặc endpoint mẫu trong production.

## Các tình huống

| Tình huống | Endpoint | Kết quả mong đợi |
| --- | --- | --- |
| Trạng thái đơn `null` | `POST /api/orders/summary` | `NullPointerException`; xem tiếp lỗi logic đếm đơn |
| Sai logic đếm đơn đã trả tiền | `POST /api/orders/summary` | `paidCount` hiện đếm tất cả đơn thay vì chỉ `PAID` |
| Truy cập phần tử ngoài danh sách | `GET /api/test/items/1` | `IndexOutOfBoundsException` |
| Chia cho 0 | `GET /api/test/ratio?successes=1&total=0` | `ArithmeticException` |
| Parse số không hợp lệ | `POST /api/test/amount` | `NumberFormatException` |

## Chạy và tạo log JSON

Cần JDK 17 trở lên và Maven 3.9+. Chạy các lệnh sau trong thư mục này:

```powershell
mvn spring-boot:run "-Dspring-boot.run.arguments=--test-data.capture=true"
```

Khi khởi động, ứng dụng tái hiện các trường hợp trên, ghi stack trace ra console và tạo:

```text
generated/spring-boot-error-logs.json
```

Ứng dụng vẫn chạy ở `http://localhost:8080`. Gửi request thử từ PowerShell:

```powershell
Invoke-RestMethod http://localhost:8080/api/test/health
Invoke-RestMethod -Uri http://localhost:8080/api/test/items/1 `
    -Headers @{ "X-Request-Id" = "3b14235c-6e91-586d-88d3-a53dd9129f69" }
```

Các endpoint lỗi trả HTTP 500 cùng `requestId`, loại lỗi, thông báo và đường dẫn. Cùng mã `requestId` xuất hiện trong server log để đối chiếu.

## Gửi dữ liệu đến Module 3

Các request Contract 2 nằm trong `module-3/test-data/requests/spring-boot-feature-cases.json`. File là manifest có nhiều case, không phải một request đơn để POST trực tiếp. Mở manifest, gửi riêng nội dung `request` của từng case đến:

```text
POST http://127.0.0.1:8001/internal/v1/ai/diagnose
Content-Type: application/json
```

Ba request `spring-boot-nullpointer.level-1.json`, `spring-boot-nullpointer.level-2.json` và `spring-boot-nullpointer.level-3.json` kiểm tra riêng quy tắc từng cấp. Fixture bổ sung kiểm tra lỗi Java khác nhau, dữ liệu trace, diagnostics và lịch sử. Muốn nhận câu trả lời từ Ollama, khởi động model cục bộ theo [`module-3/README.md`](../../../README.md); Spring Boot sample không gọi Ollama.

## Giới hạn phạm vi

Module 3 hiện chỉ nhận code/log/trace rồi yêu cầu Ollama cục bộ tạo hướng dẫn. Nó không chạy hay biên dịch Java, chưa triển khai RAG/ChromaDB, và chưa có API batch. Endpoint `/api/test/*` thuộc ứng dụng giả lập này, không phải endpoint Module 3. Log JSON được tạo từ các tình huống tái hiện khi khởi động, giúp chia sẻ cùng bộ bằng chứng cho người kiểm thử.
