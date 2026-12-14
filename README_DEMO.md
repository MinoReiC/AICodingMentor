# Demo Module 3 — AICodingMentor

Hướng dẫn chạy demo trên **Windows PowerShell**, từ tạo môi trường Python đến gửi request trên trình duyệt. Trang test gọi API thật của Module 3, dùng ChromaDB và Ollama chạy ở máy local. JSON trả về được đối chiếu với contract trong Spec Kit.

## 1. Chuẩn bị

- Cài **Python 3.12** và **Ollama cho Windows**. Sau khi cài Ollama, mở PowerShell mới để nạp `PATH`. Nếu dùng terminal tích hợp, mở lại VS Code. [Tải Ollama](https://ollama.com/download/windows)
- Mở PowerShell tại thư mục gốc `AICodingMentor` và kiểm tra:

```powershell
python --version
ollama --version
```

## 2. Cài thư viện và tạo `.env`

```powershell
cd module-3/RAG
python -m venv .venv
.\.venv\Scripts\activate
pip install -r requirements.txt
if (-not (Test-Path .env)) { Copy-Item .env.example .env }
```

Điền các biến sau vào `module-3/RAG/.env`. Với demo riêng trên trình duyệt, dùng token tự tạo. Nếu demo có Backend, dùng cùng token với Backend.

```dotenv
RAG_INTERNAL_TOKEN=THAY_BANG_TOKEN_CUA_EM
LLM_PROVIDER=ollama
OLLAMA_BASE_URL=http://127.0.0.1:11434
LLM_MODEL=qwen2.5-coder:3b
RAG_OFFLINE=1
```

Nếu cần tạo một token mới, lấy kết quả của lệnh sau rồi điền vào `RAG_INTERNAL_TOKEN` trong `.env`.

```powershell
.\.venv\Scripts\python.exe -c "import secrets; print(secrets.token_urlsafe(32))"
```

## 3. Chạy Ollama và tải mô hình

Trước tiên kiểm tra Ollama đang chạy hay chưa:

```powershell
Invoke-RestMethod http://127.0.0.1:11434/api/version
ollama ls
```

- Nếu lệnh đầu trả về `version`, Ollama đã chạy trên cổng `11434`. Dùng tiến trình hiện tại và chuyển sang bước kiểm tra mô hình.
- Nếu API chưa phản hồi và cổng đang trống, khởi động Ollama trong **terminal 1** rồi giữ terminal này mở:

```powershell
$env:OLLAMA_NO_CLOUD = '1'
ollama serve
```

Nếu cần áp dụng `OLLAMA_NO_CLOUD=1` cho Ollama đang chạy, hãy dừng **đúng tiến trình Ollama** trước. Chọn **Quit** ở biểu tượng Ollama trong khay hệ thống hoặc bấm **Ctrl+C** ở terminal đã chạy `ollama serve`. Sau đó chạy lại hai lệnh trên. Đặt biến trong terminal mới chỉ áp dụng cho tiến trình được khởi động từ terminal đó.

Trong **terminal 2**, chạy `ollama ls`. Nếu chưa có mô hình dùng cho demo, tải và kiểm tra lại:

```powershell
ollama pull qwen2.5-coder:3b
ollama ls
```

Giá trị `LLM_MODEL` trong `.env` phải khớp tên ở cột `NAME` của `ollama ls`, gồm cả tag như `:3b`.

## 4. Nạp kho RAG và mở trang test

Mở thử [trang test Module 3](http://127.0.0.1:8001/test-ui/) trước. Nếu trang mở được, dùng API đang chạy và chuyển sang bước 5.

Trong **terminal 2**, chuyển đến `AICodingMentor/module-3/RAG` nếu chưa ở đó. Chạy lần lượt:

```powershell
.\.venv\Scripts\python.exe -m knowledge_rag seed --device cpu
$env:RAG_TEST_UI = '1'
.\.venv\Scripts\python.exe -m uvicorn knowledge_rag.api:create_app --factory --host 127.0.0.1 --port 8001
```

Lần seed đầu cần mạng để tải mô hình embedding nếu cache chưa có. Seed đưa tài liệu từ `corpus/` vào ChromaDB tại `.chroma/`. Khi bật trang test, API nạp trước embedding nếu đã có thư mục ChromaDB. Chờ thấy Uvicorn chạy ở cổng `8001` rồi mở trình duyệt.

Khi log seed báo `failed=0`, lượt nạp đã thành công. `unchanged=9` cho biết chín tài liệu hiện có được giữ lại. Nếu cần chạy seed lại sau khi mô hình embedding đã nằm trong cache, dùng `.\.venv\Scripts\python.exe -m knowledge_rag seed --device cpu --offline`.

## 5. Gửi request demo

1. Mở [trang test Module 3](http://127.0.0.1:8001/test-ui/).
2. Nhập giá trị `RAG_INTERNAL_TOKEN` từ `.env`. Giữ JSON mẫu `IndexError` với `hint_level: "Level 3"` và bấm **Gửi request**.
3. Đọc khung **Response**. Đây là JSON Backend nhận từ `POST /internal/v1/ai/diagnose`, gồm `answer`, `suggested_code`, `findings`, `target_range`, `required_context`, `analysis_limitations`, `references`, `validation` và `error`. Bấm **Sao chép JSON** để lưu lại kết quả.
4. Bấm **Nạp JSON mẫu** để tạo request mới, đổi `hint_level` thành `"Level 2"`, sau đó gửi lại. Khi API trả `200`, kiểm tra `suggested_code` là `null` và `validation.status` là `"passed"`.

| Chỉ báo trên trang  | Cách đọc                                                                                                                                                        |
| ------------------- | --------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| **HTTP / Ollama**   | `200` và thời gian xử lý nghĩa là API đã sinh và kiểm duyệt được phản hồi.                                                                                      |
| **RAG**             | Số chunk vào prompt lớn hơn 0 cho biết truy xuất đã tham gia lượt chạy. `references: []` có thể xuất hiện khi mô hình dùng AST–Log và không viện dẫn chunk nào. |
| **Schema Spec Kit** | **Khớp JSON Schema** nghĩa là phản hồi thành công phù hợp Contract 2.                                                                                           |
| **Guardrail**       | **Đạt** cùng số retry cho biết kết quả kiểm duyệt. `0 retry` nghĩa là đạt ngay lần sinh đầu.                                                                    |

## Nếu demo gặp lỗi

Nếu `ollama serve` báo cổng `11434` đang được sử dụng, chạy lại lệnh kiểm tra phiên bản ở bước 3. Nếu API phản hồi, có thể dùng Ollama đang chạy. Nếu API chưa phản hồi, kiểm tra cột PID của dòng `LISTENING` trước khi quyết định có cần dừng tiến trình nào:

```powershell
netstat -ano -p tcp | Select-String '127.0.0.1:11434'
```

Nếu Uvicorn báo `WinError 10048` ở cổng `8001`, mở thử [trang test](http://127.0.0.1:8001/test-ui/) để xác nhận Module 3 đang phục vụ trên cổng đó. Nếu cần nạp cấu hình mới, dừng phiên Uvicorn hiện tại rồi mới chạy lại lệnh ở bước 4. Cổng `11434` thuộc Ollama, còn cổng `8001` thuộc API Module 3.

| Dấu hiệu                           | Cách xử lý                                                                                        |
| ---------------------------------- | ------------------------------------------------------------------------------------------------- |
| PowerShell báo không nhận `ollama` | Cài Ollama, sau đó mở lại PowerShell hoặc VS Code để nạp `PATH`.                                  |
| `/test-ui/` trả `404`              | Khởi động lại Uvicorn trong terminal đã đặt `$env:RAG_TEST_UI = '1'`.                             |
| `401`                              | Nhập đúng token từ `.env`. Nếu vừa sửa token, khởi động lại Module 3.                             |
| RAG lỗi hoặc có 0 chunk            | Chạy lại lệnh seed và thử JSON mẫu. Nếu vừa tải embedding, khởi động lại API để nạp cache.        |
| `503 LLM_UNAVAILABLE`              | Kiểm tra terminal Ollama đang chạy, rồi dùng `ollama ls` để đối chiếu `LLM_MODEL`.                |
| `504 LLM_TIMEOUT`                  | Gửi lại sau khi Ollama nạp mô hình. Deadline của mỗi request là 22 giây.                          |
| `502 GUARDRAIL_VIOLATION`          | Đầu ra vẫn chưa qua kiểm duyệt sau số lần retry cho phép. Thử lại bằng JSON mẫu để cô lập vấn đề. |

Dừng demo bằng `Ctrl+C` trong terminal chạy Uvicorn và Ollama. Xem thêm [README kỹ thuật](module-3/RAG/README.md) và [JSON Schema Contract 2](module-3/specs/001-ai-output-guardrails/contracts/ai-success-response.schema.json).
