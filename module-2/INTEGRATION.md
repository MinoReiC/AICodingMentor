# Chạy tích hợp Module 2 + Module 3 trên Windows

Module 2 nhận HTTP từ client ở cổng `8000`; Module 3 là AI/RAG Engine ở cổng `8001`; Ollama chạy local ở `11434`. Không cần Gemini API key.

Chạy các lệnh dưới đây từ thư mục gốc của repository, trừ khi có ghi chú khác.

## 1. Chuẩn bị cấu hình

Không ghi đè `.env` đang dùng. Nếu chưa có file, tạo từ mẫu:

```powershell
if (!(Test-Path -LiteralPath '.\module-2\.env')) {
    Copy-Item '.\module-2\.env.example' '.\module-2\.env'
}
if (!(Test-Path -LiteralPath '.\module-3\.env')) {
    Copy-Item '.\module-3\.env.example' '.\module-3\.env'
}
```

Tạo một token nội bộ đủ mạnh và ghi cùng giá trị vào `MODULE3_INTERNAL_TOKEN` của cả hai file `.env`; đặt `MOCK_AI_MODE=false`, `AI_ENGINE_URL=http://127.0.0.1:8001` và `ADMIN_API_KEY` trong `module-2\.env`. Không commit hai file `.env` hoặc chia sẻ token. Chỉ cần `ADMIN_API_KEY` nếu dùng API quản trị knowledge base.

Nếu cần tự tạo token trong PowerShell, các lệnh sau tạo một giá trị ngẫu nhiên mà không in nó ra màn hình:

```powershell
$bytes = New-Object byte[] 32
$rng = [Security.Cryptography.RandomNumberGenerator]::Create()
$rng.GetBytes($bytes)
$MODULE3_INTERNAL_TOKEN = [Convert]::ToBase64String($bytes)
$rng.Dispose()
```

Ghi giá trị biến đó vào hai file `.env` bằng trình soạn thảo cục bộ. Module 3 chỉ nhận request nội bộ có Bearer token khớp; Module 2 từ chối gọi nếu thiếu token.

## 2. Bật Ollama và model trên ổ D

Đặt `OLLAMA_MODELS` về `D:\RAG_AI_MENTOR\ollama_models` trước khi tải model. Nếu Ollama Desktop đã giữ cổng `11434` với model store khác, có thể chạy server project trên cổng `11435` và đặt `OLLAMA_BASE_URL=http://127.0.0.1:11435` trong `module-3\.env`; URL vẫn chỉ được phép loopback. Giữ cửa sổ server riêng mở:

```powershell
$env:OLLAMA_MODELS = 'D:\RAG_AI_MENTOR\ollama_models'
$env:OLLAMA_HOST = '127.0.0.1:11435'
ollama serve
```

Trong cửa sổ khác:

```powershell
ollama pull qwen2.5-coder:3b
ollama list
```

`module-3\.env` cấu hình model `qwen2.5-coder:3b`, URL Ollama local, cache embedding và ChromaDB trên ổ D. Lần đầu khởi động RAG có thể cần tải embedding model; cache được đặt trong `D:\RAG_AI_MENTOR`.

## 3. Cài dependency trên ổ D

Các virtualenv dự kiến đã nằm trong từng module. Nếu chưa có, tạo tại module để không cài vào ổ C:

```powershell
Set-Location '.\module-3'
python -m venv .venv
Set-Location '..\module-2'
python -m venv .venv
Set-Location ..
```

Cài dependency từ hai thư mục tương ứng:

```powershell
Set-Location '.\module-3'
$env:PIP_CACHE_DIR = 'D:\RAG_AI_MENTOR\pip-cache'
.\.venv\Scripts\python.exe -m pip install -r requirements.txt

Set-Location '..\module-2'
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
Set-Location ..
```

## 4. Khởi động hai module

**PowerShell 1 — Module 3**, mở terminal tại repository root:

```powershell
Set-Location '.\module-3'
.\.venv\Scripts\python.exe -m uvicorn app.api:app --host 127.0.0.1 --port 8001 --log-level info
```

