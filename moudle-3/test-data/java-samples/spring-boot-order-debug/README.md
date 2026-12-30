# Tình huống gỡ lỗi Spring Boot: tổng hợp đơn hàng

Fixture này dùng để kiểm thử Module 3 với mã nguồn Java/Spring trên nhánh `main`. Mã có chủ đích chứa hai lỗi để thử cả ba cấp hướng dẫn.

## Mẫu làm gì?

`OrderSummaryController.java` mô phỏng REST controller tại `POST /api/orders/summary`. Endpoint nhận danh sách đơn hàng và cần trả về số đơn đã thanh toán cùng tổng tiền.

Với dữ liệu trace trong các request mẫu:

| Trạng thái | Số tiền | Có tính không? |
| --- | ---: | --- |
| `null` | 120 | Không |
| `PENDING` | 80 | Không |
| `PAID` | 30 | Có |

Kết quả mong đợi sau khi sửa cả hai lỗi: `paidCount = 1`, `paidTotal = 30`.

## Các lỗi có chủ đích

1. `order.status().equals(OrderStatus.PAID)` gây `NullPointerException` khi trạng thái của đơn là `null`. Parsed error và trace đánh dấu đây là lỗi chặn đầu tiên tại dòng 18.
2. Câu lệnh return dùng `orders.size()` thay cho `paidCount`. Đây là lỗi logic riêng, chỉ thấy được sau khi sửa lỗi đầu tiên: với ba đơn mẫu, kết quả trả về là 3 thay vì 1.

Request Level 2 và Level 3 yêu cầu AI xem xét cả kết quả mong đợi, không chỉ exception đầu tiên. Điều này khớp với runtime policy tại `specs/001-module-3-diagnose/runtime-policy.json`.

## Các request mẫu

Các file sau là request Contract 2 hoàn chỉnh, có mã Java trong `code_snippet`:

- `test-data/requests/spring-boot-nullpointer.level-1.json`: chỉ gợi ý.
- `test-data/requests/spring-boot-nullpointer.level-2.json`: giải thích nguyên nhân và kiểm tra lỗi logic tiếp theo, không đưa code sửa.
- `test-data/requests/spring-boot-nullpointer.level-3.json`: yêu cầu sửa toàn bộ và nêu kết quả mong đợi.

Đây là payload mẫu, không tự động lấy dữ liệu từ Backend đang chạy. Để thử với dữ liệu thật, Backend cần gửi request JSON của nó đến API AI.

## Cấu hình và chạy Module 3 trên Windows

Chạy lệnh từ `D:\HKDN_MAIN\moudle-3`. Setup giữ Python, môi trường ảo và các package trong checkout trên ổ D:

```powershell
if (!(Test-Path -LiteralPath .\.env)) { Copy-Item .\.env.example .\.env }
notepad .\.env
```

Khởi động Ollama cục bộ và tải model theo hướng dẫn tại [`moudle-3/README.md`](../../../README.md). Không cần API key. Cài Python 3.12 và dependency bằng bootstrap của repo:

```powershell
powershell -NoProfile -ExecutionPolicy Bypass -File .\setup.ps1
```

Chạy cả ba cấp qua CLI. Mỗi lần chạy in ra đường dẫn kết quả trong `moudle-3\output\<request_id>.json`:

```powershell
$cases = @(
    ".\test-data\requests\spring-boot-nullpointer.level-1.json",
    ".\test-data\requests\spring-boot-nullpointer.level-2.json",
    ".\test-data\requests\spring-boot-nullpointer.level-3.json"
)
foreach ($case in $cases) {
    .\.venv\Scripts\python.exe .\main.py $case
    if ($LASTEXITCODE -ne 0) { throw "Thất bại: $case" }
}
```

Mở file được in ra để kiểm tra:

- Level 1: chỉ có hướng dẫn; `suggested_code` là `null`.
- Level 2: giải thích và hướng dẫn kiểm chứng; `suggested_code` là `null`.
- Level 3: giải thích và có thể đưa bản sửa trong `suggested_code`.

## Gửi request qua HTTP

**Cửa sổ PowerShell 1** · Chạy từ `moudle-3`, khởi động API và giữ cửa sổ mở:

```powershell
.\.venv\Scripts\python.exe -m uvicorn app.api:app --host 127.0.0.1 --port 8001 --log-level info
```

**Cửa sổ PowerShell 2** · Gửi từng JSON đến API và lưu phản hồi trong `output`:

```powershell
Set-Location D:\HKDN_MAIN\moudle-3
$cases = @(
    ".\test-data\requests\spring-boot-nullpointer.level-1.json",
    ".\test-data\requests\spring-boot-nullpointer.level-2.json",
    ".\test-data\requests\spring-boot-nullpointer.level-3.json"
)
$outputDir = New-Item -ItemType Directory -Path .\output -Force
foreach ($case in $cases) {
    $payload = Get-Content -LiteralPath $case -Raw -Encoding UTF8
    $request = $payload | ConvertFrom-Json
    $response = Invoke-RestMethod `
        -Uri "http://127.0.0.1:8001/internal/v1/ai/diagnose" `
        -Method Post `
        -ContentType "application/json; charset=utf-8" `
        -Body ([System.IO.File]::ReadAllBytes((Resolve-Path -LiteralPath $case).Path)) `
        -ErrorAction Stop
    $outputFile = Join-Path $outputDir "$($request.request_id).json"
    [System.IO.File]::WriteAllText($outputFile, ($response | ConvertTo-Json -Depth 10))
    Write-Host "Đã lưu $outputFile"
    Write-Host $response.answer
    Write-Host "Code đề xuất: $($response.suggested_code)"
}
```

API nhận request tại `/internal/v1/ai/diagnose`; endpoint kiểm tra tình trạng là `/internal/v1/health`. Nếu request lỗi, xem log ở cửa sổ Uvicorn.

## Giới hạn quan trọng của nhánh `main`

- Module 3 gửi mã Java và ngữ cảnh đã cung cấp đến Ollama cục bộ; nó không biên dịch hay chạy mã Java. Trace và `parsed_error` trong các fixture được điền sẵn. Khi tích hợp thật, runtime của client/Backend phải cung cấp chúng.
- Trường `language` được gửi cho AI nhưng hiện chưa có bộ phân tích AST dành riêng cho Java.
- `app/diagnosis.py` hiện trả `references=[]`; nhánh này chưa triển khai truy xuất ChromaDB/RAG dù tên dự án có nhắc đến RAG.
- Runtime policy cho phép đề xuất code ở Level 3. Nó không kiểm tra riêng xem message có yêu cầu sửa hay không.
- `suggested_code` là bản đề xuất; không được tự áp dụng vào file và không tự chạy test sau khi đề xuất.
- Thư mục này chứa một snippet Java/Spring để gửi đi chẩn đoán, không phải dự án Maven Spring Boot độc lập.
- Dự án chạy lỗi Spring Boot có thể chạy độc lập nằm trong `test-data/java-samples/spring-boot-feature-suite/`.
