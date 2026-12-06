# Tasks — PoC Module 3

**Nguồn** · [spec.md](spec.md), [plan.md](plan.md), [research.md](research.md), [data-model.md](data-model.md) và [Contract 2 nháp](contracts/diagnose.openapi.yaml).

## Phase 1 — Nền tảng

- [X] T001 Tạo .venv Python 3.12 và khởi tạo Spec Kit với template và helper do CLI cài.
- [X] T002 Viết đặc tả, thiết kế bốn tầng và OpenAPI nháp ở `specs/001-module-3-diagnose/` (FR-P01..06).
- [ ] T003 Đối chiếu file BE thực tế với `contracts/diagnose.openapi.yaml` và thống nhất CHK105–106 trong `checklists/contract.md` (FR-P01, FR-P05).
- [ ] T004 Khởi tạo package `app/` và khai báo dependency phục vụ FastAPI, Pydantic, adapter model và RAG trong file cấu hình dự án (FR-P01, FR-P04).

## Phase 2 — US1 · Ba cấp hướng dẫn

- [ ] T005 [US1] Cài request, response và router trong `app/api/`, kiểm schema với fixture Contract 2 ở `tests/contract/` (FR-P01, FR-P05, SC-01).
- [ ] T006 [US1] Xây dựng kiểu bằng chứng và ánh xạ file/dòng trong `app/domain/evidence.py`, và phân tích tĩnh trong `app/infrastructure/python_ast.py` (FR-P02, SC-01).
- [ ] T007 [US1] Viết quy tắc cấp độ và lọc history/trích dẫn trong `app/domain/pedagogy.py`. Kiểm tra hạ từ Level 3 xuống Level 1–2 trong `tests/domain/` (FR-P03, SC-02).
- [ ] T008 [US1] Kết nối AI qua API key ở `app/ai.py` và validator ở `app/diagnosis.py`. Kiểm ba cấp với stub và một lần với model đã cấu hình (FR-P03, FR-P05, SC-01, SC-02).
- [X] T015 [US1] Đọc quy trình từ `runtime-policy.json` cho CLI và HTTP. Kiểm ba cấp, thay đổi cấu hình và từ chối câu trả lời thiếu bước bằng phản hồi Gemini mô phỏng (FR-P03, SC-06).

## Phase 3 — US2 · Lỗi, thiếu dữ liệu và deadline

- [ ] T009 [US2] Thêm đường xử lý `plaintext`, snippet thiếu, file/dòng mâu thuẫn và `execution_trace: null` trong `app/application/diagnose.py`, kiểm bằng fixture siêu nhỏ (FR-P01, FR-P02).
- [ ] T010 [US2] Áp deadline tổng và ánh xạ `400`, `502`, `504` tại `app/application/` và `app/api/`. Kiểm với adapter giả lập lỗi và metadata log trong `tests/contract/` (FR-P05, FR-P06, SC-04).

## Phase 4 — US3 · RAG và nguồn tham chiếu

- [ ] T011 [US3] Tạo index seed tri thức chung và adapter Chroma trong `app/infrastructure/chroma.py` theo `data-model.md` (FR-P04, SC-03).
- [ ] T012 [US3] Lọc phạm vi, xây references từ chunk được dùng và giữ chẩn đoán khi retrieval lỗi. Thử cả seed thật và adapter lỗi ở `tests/integration/` (FR-P04, SC-03).

## Phase 5 — Nghiệm thu

- [ ] T013 Kiểm End-to-End bằng ca thật của BE và đo p50/p95 trên cấu hình demo. Cập nhật `quickstart.md` bằng các bước đã chạy và số đo (SC-01..05).
- [ ] T014 Chạy Converge trên mã nguồn đã triển khai, tiếp tục lại Implement cho mục còn thiếu và đối chiếu `spec.md` với kết quả kiểm thử (SC-01..05).

## Thứ tự và phạm vi

T003 có thể thực hiện song song với việc xây dựng service theo fixture giả lập. Chốt T003 trước kiểm thử với BE thật. Phase 2 cần phần nền tảng chung, sau đó Phase 3 và 4 có thể phát triển độc lập với stub đã thống nhất. Phase 5 cần kết quả từ tất cả các phase chạy dịch vụ. Luồng ingest/delete và kho cá nhân là feature tiếp theo.
