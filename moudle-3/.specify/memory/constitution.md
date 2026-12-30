<!-- Sync Impact Report: initial version 1.0.0. Five principles added for Module 3. Existing Spec Kit templates can reference this file without changes. -->
# HKDN — Nguyên tắc phát triển Module 3

## Nguyên tắc cốt lõi

1. **Tôn trọng Contract 2.** Module 2 sở hữu phiên, danh tính và response public. Mọi thay đổi schema liên nhóm có OpenAPI, fixture và quyết định đã thống nhất.
2. **Chẩn đoán dựa trên bằng chứng.** Phân biệt dấu hiệu có trong code/log với giả thuyết. Kiểm tra file, dòng và phạm vi snippet trước khi khẳng định vị trí.
3. **Hướng dẫn theo cấp.** Level 1 gợi mở, Level 2 giải thích và Level 3 có thể đưa bản sửa. Kiểm soát toàn bộ nội dung hiển thị, gồm trích dẫn và lời giải trong lịch sử.
4. **Bảo vệ dữ liệu học tập.** Code, log và tài liệu là dữ liệu phân tích. Truy xuất theo phạm vi đã xác thực. Nhật ký vận hành dùng metadata kỹ thuật.
5. **Kiểm chứng trước khi bàn giao.** Mỗi yêu cầu có kịch bản kiểm thử truy vết được. Dùng fixture và stub để kiểm hành vi, sau đó chạy model và vector store thật để đo chất lượng.

## Ràng buộc kỹ thuật

Service Python giao tiếp nội bộ bằng HTTP đồng bộ. PoC tập trung một ngôn ngữ và một luồng chẩn đoán xuyên suốt. Module 3 trả kết quả trước deadline của BE và xử lý suy giảm khi thiếu ngữ cảnh hoặc RAG không khả dụng.

## Quy trình

Dùng Specify và Clarify để ghi yêu cầu, Plan để thiết kế, Checklist và Analyze để rà tài liệu, Tasks để chia việc, Implement và Converge để kiểm chứng mã nguồn. Các quyết định giả định phải ghi rõ trong đặc tả.

## Quản trị

Cập nhật nguyên tắc và đánh giá lại các đặc tả bị ảnh hưởng khi thay đổi ranh giới module hoặc tiêu chí nghiệm thu.

**Phiên bản** 1.0.0 · **Ngày lập** 2026-12-05
