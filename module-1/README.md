# AI Coding Mentor — VS Code Extension (Module 1 Client)

VS Code Extension đóng vai trò giao diện tương tác (**Client — Module 1**) cho hệ thống **"AI Coding Mentor for Guided Debugging and Error Explanation"**. Extension thu thập ngữ cảnh mã nguồn từ editor hiện tại (code đang chọn hoặc toàn bộ file, cùng lỗi mức `Error` từ IDE Diagnostics) và giao tiếp với Backend Orchestrator qua REST API (hoặc chạy độc lập bằng **Mock Mode**).

> Extension **không** tích hợp trực tiếp LLM, Vector DB hay lưu LLM API Key.

## Cấu trúc thư mục

```text
├── .vscode/
│   ├── launch.json                  # Cấu hình nhấn F5 mở Extension Development Host
│   └── tasks.json                   # Build task cho esbuild
├── resources/
│   └── mentor-icon.svg              # Icon trên Activity Bar
├── src/
│   ├── extension.ts                 # Entry point, đăng ký WebviewProvider & commands
│   ├── types/
│   │   └── contract.ts              # TypeScript interfaces cho Contract 1
│   ├── services/
│   │   ├── contextCollector.ts      # Thu thập active editor (SELECTION / FULL_FILE) & Error diagnostics
│   │   ├── apiClient.ts             # REST client (timeout 30s) + chuyển đổi Mock/Real Backend
│   │   └── mockMentorService.ts     # Dịch vụ giả lập phản hồi 3 cấp độ (~800ms delay)
│   └── providers/
│       └── MentorSidebarProvider.ts # Quản lý Webview HTML/CSS/JS & message passing
├── tests/
│   └── services.test.mjs            # Unit tests cho MockMentorService & MentorApiClient
├── esbuild.js                       # Bundler config
├── package.json
└── tsconfig.json
```

## Cài đặt & Chạy thử với F5 (Mock Mode mặc định)

1. Mở thư mục dự án trong VS Code (`d:\poc`).
2. Cài đặt dependencies và build thử:
   ```bash
   npm install
   npm run compile
   ```
3. Nhấn phím **`F5`** trong VS Code để khởi chạy **Extension Development Host**.
4. Trên cửa sổ Extension Development Host vừa mở:
   - Nhìn vào **Activity Bar** bên trái và bấm vào icon **AI Coding Mentor**.
   - Mở một file mã nguồn bất kỳ (hoặc bôi đen một đoạn code), kiểm tra khung **Context Indicator** hiển thị đúng tên file, phạm vi (`SELECTION` hoặc `FULL_FILE`) và số lỗi `Error`.
   - Chọn một trong 3 cấp độ sư phạm (`Level 1: Gợi ý`, `Level 2: Giải thích`, `Level 3: Giải pháp`), nhập câu hỏi và nhấn **Enter** hoặc **Send**.
   - Mặc định `aiCodingMentor.useMockMode` đang bật (`true`), badge hiển thị **`MOCK MODE`** và phản hồi sau ~800ms.

## Kết nối với Backend FastAPI tại cổng `8000` (Real Backend Mode)

Khi đã khởi chạy Backend Orchestrator (ví dụ FastAPI tại `http://localhost:8000` cung cấp `GET /api/v1/health` và `POST /api/v1/debug/analyze`):

1. Mở VS Code **Settings** (`Ctrl+,`) trên Extension Development Host (hoặc thêm vào `.vscode/settings.json`).
2. Tìm thiết lập **`AI Coding Mentor`**:
   - Bỏ chọn **`aiCodingMentor.useMockMode`** (đặt thành `false`).
   - Đảm bảo **`aiCodingMentor.backendBaseUrl`** là `http://localhost:8000` (giá trị mặc định).
3. Badge trạng thái ở đầu Sidebar sẽ tự động kiểm tra `GET /api/v1/health` và chuyển thành **`BACKEND: ONLINE`** (hoặc **`BACKEND: OFFLINE`** nếu server chưa chạy; bạn có thể nhấn vào badge để kiểm tra lại kết nối).

## Lệnh phát triển hữu ích

- `npm run typecheck` — Kiểm tra kiểu TypeScript (`tsc --noEmit`)
- `npm run compile` — Build bundle `dist/extension.js` (development)
- `npm run build` — Build bundle production (minified)
- `npm test` — Chạy unit tests cho `MockMentorService` và `MentorApiClient`
