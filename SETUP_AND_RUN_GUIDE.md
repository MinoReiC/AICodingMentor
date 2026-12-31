# Hướng Dẫn Cài Đặt, Cấu Hình, Chạy & Kiểm Thử Dự Án (`AI Coding Mentor`)

Tài liệu này dành cho **người mới clone mã nguồn từ GitHub về máy khác** để cài đặt, cấu hình `.env`, lưu trữ model/cache trên ổ `D:` (tránh đầy ổ `C:`), chạy toàn bộ **3 Module + PostgreSQL + ChromaDB + Ollama/Cloud LLM**, và kiểm thử đầy đủ từng phần.

> Xem thêm:
> - Hướng dẫn sử dụng chi tiết 12 nhóm tính năng trên giao diện Extension: [USER_GUIDE.md](USER_GUIDE.md)
> - Bộ dữ liệu & kịch bản kiểm thử toàn bộ tính năng Extension: [extension-test-samples/TEST_CHECKLIST_ALL_FEATURES.md](extension-test-samples/TEST_CHECKLIST_ALL_FEATURES.md)

---

## 1. Kiến trúc cổng & Thành phần cần chạy

| Thành phần | Thư mục / Container | Cổng mặc định | Vai trò chính |
| --- | --- | --- | --- |
| **Module 1** | `module-1/` (VS Code Extension Host) | — | Giao diện Chat, Context Bar, Shell Integration bắt lỗi Terminal, Upload Tài liệu cá nhân RAG, Direct Apply / Diff View |
| **Module 2** | `module-2/` (`mentor_backend`) | `8000` | API Gateway, kiểm tra payload (`SELECTION` <= 300 dòng, `ACTIVE_FILE` <= 2000 dòng, payload <= 512 KB), che secret `[REDACTED]`, Precheck chế độ Tài liệu cá nhân (`USER_DOCS_REQUIRED`), điều phối & lưu lịch sử |
| **Module 3** | `moudle-3/` (`mentor_ai_engine`) | `8001` | Phân tích AST (Tree-sitter), Vector RAG (ChromaDB + MiniLM), Guardrails 3 cấp độ sư phạm, gọi Ollama / Cloud LLM |
| **PostgreSQL** | `postgres:16-alpine` (`mentor_postgres`) | `5434` (host) → `5432` (container) | Lưu `debug_sessions`, `debug_messages`, `knowledge_sources`, `user_documents` (`module-2/db/init.sql`) |
| **LLM Provider** | Ollama (`11434` mặc định / `11435` riêng) **hoặc** Cloud API (HTTPS) | `11434` (Docker default) | Sinh câu trả lời chuẩn JSON theo Level 1 / 2 / 3 |

---

## 2. Yêu cầu phần mềm & Khuyến nghị lưu trữ ổ `D:`

### 2.1. Phần mềm bắt buộc

1. **Git** để clone mã nguồn.
2. **Node.js LTS** (khuyến nghị `>= 20`, dự án kiểm chứng tốt trên `v24.x`).
3. **Python 3.12** (khuyến nghị `3.12.x` nếu chạy/test cục bộ ngoài Docker; container Module 2 dùng `python:3.11-slim`, Module 3 dùng `python:3.12-slim`).
4. **VS Code** bản mới (để nhấn `F5` chạy **Extension Development Host** và sử dụng **Terminal Shell Integration**).
5. **Docker Desktop** (khuyến nghị nhất để dựng trọn `postgres` + `ai-engine` + `backend` bằng 1 lệnh).

### 2.2. Phần AI Model — Chọn 1 trong 3 chế độ