Startup nạp seed knowledge vào ChromaDB. RAG có thể ở trạng thái unavailable nếu cache/dependency chưa sẵn sàng; khi đó health trả `degraded` và API chẩn đoán báo rõ tình trạng thay vì giả vờ truy xuất thành công.

**PowerShell 2 — Module 2**, mở terminal tại repository root:

```powershell
Set-Location '.\module-2'
.\.venv\Scripts\python.exe -m uvicorn app.main:app --host 127.0.0.1 --port 8000 --log-level info
```

## 5. Kiểm tra và lưu response JSON

Từ PowerShell thứ ba, mở terminal tại repository root:

```powershell
Set-Location '.\module-2'
.\.venv\Scripts\python.exe tests\run_real_integration.py
```

Script gọi health của cả hai module, gửi ca debug qua Module 2 để xác nhận đường đi đến Ollama/Module 3, rồi lưu đầy đủ HTTP status và response vào:

```text
module-2\output\real-integration-response.json
```

Kiểm tra `module2Health.status` và `module3Health.status`; với PostgreSQL, Ollama/model và RAG đều sẵn sàng, trạng thái dự kiến là `healthy`/`ok`. Nếu Module 2 dùng SQLite fallback hoặc Ollama/RAG chưa sẵn sàng, `degraded` là trạng thái có chủ đích. HTTP status của request chẩn đoán phải là `200` để xác nhận luồng hoàn chỉnh.

## 6. Kiểm thử chức năng độc lập

Module 2 mock:

```powershell
Set-Location '.\module-2'
.\.venv\Scripts\python.exe -m pytest -q
.\.venv\Scripts\python.exe tests\run_integration.py
```

Kết quả mock nằm tại `module-2\output\module-2-responses.json`; nó kiểm tra điều phối/response nhưng không gọi model. Module 3 unit tests:

```powershell
Set-Location '..\module-3'
.\.venv\Scripts\python.exe -m unittest discover -s tests -v
Set-Location ..
```

## Luồng và mã lỗi

```text
Client
  -> Module 2: validate payload / X-Client-Id / UUID request
  -> parse diagnostics + log; cắt code quanh dòng lỗi; đọc history
  -> Contract 2 + Bearer token nội bộ
  -> Module 3: AST + tìm GLOBAL/USER chunks trong ChromaDB
  -> Ollama local: tạo JSON theo Level 1/2/3
  -> Module 3: guardrails, kiểm tra schema/AST đề xuất, references/confidence/validation
  -> Module 2: kiểm tra Contract 2, ownership, response guardrails và lưu session
  -> Client: Contract 1
```

- `400 INVALID_PAYLOAD`: request sai cấu trúc, UUID hoặc thiếu `X-Client-Id`.
- `401/503 INTERNAL_AUTH_*`: Bearer token thiếu/sai hoặc chưa cấu hình.
- `413 PAYLOAD_TOO_LARGE`: request vượt 100 KB.
- `502 AI_INVALID_RESPONSE`: phản hồi AI sai contract/vi phạm guardrails.
- `503 AI_SERVICE_UNAVAILABLE` / `RAG_UNAVAILABLE`: Module 3, Ollama hoặc RAG không sẵn sàng.
- `504 AI_ENGINE_TIMEOUT` / `LLM_TIMEOUT`: vượt ngân sách thời gian xử lý.

AI chỉ phân tích mã/log đã gửi; hệ thống không thực thi code người dùng. `confidence` và `validation` nêu bằng chứng/kiểm tra tĩnh, không thay thế việc chạy test thực tế.

**Giới hạn nguồn đặc tả:** snapshot `Pasted text #1.txt` trong workspace kết thúc ngay sau header `X-Client-Id:` ở Contract 1. Vì vậy, cần bản SRS đầy đủ để xác nhận các điều khoản/tiêu chí nghiệm thu sau phần đó; nội dung này không khẳng định đã đối chiếu được phần bị thiếu.
