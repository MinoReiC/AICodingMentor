# Module 3 — AI Engine

[Pipeline RAG và API phân tích mã](RAG/README.md) cung cấp các bước nhập liệu, truy xuất tài liệu và phân tích AST–Log.

## GitHub Spec Kit

Module 3 là một project Spec Kit nằm trong repository AICodingMentor. Cấu hình được khởi tạo bằng Specify CLI 1.5.0 với integration `none` và script Python. Chế độ này cung cấp template, script và workflow dùng chung mà không yêu cầu chọn mô hình hoặc tích hợp coding agent. [GitHub Spec Kit trong monorepo](https://github.github.io/spec-kit/how-to/monorepo.html) · [Integration none](https://github.github.io/spec-kit/integrations/none.html)

- [Constitution của Module 3](.specify/memory/constitution.md) ghi quy tắc về contract, cấp độ gợi ý và kiểm duyệt.
- [Đặc tả kiểm duyệt đầu ra](specs/001-ai-output-guardrails/spec.md) mô tả yêu cầu và tiêu chí nghiệm thu theo SRS.
- [Kế hoạch tích hợp](specs/001-ai-output-guardrails/plan.md) mô tả cách nối AST–Log, RAG và bộ kiểm duyệt đầu ra khi chạy.
- [JSON Schema cho phản hồi thành công](specs/001-ai-output-guardrails/contracts/ai-success-response.schema.json) mô tả Contract 2 giữa AI Engine và Backend.

Nếu đã cài `uv`, chạy từ thư mục gốc repository để xem trạng thái cấu hình và kiểm tra đặc tả đang chuẩn bị:

```powershell
cd module-3
uvx --from specify-cli==1.5.0 specify integration status
$env:SPECIFY_FEATURE_DIRECTORY = 'specs/001-ai-output-guardrails'
python .specify/scripts/python/check_prerequisites.py --json --require-spec
```

Spec Kit quản lý đặc tả và tiêu chí nghiệm thu. Việc kiểm tra phản hồi thực tế sẽ nằm trong bộ kiểm duyệt của AI Engine theo kế hoạch tích hợp.
