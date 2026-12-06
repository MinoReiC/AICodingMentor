# Module 3

## 1. Clone và setup

Chạy trong PowerShell với Git và Python 3.12.

```powershell
git clone https://github.com/NT-khai/HKDN.git
cd HKDN\moudle-3
python -m venv .venv
.\.venv\Scripts\Activate.ps1
powershell -NoProfile -ExecutionPolicy Bypass -File .\setup.ps1
```

Nếu PowerShell chặn kích hoạt, chạy `Set-ExecutionPolicy -Scope Process -ExecutionPolicy Bypass` rồi chạy lại dòng `Activate.ps1`.

## 2. Cấu hình Gemini

Tạo key trong [Google AI Studio](https://aistudio.google.com/api-keys) rồi điền vào dòng `GEMINI_API_KEY=` trong `.env`.

```powershell
if (!(Test-Path -LiteralPath .\.env)) { Copy-Item .\.env.example .\.env }
notepad .\.env
```

## 3. Chạy `main.py` → lưu JSON vào `output/`

Từ `moudle-3`, chạy ca mặc định bằng `.\.venv\Scripts\python.exe .\main.py` hoặc chọn một JSON trong [`test-data/requests/`](test-data/requests/).

```powershell
$inputFile = ".\test-data\requests\type-and-logic-errors.level-3.json"
$outputFile = .\.venv\Scripts\python.exe .\main.py $inputFile

if ($LASTEXITCODE -eq 0) {
    $outputFile
    $result = Get-Content -LiteralPath $outputFile -Raw -Encoding UTF8 | ConvertFrom-Json
    $result.answer
    $result.suggested_code
}
```

Kết quả nằm trong `output/<request_id>.json`. Mở lại file này để xem kết quả đã lưu.

## 4. Gửi HTTP → lưu JSON vào `output/`

**PowerShell 1** · Từ `moudle-3`, bật API và giữ cửa sổ mở.

```powershell
.\.venv\Scripts\python.exe -m uvicorn app.api:app --host 127.0.0.1 --port 8001 --log-level info
```

**PowerShell 2** · Từ `moudle-3`, gửi JSON mẫu và lưu phản hồi thành `output/<request_id>.json`.

Nếu người dùng chỉ gửi log, Backend gửi `message: ""` và đưa log vào `terminal_log`. [Các trường cần gửi và ví dụ Prisma](doc/MODULE_3_AI_RAG.md#tạo-request-từ-log)

```powershell
$inputFile = ".\test-data\requests\async-order-mapping.level-2.json"
$body = [System.IO.File]::ReadAllBytes((Resolve-Path -LiteralPath $inputFile).Path)

try {
    $result = Invoke-RestMethod `
        -Uri "http://127.0.0.1:8001/internal/v1/ai/diagnose" `
        -Method Post `
        -ContentType "application/json; charset=utf-8" `
        -Body $body `
        -ErrorAction Stop

    $requestId = (Get-Content -LiteralPath $inputFile -Raw -Encoding UTF8 | ConvertFrom-Json).request_id
    $outputDir = (New-Item -ItemType Directory -Path .\output -Force).FullName
    $outputFile = Join-Path $outputDir "$requestId.json"
    [System.IO.File]::WriteAllText($outputFile, ($result | ConvertTo-Json -Depth 10))

    $outputFile
    $result.answer
    $result.suggested_code
} catch {
    if ($_.ErrorDetails.Message) {
        $_.ErrorDetails.Message
    } else {
        throw
    }
}
```

Ca `asyncio` dùng Level 2 nên `suggested_code` là `null`. Để thử bản sửa ở Level 3, dùng `".\test-data\requests\type-and-logic-errors.level-3.json"`.

Cả hai cách dùng cùng tên file theo `request_id`. Nếu chạy lại cùng ca, lần thành công mới nhất sẽ ghi đè file cũ.

## 5. Test bằng log được sao chép

Từ `moudle-3`, sao chép log bằng `Ctrl+C` rồi chạy khối PowerShell dưới đây. `Get-Clipboard` đọc nội dung được sao chép gần nhất. Nếu cần sao chép khối lệnh trước, lưu khối đó vào file `.ps1`, rồi sao chép log và chạy file.

```powershell
$OutputEncoding = [System.Text.UTF8Encoding]::new($false)
$inputFile = Get-Clipboard -Raw | .\.venv\Scripts\python.exe .\prepare_request.py
if ($LASTEXITCODE -eq 0) {
    $outputFile = .\.venv\Scripts\python.exe .\main.py $inputFile

    if ($LASTEXITCODE -eq 0) {
        $outputFile
        $result = Get-Content -LiteralPath $outputFile -Raw -Encoding UTF8 | ConvertFrom-Json
        $result.answer
        $result.suggested_code
    }
}
```

Nếu có câu hỏi, thêm `--message "Vì sao xảy ra lỗi này?"` vào cuối lệnh gọi `prepare_request.py`. Nếu log nằm trong file, chạy `.\.venv\Scripts\python.exe .\prepare_request.py .\error.log`.

JSON đầu vào nằm ở `output/requests/<request_id>.json`. Script giữ log trong `terminal_log`, dùng `message: ""` khi bỏ qua câu hỏi và mặc định Level 3. Dùng `--hint-level "Level 2"` nếu chỉ cần giải thích.

Kết quả Gemini nằm ở `output/<request_id>.json`. Nếu muốn test HTTP, dùng `$inputFile` vừa tạo trong mục 4. Kiểm tra và che token, mật khẩu hoặc chuỗi kết nối trước khi sao chép log.

## 6. Đọc kết quả và log lỗi Gemini

- **Kết quả** · Mở file JSON vừa in ra. Trường `answer` chứa hướng dẫn, `suggested_code` chứa bản sửa nếu có.
- **`main.py`** · Xem dòng `Lỗi:` trong PowerShell nếu chạy thất bại.
- **HTTP** · Xem mã trạng thái trong cửa sổ Uvicorn. Đọc nội dung lỗi bằng `$Error[0].ErrorDetails.Message` trong cửa sổ gửi request.
- **`400`** · Kiểm tra JSON đầu vào. **`502`** · Đọc thông báo để kiểm tra key, model, quota hoặc phản hồi Gemini. **`504`** · Gemini phản hồi quá thời gian chờ.
