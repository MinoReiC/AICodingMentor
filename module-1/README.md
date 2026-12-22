# AI Coding Mentor — VS Code Extension (Module 1 Client)

VS Code Extension đóng vai trò giao diện tương tác (**Client — Module 1**) cho hệ thống **"AI Coding Mentor for Guided Debugging and Error Explanation"**. Extension thu thập code đang chọn hoặc file đang mở, diagnostics IDE và các file project người dùng chọn hoặc được tự tìm theo imports/test/manifest; sau đó giao tiếp với Backend Orchestrator qua REST API (hoặc chạy độc lập bằng **Mock Mode**).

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
│   │   ├── contextCollector.ts      # Thu thập code và diagnostics của editor hiện tại
│   │   ├── workspaceContextCollector.ts # Chọn/đọc file project có giới hạn và lọc file nhạy cảm
│   │   ├── apiClient.ts             # REST client (timeout riêng cho Health/Session; phân tích không timeout cứng)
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
   - Ở Level 3, Code Preview hiển thị file và dòng đích. Với file phụ thuộc đã được gửi làm ngữ cảnh, **Mở Diff đúng file** mở bản so sánh tại đúng vị trí; kiểm tra diff rồi áp dụng thủ công.
   - Mặc định `aiCodingMentor.useMockMode` đang bật (`true`), badge hiển thị **`MOCK MODE`** và phản hồi sau ~800ms.

## Kết nối với Backend FastAPI tại cổng `8000` (Real Backend Mode)

Khi đã khởi chạy Backend Orchestrator (ví dụ FastAPI tại `http://localhost:8000` cung cấp `GET /api/v1/health` và `POST /api/v1/debug/analyze`):

1. Mở **thư mục repository gốc** trong VS Code.
2. Chọn cấu hình **`Run AI Coding Mentor (Module 1 + Backend)`** trong Run and Debug rồi nhấn **F5**. Cấu hình sẽ build Module 1 và mở Extension Development Host với Real Backend Mode.
3. Mở sidebar **AI Coding Mentor**. Badge sẽ kiểm tra `GET /api/v1/health` và hiện **`BACKEND: ONLINE`** nếu Backend và AI Engine sẵn sàng.

Không có web server riêng ở cổng `3000` hoặc `5173`: giao diện Module 1 là VS Code Webview. Nếu mở riêng thư mục `module-1`, cấu hình `.vscode/settings.json` ở repository root không được áp dụng; hãy mở repository root hoặc đặt `aiCodingMentor.useMockMode=false` trong Settings của Extension Development Host.

## Ngữ cảnh project nhiều file

Code trong vùng chọn hoặc file đang mở được dùng làm ngữ cảnh chính. Nếu cần
AI xem thêm file khác, bấm **Thêm file project**, chọn tối đa 6 file trong
workspace và kiểm tra danh sách hiển thị trước khi gửi câu hỏi. Chỉ các file đã
chọn hoặc được tự tìm mới được đọc khi gửi request; có thể bấm **Xóa** để bỏ danh sách file đã chọn. Có thể
gửi câu hỏi chỉ với các file đã chọn ngay cả khi chưa mở editor.

Mỗi file bổ sung tối đa 8 KB, tổng code chính và file bổ sung tối đa 12 KB. Extension
chỉ đưa ra file code/tài liệu dạng văn bản và loại trừ thư mục dependency/build,
`.env`, key, credential và file có tên nhạy cảm. Diagnostics IDE của file được
chọn cũng được gửi cùng code. Không chọn file chứa secret; request trên 100 KB
sẽ bị chặn trước khi gửi.

Tùy chọn **Phân tích nhiều file/project** bật cả hai khả năng: gửi sơ đồ tối đa
80 đường dẫn (tối đa 4 KB, không có nội dung file) và tự tìm một số file liên
quan từ imports của file hiện tại, test có tên tương ứng và manifest project phù
hợp. Khi tắt, cả sơ đồ đường dẫn và việc tự động đọc file liên quan đều dừng.
Extension lọc file nhạy cảm và không tải toàn bộ nội dung workspace lên server.

Nếu cần thêm nội dung, AI có thể đề xuất tối đa 3 đường dẫn chính xác từ sơ đồ project.
Sidebar sẽ hiện các đường dẫn đó kèm nút **Cho phép đọc** / **Từ chối**. Chỉ sau
khi bấm **Cho phép một lần** Extension mới chạy các lệnh `Get-Content` chỉ đọc
được dựng từ đúng những đường dẫn đã kiểm tra và gửi nội dung các file đó.
Không thực thi lệnh tùy ý do AI tạo. File vẫn tuân thủ giới hạn kích thước và
bộ lọc an toàn.

Nếu luồng debug cần thêm bằng chứng runtime, sidebar hiển thị một lệnh kiểm
tra trong thẻ riêng. Chỉ khi bấm **Duyệt và chạy một lần** Extension mới chạy
lệnh thuộc allowlist trong workspace; có thể **Bỏ qua** hoặc sao chép lệnh.
Tối đa hai lượt terminal cho mỗi phân tích. Output được làm sạch và giới hạn
trước khi gửi lại AI. Tính năng tự chạy cần VS Code Shell Integration; nếu
không khả dụng, Extension không tự chạy lệnh và hướng dẫn người dùng chạy thủ
công rồi gửi output qua Terminal Log.

Danh sách file tự tìm ban đầu sẽ hiện ở thanh ngữ cảnh trước lúc request được gửi.
Có thể bật/tắt cả hai tính năng bằng checkbox **Phân tích nhiều file/project**
hoặc setting `aiCodingMentor.autoCollectRelatedFiles`. Tự tìm chỉ đọc nội dung
của các file khớp quy tắc và nằm trong giới hạn; không đọc toàn bộ workspace.

## Lệnh phát triển hữu ích

- `npm run typecheck` — Kiểm tra kiểu TypeScript (`tsc --noEmit`)
- `npm run compile` — Build bundle `dist/extension.js` (development)
- `npm run build` — Build bundle production (minified)
- `npm test` — Chạy unit tests cho `MockMentorService` và `MentorApiClient`
