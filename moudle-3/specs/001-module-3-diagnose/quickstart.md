# Chạy thử Module 3

Contract 2 hiện tại nằm ở [OpenAPI](contracts/diagnose.openapi.yaml). Hướng dẫn tích hợp cả Module 2, token nội bộ và Ollama nằm trong [module-2/INTEGRATION.md](../../../module-2/INTEGRATION.md).

## Chạy JSON trực tiếp

Cài dependency, khởi động Ollama và tải model theo [README](../../README.md). Chạy lệnh dưới đây từ `moudle-3` để dùng ca mặc định [`test-data/requests/repon.json`](../../test-data/requests/repon.json).

```powershell
.\.venv\Scripts\python.exe .\main.py
```

Khi Ollama trả kết quả hợp lệ, file mới nằm trong `output/<request_id>.json`. Với Level 2, trường `answer` chứa các bước **Dấu hiệu**, **Nguyên nhân**, **Cách xác nhận** theo [cấu hình quy trình](runtime-policy.json). Có thể chạy `main.py` kèm đường dẫn để thử fixture `IndexError`.

## Kiểm thử API Module 3

1. Chạy setup theo [README](../../README.md), rồi khởi động API từ `moudle-3`.

```powershell
.\.venv\Scripts\python.exe -m uvicorn app.api:app --host 127.0.0.1 --port 8001
```

2. Ở cửa sổ PowerShell thứ hai, cũng tại `moudle-3`, gửi JSON mẫu kèm Bearer token có cùng giá trị với `MODULE3_INTERNAL_TOKEN` trong `.env`.

```powershell
Invoke-RestMethod 'http://127.0.0.1:8001/internal/v1/health'
$body = [System.IO.File]::ReadAllBytes((Resolve-Path -LiteralPath '.\test-data\requests\repon.json').Path)
$token = (Get-Content -LiteralPath '.\.env' | Where-Object { $_ -match '^MODULE3_INTERNAL_TOKEN=' } | Select-Object -First 1) -replace '^MODULE3_INTERNAL_TOKEN=', ''
$headers = @{ Authorization = "Bearer $token" }
$result = Invoke-RestMethod -Method Post -Uri 'http://127.0.0.1:8001/internal/v1/ai/diagnose' -Headers $headers -ContentType 'application/json; charset=utf-8' -Body $body
$result.answer
```

3. Kỳ vọng HTTP 200, tiếng Việt hiển thị đúng dấu, `level` khớp yêu cầu và `suggested_code` là `null` khi yêu cầu Level 2. Dùng `$result | ConvertTo-Json -Depth 5` để xem toàn bộ JSON. Để thử `IndexError`, dùng `test-data/requests/index-error.level-2.json`. Thử cả ba cấp với request ID riêng.
4. Gửi payload sai để kiểm `400 INVALID_PAYLOAD`; thiếu/sai token trả `401`; ngôn ngữ không hỗ trợ trả `422`. Khi Ollama/RAG không sẵn sàng, health thể hiện `degraded`; timeout AI tối đa 22 giây trả `504 LLM_TIMEOUT`. Kiểm thử toàn bộ HTTP integration bằng script trong `module-2/tests/run_real_integration.py`.