- **Lựa chọn A — Ollama chạy cục bộ (mặc định, miễn phí, không cần API key)**:
  - Cài [Ollama cho Windows](https://ollama.com/download).
  - Bắt buộc đặt biến lưu model sang ổ `D:` trước khi `pull` model để không chiếm ~2 GB+ của ổ `C:`.
  - Model mặc định: `qwen2.5-coder:3b`.
- **Lựa chọn B — Cloud LLM / GPU Server (OpenAI-compatible API, không cần chạy Ollama nặng máy)**:
  - Dùng được với **Groq, OpenAI, DeepSeek, Together AI, OpenRouter, hoặc GPU server vLLM/Ollama từ xa**.
  - Chuẩn bị sẵn `LLM_BASE_URL`, `LLM_MODEL`, `LLM_API_KEY`.
- **Lựa chọn C — Mock Mode (chỉ test giao diện Extension nhanh, không cần Ollama/Docker)**:
  - Trong VS Code Settings bật `aiCodingMentor.useMockMode = true` (hoặc chạy `MOCK_AI_MODE=true` ở Module 2).

### 2.3. Tạo thư mục dữ liệu & cache trên ổ `D:` (Khuyến nghị)

Tạo sẵn các thư mục sau trên ổ `D:` để Docker volume, HuggingFace embedding model (`all-MiniLM-L6-v2`), Ollama models, `pip` cache và `npm` cache **không đổ vào ổ `C:`**:

```powershell
New-Item -ItemType Directory -Force -Path `
  'D:\RAG_AI_MENTOR\ollama_models', `
  'D:\RAG_AI_MENTOR\hf_cache', `
  'D:\RAG_AI_MENTOR\chroma_db', `
  'D:\RAG_AI_MENTOR\pip-cache', `
  'D:\RAG_AI_MENTOR\npm-cache' | Out-Null
```

> **Lưu ý cho máy CHỈ CÓ ổ `C:` (không có ổ `D:`)**:
> 1. Trong [docker-compose.yml](docker-compose.yml), `hf_cache` mặc định đã dùng named volume chuẩn (`hf_cache:/data/hf_cache`) nên chạy được ngay trên cả Windows không có ổ `D:`, Linux và macOS mà không cần sửa file.
> 2. Chỉ cần điều chỉnh `OLLAMA_MODELS`, `PIP_CACHE_DIR`, `npm_config_cache` và đường dẫn trong `moudle-3\.env` (`CHROMA_PATH`, `HF_HOME`, `SENTENCE_TRANSFORMERS_HOME`) sang thư mục phù hợp trên máy bạn nếu chạy trực tiếp bằng `.venv`.

---

## 3. Clone mã nguồn & Cấu hình `.env` (Bước bắt buộc)

Vì bảo mật, các file `.env` được liệt kê trong [.gitignore](.gitignore) và [moudle-3/.gitignore](moudle-3/.gitignore) nên **không có sẵn khi clone repo về**. Nếu bỏ qua bước này, `docker compose up` hoặc Backend sẽ báo lỗi ngay khi khởi động (`config.py` chặn khởi động nếu `MOCK_AI_MODE=false` mà `MODULE3_INTERNAL_TOKEN` rỗng).

### 3.1. Clone repo và chuyển đúng nhánh

```powershell
git clone https://github.com/MinoReiC/AICodingMentor.git D:\HKDN_MAIN
cd D:\HKDN_MAIN
git checkout feature/complete-extension-integration
```

### 3.2. Tạo `.env` từ file mẫu

Chạy trong PowerShell tại `D:\HKDN_MAIN`:

```powershell
if (!(Test-Path -LiteralPath 'module-2\.env')) {
    Copy-Item 'module-2\.env.example' 'module-2\.env'
}
if (!(Test-Path -LiteralPath 'moudle-3\.env')) {
    Copy-Item 'moudle-3\.env.example' 'moudle-3\.env'
}
```

### 3.3. Tạo `MODULE3_INTERNAL_TOKEN` và đồng bộ giữa Module 2 & Module 3

Tạo một token ngẫu nhiên đủ mạnh (PowerShell không in token ra log màn hình):

```powershell
$bytes = New-Object byte[] 32
$rng = [Security.Cryptography.RandomNumberGenerator]::Create()
$rng.GetBytes($bytes)
[Convert]::ToBase64String($bytes)
$rng.Dispose()
```

Copy chuỗi vừa sinh ra và điền **GIỐNG HỆT NHAU** vào trường `MODULE3_INTERNAL_TOKEN=` trong **CẢ HAI FILE**:
- `D:\HKDN_MAIN\module-2\.env`
- `D:\HKDN_MAIN\moudle-3\.env`

*(Nếu muốn gọi các endpoint quản trị knowledge base, đặt thêm giá trị bất kỳ cho `ADMIN_API_KEY=` trong `module-2\.env`.)*

### 3.4. Chi tiết cấu hình từng file `.env` theo kịch bản sử dụng

#### A. Cấu hình `D:\HKDN_MAIN\module-2\.env`

| Biến môi trường | Chạy Docker Compose | Chạy `.venv` trực tiếp trên máy | Ghi chú |
| --- | --- | --- | --- |
| `MOCK_AI_MODE` | `false` | `false` | Đổi `true` chỉ khi test Backend mock không gọi AI Engine |
| `MODULE3_INTERNAL_TOKEN` | `<token giống Module 3>` | `<token giống Module 3>` | **Bắt buộc** khác rỗng khi `MOCK_AI_MODE=false` |
| `DATABASE_URL` | *(Docker Compose tự ghi đè sang `postgres:5432`)* | `postgresql://postgres:password123@127.0.0.1:5434/coding_mentor` | Khi chạy `.venv`, kết nối PostgreSQL qua cổng host `5434` |
| `AI_ENGINE_URL` | *(Docker Compose tự ghi đè sang `http://ai-engine:8001`)* | `http://127.0.0.1:8001` | URL tới Module 3 |
| `AI_TIMEOUT_SECONDS` | `25` | `25` | Có thể tăng lên `35` nếu máy CPU chậm |
| `ENABLE_HISTORY_STORAGE` | `true` | `true` | Bật lưu lịch sử session vào PostgreSQL |
| `ADMIN_API_KEY` | `<tùy chọn>` | `<tùy chọn>` | Token bảo vệ API quản trị tài liệu global |

#### B. Cấu hình `D:\HKDN_MAIN\moudle-3\.env`

**Kịch bản 1 — Dùng Ollama chạy cục bộ (mặc định):**
```ini
LLM_PROVIDER=ollama
OLLAMA_BASE_URL=http://127.0.0.1:11435
OLLAMA_MODEL=qwen2.5-coder:3b
ALLOW_REMOTE_OLLAMA=false
AI_TIMEOUT_SECONDS=22
MODULE3_INTERNAL_TOKEN=<giống module-2/.env>
CHROMA_PATH=D:\RAG_AI_MENTOR\chroma_db
HF_HOME=D:\RAG_AI_MENTOR\hf_cache
SENTENCE_TRANSFORMERS_HOME=D:\RAG_AI_MENTOR\hf_cache\sentence-transformers
EMBEDDING_MODEL=sentence-transformers/all-MiniLM-L6-v2
RAG_TOP_K=4
```

**Kịch bản 2 — Dùng Cloud LLM (Groq / OpenAI / DeepSeek / GPU Server):**
Sửa phần đầu trong `moudle-3\.env`:
```ini
LLM_PROVIDER=openai_compatible
LLM_BASE_URL=https://api.groq.com/openai/v1
LLM_MODEL=qwen-2.5-coder-32b
LLM_API_KEY=<API_KEY_CUA_BAN>
AI_TIMEOUT_SECONDS=22
MODULE3_INTERNAL_TOKEN=<giống module-2/.env>
```
*(Nếu dùng Remote Ollama trên GPU Server thay vì API OpenAI-compatible, đặt `LLM_PROVIDER=ollama`, `ALLOW_REMOTE_OLLAMA=true`, `OLLAMA_BASE_URL=https://your-gpu-server:11434`, `OLLAMA_MODEL=qwen2.5-coder:7b`.)*

> **QUAN TRỌNG KHI DÙNG DOCKER COMPOSE VỚI CLOUD LLM**:
> Trong [docker-compose.yml](docker-compose.yml), mục `environment:` sử dụng cú pháp nội suy `${LLM_PROVIDER:-ollama}`, `${LLM_API_KEY:-}`... Giá trị mặc định này đọc từ **shell hoặc file `D:\HKDN_MAIN\.env` ở thư mục gốc repo**, ưu tiên cao hơn `env_file: ./moudle-3/.env`.
> Vì vậy, nếu bạn chọn **Cloud LLM** và chạy bằng **`docker compose up`**, hãy tạo thêm file `D:\HKDN_MAIN\.env` ở gốc repo chứa:
> ```ini
> LLM_PROVIDER=openai_compatible
> LLM_BASE_URL=https://api.groq.com/openai/v1
> LLM_MODEL=qwen-2.5-coder-32b
> LLM_API_KEY=<API_KEY_CUA_BAN>
> ```
> *(Nhờ file `.env` ở gốc repo này, Docker Compose mới truyền đúng Cloud LLM vào container `mentor_ai_engine`.)*

---

## 4. Hướng dẫn khởi chạy từng phần

### Cách 1 (Khuyến nghị): Chạy toàn hệ thống bằng Docker Compose + Extension Development Host

#### Bước 1: Khởi chạy Ollama trên ổ `D:` (bỏ qua nếu dùng Cloud LLM)

- **Cách chuẩn (`11434`, mặc định của `docker-compose.yml`)**: Nếu trên máy bạn chưa bật Ollama Desktop, đặt `OLLAMA_MODELS=D:\RAG_AI_MENTOR\ollama_models` và chạy `ollama serve` (nghe ở `127.0.0.1:11434`).
- **Cách tách cổng riêng (`11435`)**: Nếu Ollama Desktop đang chiếm cổng `11434` với thư mục model khác, chạy riêng Ollama dự án trên cổng `11435` và ghi thêm `OLLAMA_BASE_URL=http://host.docker.internal:11435` vào file `D:\HKDN_MAIN\.env` (file `.env` ở gốc repo đã được `.gitignore` bỏ qua).

Mở một cửa sổ PowerShell riêng và **giữ mở** trong suốt quá trình dùng:

```powershell
$env:OLLAMA_MODELS = 'D:\RAG_AI_MENTOR\ollama_models'
# Nếu dùng cổng mặc định 11434 thì bỏ dòng OLLAMA_HOST bên dưới
$env:OLLAMA_HOST = '127.0.0.1:11435'
ollama serve
```

> Nếu thấy lỗi `bind: Only one usage of each socket address`, nghĩa là đã có tiến trình Ollama giữ sẵn cổng đó — không cần mở thêm `ollama serve`.

Ở một cửa sổ PowerShell khác, kéo model về `D:\RAG_AI_MENTOR\ollama_models` (chỉ cần làm lần đầu):

```powershell
$env:OLLAMA_MODELS = 'D:\RAG_AI_MENTOR\ollama_models'
$env:OLLAMA_HOST = '127.0.0.1:11435' # bỏ nếu dùng cổng 11434
ollama pull qwen2.5-coder:3b
ollama list
```

#### Bước 2: Dựng PostgreSQL + Module 3 (AI/RAG) + Module 2 (Backend) bằng Docker

Mở **Docker Desktop** và chờ tới khi báo `Engine running`. Sau đó chạy tại `D:\HKDN_MAIN`:

```powershell
cd D:\HKDN_MAIN
docker compose up -d --build --wait
docker compose ps
```

Kiểm tra nhanh Health của toàn bộ stack:

```powershell
Invoke-RestMethod http://127.0.0.1:8000/api/v1/health | ConvertTo-Json -Depth 4
```

Kết quả đạt chuẩn phải có:
- `"status": "healthy"`
- `"postgres": "up"`
- `"ai_engine": "up"`
- `"llm_status": "up"`
- `"rag_status": "ready"`

*(Lần đầu build & khởi động có thể mất vài phút để container `ai-engine` tải embedding model `all-MiniLM-L6-v2` vào Docker volume `hf_cache`. Từ lần thứ 2 trở đi, container dùng lại cache nên khởi động rất nhanh.)*

#### Bước 3: Cài đặt & Chạy Module 1 (VS Code Extension)

Đặt cache npm về ổ `D:` rồi cài dependencies và build Extension:

```powershell
cd D:\HKDN_MAIN\module-1
$env:npm_config_cache = 'D:\RAG_AI_MENTOR\npm-cache'
npm ci
npm run build
```

Mở **VS Code** với thư mục gốc `D:\HKDN_MAIN`:

```powershell
code D:\HKDN_MAIN
```

Trong VS Code:
1. Nhấn **`F5`** để mở cửa sổ **Extension Development Host** (mặc định chạy cấu hình `Run AI Coding Mentor Extension (Clean - No Other Extensions)` cho Debug Console sạch sẽ; nếu muốn test tính năng đọc dấu gạch đỏ `IDE Diagnostics` từ Pylance/Java/ESLint, mở tab **Run and Debug (`Ctrl+Shift+D`)** và chọn `Run AI Coding Mentor Extension (With All Extensions)`).
2. Trong cửa sổ **Extension Development Host** mới mở, chọn **`File → Open Folder...`** → mở **`D:\HKDN_MAIN\extension-test-samples`** (hoặc thư mục dự án bạn muốn debug).
3. Bấm biểu tượng **AI Coding Mentor** ở thanh trái (Activity Bar).
4. Quan sát badge góc trên trái:
   - Phải hiện chấm xanh **`Sẵn sàng`** (lúc mới khởi động sẽ hiện ngắn **`Đang kết nối...`** rồi tự kiểm tra `/api/v1/health`).
   - Nếu thấy **`● MOCK MODE`** (do User Settings cũ trên máy), ngay dưới Header có thanh thông báo với nút **`Kết nối Backend thật`** (hoặc bấm thẳng vào badge **`● MOCK MODE`** để mở hộp thoại Modal → chọn **`Kết nối Backend thật`**). Extension tự tắt Mock Mode ở cả User & Workspace Settings và chuyển ngay sang **`Sẵn sàng`**.

---

### Cách 2 (Tùy chọn cho Developer): Chạy trực tiếp từng Module bằng `.venv` (không đóng gói Backend/AI vào Docker)

Dùng cách này nếu bạn muốn sửa trực tiếp code Python của Module 2 hoặc Module 3 với `--reload`:

1. **Chỉ chạy PostgreSQL trong Docker** (cổng host `5434`):
   ```powershell
   cd D:\HKDN_MAIN
   docker compose up -d postgres
   ```
2. **Đảm bảo `module-2\.env` trỏ đúng cổng localhost**:
   ```ini
   DATABASE_URL=postgresql://postgres:password123@127.0.0.1:5434/coding_mentor
   AI_ENGINE_URL=http://127.0.0.1:8001
   MOCK_AI_MODE=false
   MODULE3_INTERNAL_TOKEN=<giống moudle-3/.env>
   ```
3. **Tạo `.venv` và cài gói cho Module 3 & Module 2** (chỉ làm lần đầu, dùng cache pip trên ổ `D:`):
   ```powershell
   $env:PIP_CACHE_DIR = 'D:\RAG_AI_MENTOR\pip-cache'

   cd D:\HKDN_MAIN\moudle-3
   python -m venv .venv
   .\.venv\Scripts\python.exe -m pip install -r requirements.txt

   cd D:\HKDN_MAIN\module-2
   python -m venv .venv
   .\.venv\Scripts\python.exe -m pip install -r requirements.txt
   ```
4. **Mở 3 terminal song song theo thứ tự**:
   - **Terminal 1 (Ollama :11435)**: chạy `ollama serve` như Cách 1.
   - **Terminal 2 (Module 3 AI Engine :8001)**:
     ```powershell
     cd D:\HKDN_MAIN\moudle-3
     .\.venv\Scripts\python.exe -m uvicorn app.api:app --host 127.0.0.1 --port 8001 --log-level info
     ```
   - **Terminal 3 (Module 2 Backend :8000)**:
     ```powershell
     cd D:\HKDN_MAIN\module-2
     .\.venv\Scripts\python.exe -m uvicorn app.main:app --host 127.0.0.1 --port 8000 --log-level info
     ```
5. Chạy **Module 1** bằng `F5` tương tự Bước 3 của Cách 1.

---

## 5. Hướng dẫn kiểm thử toàn bộ dự án (Automated + Manual)

### 5.1. Kiểm thử Unit & Build của từng Module

```powershell
# 1. Module 1 (Extension: TypeScript check, build & unit tests)
cd D:\HKDN_MAIN\module-1
npm run typecheck
npm run build
npm test

# 2. Module 2 (Backend unit tests với pytest)
cd D:\HKDN_MAIN\module-2
.\.venv\Scripts\python.exe -m pytest -q

# 3. Module 3 (AI/RAG/Security/Static analysis unit tests & RAG precision@5)
cd D:\HKDN_MAIN\moudle-3
.\.venv\Scripts\python.exe -m unittest discover -s tests -v
.\.venv\Scripts\python.exe tests\eval_rag_quality.py
```

*(Lưu ý: Nếu chạy pytest/unittest bằng `.venv` khi bạn mới chỉ dùng Docker, cần chạy bước tạo `.venv` ở Mục 4 — Cách 2 trước.)*

### 5.2. Kiểm thử tích hợp thật xuyên suốt 3 Module (Khi hệ thống đang chạy)

```powershell
# 1. Kiểm thử bộ dữ liệu mẫu offline (12/12 checks)
cd D:\HKDN_MAIN\extension-test-samples
python verify_samples.py

# 2. Kiểm thử live mọi API thật của Extension qua Backend + AI Engine + PostgreSQL (8/8 checks)
cd D:\HKDN_MAIN\extension-test-samples
node run_all_features_smoke.mjs

# 3. Kiểm thử Live E2E của Module 1 API Client
cd D:\HKDN_MAIN\module-1
npm run test:live

# 4. Kiểm thử tích hợp Module 2 -> Module 3 -> Ollama và bộ nghiệm thu SRS §8.2 & §8.4
cd D:\HKDN_MAIN\module-2
.\.venv\Scripts\python.exe tests\run_real_integration.py
.\.venv\Scripts\python.exe tests\run_srs_acceptance.py
```

### 5.3. Kiểm thử thủ công 100% tính năng trên giao diện VS Code

Mở `D:\HKDN_MAIN\extension-test-samples` trong Extension Development Host (`F5`) và làm lần lượt **18 kịch bản** trong [extension-test-samples/TEST_CHECKLIST_ALL_FEATURES.md](extension-test-samples/TEST_CHECKLIST_ALL_FEATURES.md), bao gồm:
- Status Badge (`Sẵn sàng` / `● MOCK MODE` / `Backend Offline`) & thoát Mock Mode 1-click.
- Context Bar (`SELECTION` / `ACTIVE_FILE`) & menu chuột phải `Ask AI Coding Mentor`.
- Chuỗi sửa lỗi nối tiếp Level 1 → Level 2 → Level 3 (`Quick Escalation`).
- `Direct Apply` vs `Diff View` khi `document_version` thay đổi.
- Tự tách Terminal Log trong 1 ô chat & che secret `[REDACTED]`.
- Terminal Shell Integration tự bắt lệnh lỗi (`exit code != 0`) và lọc mã ANSI.
- Phân tích lỗi AST (`syntax_valid = false`) & lỗi logic thuần (`LOGIC_OR_MANUAL`).
- Upload & quản lý Tài liệu cá nhân RAG (`.md`, `.txt`, `.pdf`, `.docx`), kiểm tra chặn trước `400 USER_DOCS_REQUIRED`, chế độ `Theo Tài liệu` vs `Code thường`.
- Chặn payload vượt `2000 dòng` với `ACTIVE_FILE`, vượt `300 dòng` với `SELECTION` và vượt `512 KB` (`413 PAYLOAD_TOO_LARGE`); file dài hơn 300 dòng được AI engine nén thành lược đồ file + các cửa sổ trọng tâm thay vì gửi toàn bộ code.
- Đa ngôn ngữ MVP (Python, Java, C++, JavaScript/JSX alias) & từ chối Ruby (`400 UNSUPPORTED_LANGUAGE`).
- Prompt Injection guardrail, Hủy request (`AbortController`), Lịch sử PostgreSQL & `X-Client-Id`.

---

## 6. Xử lý các lỗi thường gặp khi mới clone về

| Triệu chứng / Lỗi | Nguyên nhân | Cách khắc phục |
| --- | --- | --- |
| Extension hiện **`● MOCK MODE`** dù Backend đang chạy | User Settings cũ trên VS Code đang đặt `aiCodingMentor.useMockMode = true` | Bấm nút **`Kết nối Backend thật`** trên thanh thông báo ngay dưới Header hoặc bấm badge **`● MOCK MODE`** để mở Modal → chọn **`Kết nối Backend thật`** |
| Backend không khởi động, báo thiếu `MODULE3_INTERNAL_TOKEN` | Chưa tạo `.env` hoặc quên điền token khi `MOCK_AI_MODE=false` | Tạo `.env` từ `.env.example` và điền **cùng token** vào cả `module-2/.env` và `moudle-3/.env` |
| Lỗi `503 INTERNAL_AUTH_FAILED` hoặc `401` nội bộ | `MODULE3_INTERNAL_TOKEN` ở Module 2 và Module 3 không khớp nhau | Kiểm tra lại giá trị ở cả hai file `.env` và `docker compose restart backend ai-engine` |
| Embedding / RAG tải lâu ở lần chạy đầu | Container `ai-engine` đang tải model `all-MiniLM-L6-v2` vào Docker volume `hf_cache` | Chờ `docker compose ps` chuyển `healthy`; từ lần sau volume `hf_cache` giữ sẵn cache nên khởi động nhanh |
| `ai-engine` không kết nối được Ollama trong Docker | `OLLAMA_BASE_URL` sai hoặc chưa bật `ollama serve` | Kiểm tra Ollama đang chạy (cổng `11434` mặc định hoặc `11435` nếu chạy riêng); trong Docker `OLLAMA_BASE_URL` phải dùng `host.docker.internal` (đặt trong `D:\HKDN_MAIN\.env` nếu cần đổi cổng `11435`) |
| Chạy Cloud LLM qua Docker Compose nhưng vẫn báo tìm Ollama | Đặt biến Cloud LLM trong `moudle-3/.env` nhưng chưa đặt ở `D:\HKDN_MAIN\.env` | Ghi thêm `LLM_PROVIDER`, `LLM_BASE_URL`, `LLM_MODEL`, `LLM_API_KEY` vào `D:\HKDN_MAIN\.env` ở gốc repo |
| `bind: Only one usage of each socket address` khi chạy `ollama serve` | Đã có instance Ollama giữ sẵn cổng `11435` (hoặc `11434`) | Kiểm tra `Invoke-RestMethod http://127.0.0.1:11435/api/tags` — nếu trả danh sách model là đã chạy sẵn rồi |
| Request đầu tiên báo `504 Gateway Timeout` | Ollama mới nạp model `qwen2.5-coder:3b` lần đầu (cold start) | Thử gửi lại sau vài giây hoặc tăng `AI_TIMEOUT_SECONDS` |
| Không thấy thanh `Terminal lỗi (exit ...)` tự hiện | Terminal chưa bật VS Code Shell Integration | Dùng PowerShell/Bash mặc định trong Terminal của VS Code và đảm bảo Shell Integration được bật (`terminal.integrated.shellIntegration.enabled = true`) |

---

## 7. Lưu ý khi đóng gói `.vsix` để phát hành cho người dùng cuối

Khi hoàn thiện mọi thay đổi và muốn chia sẻ file `.vsix` cho người dùng cuối cài thẳng vào VS Code **mà không cần tự chạy Docker/Ollama trên máy họ**:
1. Triển khai Backend (Module 2) + AI Engine (Module 3) + PostgreSQL lên Server/Cloud có HTTPS.
2. Cập nhật `aiCodingMentor.backendBaseUrl.default` trong [module-1/package.json](module-1/package.json) từ `http://localhost:8000` sang URL server thực (ví dụ `https://api.yourdomain.com`).
3. Build và đóng gói trên ổ `D:` để không làm đầy ổ `C:`:
   ```powershell
   cd D:\HKDN_MAIN\module-1
   $env:npm_config_cache = 'D:\RAG_AI_MENTOR\npm-cache'
   npm run build
   npm run package
   ```
   File đầu ra sẽ nằm tại `D:\HKDN_MAIN\module-1\ai-coding-mentor.vsix`.
