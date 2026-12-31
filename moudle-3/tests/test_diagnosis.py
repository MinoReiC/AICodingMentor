from unittest.mock import MagicMock, patch
import asyncio
import json
import unittest

from app.ai import AIRequestTimeout
from app.diagnosis import (
    FixDraft,
    HintDraft,
    _clean_step_content,
    _expected_python_functions,
    _filter_reference_ids,
    _has_nested_step_blob,
    _processing_deadline,
    _resolve_reference_ids,
    diagnose,
)
from app.schemas import DiagnoseRequest, ParsedError
from app.static_analysis import analyze_source


class ReferenceValidationTests(unittest.TestCase):
    def test_discards_unretrieved_reference_ids_and_counts_them(self):
        valid_ids, unknown_count = _filter_reference_ids(
            ["retrieved-a", "invented", "retrieved-a"],
            {"retrieved-a", "retrieved-b"},
        )

        self.assertEqual(valid_ids, ["retrieved-a", "retrieved-a"])
        self.assertEqual(unknown_count, 1)

    def test_resolves_short_reference_aliases_to_chunk_ids(self):
        resolved = _resolve_reference_ids(
            ["REF-1", "ref-2", "3", "unknown"],
            {"REF-1": "hash-a", "REF-2": "hash-b", "REF-3": "hash-c"},
        )

        self.assertEqual(resolved, ["hash-a", "hash-b", "hash-c", "unknown"])


    def test_clean_step_content_strips_duplicate_headings_and_level3_code_leak(self):
        cleaned = _clean_step_content(
            "3. Hướng sửa: Thêm dấu hai chấm sau câu lệnh if.\n\nsuggested_code\n\ndef check_positive(value):\n    if value > 0:\n        return True",
            strip_code_leak=True,
        )
        self.assertEqual(cleaned, "Thêm dấu hai chấm sau câu lệnh if.")


class ProcessingDeadlineTests(unittest.IsolatedAsyncioTestCase):
    async def test_deadline_is_reported_as_ai_timeout(self):
        with self.assertRaises(AIRequestTimeout):
            async with _processing_deadline(0.001):
                await asyncio.sleep(0.01)


class StepBlobAndWholeFileHelperTests(unittest.TestCase):
    def test_has_nested_step_blob_rejects_multi_heading_or_literal_steps_leak(self):
        self.assertTrue(_has_nested_step_blob(["Thử kiểm tra lại.\n\n2. Nguyên nhân: Thiếu dấu hai chấm."]))
        self.assertTrue(_has_nested_step_blob(["Dấu hiệu ban đầu.\n\nNguyên nhân\nThiếu dấu hai chấm."]))
        self.assertTrue(_has_nested_step_blob(["steps"]))
        self.assertFalse(_has_nested_step_blob(["Tham số mặc định là một list khả biến nên được dùng chung giữa các lần gọi hàm."]))

    def test_expected_python_functions_finds_headers_even_with_missing_colon(self):
        source = (
            "def append_item(item, bucket=[]):\n"
            "    bucket.append(item)\n"
            "    return bucket\n\n"
            "def check_positive(value)\n"
            "    if value > 0\n"
            "        return True\n"
        )
        static = analyze_source("python", source, line_offset=1)
        self.assertEqual(_expected_python_functions(source, static), {"append_item", "check_positive"})


class WholeFileMultiFindingDiagnosisTests(unittest.IsolatedAsyncioTestCase):
    async def test_active_file_validates_all_static_findings_in_validate_draft(self):
        full_source = (
            "def append_item(item, bucket=[]):\n"
            "    bucket.append(item)\n"
            "    return bucket\n\n"
            "def check_positive(value)\n"
            "    if value > 0\n"
            "        return True\n"
            "    return False\n"
        )
        req = DiagnoseRequest(
            request_id="550e8400-e29b-41d4-a716-446655440099",
            session_id="550e8400-e29b-41d4-a716-446655440098",
            hint_level="Level 2",
            message="Kiểm tra toàn bộ file này giúp mình.",
            code_snippet=full_source,
            language="python",
            line_offset=1,
            scope_mode="ACTIVE_FILE",
        )

        async def fake_request_guidance(*args, output_validator=None, **kwargs):
            partial = HintDraft(
                steps=[
                    "Hàm check_positive gặp lỗi MissingColonError.",
                    "Thiếu dấu hai chấm ở dòng định nghĩa hàm.",
                    "Hãy kiểm tra lại dòng định nghĩa hàm check_positive.",
                ],
                reference_ids=[],
            )
            partial_violations = output_validator(partial)
            self.assertTrue(any("MissingColonError" in v for v in partial_violations))
            self.assertTrue(any("append_item" in v for v in partial_violations))

            confused = HintDraft(
                steps=[
                    "Hàm check_positive bị SyntaxError thiếu dấu hai chấm.",
                    "Trong hàm append_item cũng thiếu dấu hai chấm ở if value > 0 và dùng tham số mặc định bucket.",
                    "Hãy thêm dấu hai chấm và sửa tham số mặc định.",
                ],
                reference_ids=[],
            )
            confused_violations = output_validator(confused)
            self.assertTrue(any("Gán nhầm lỗi thiếu dấu hai chấm cho hàm append_item" in v for v in confused_violations))

            complete = HintDraft(
                steps=[
                    "File có lỗi SyntaxError ở hàm check_positive và vấn đề tham số mặc định dùng chung ở hàm append_item.",
                    "Hàm check_positive thiếu dấu hai chấm cuối tiêu đề khối, còn hàm append_item dùng danh sách mặc định nên dữ liệu bị chia sẻ qua nhiều lần gọi.",
                    "Hãy bổ sung dấu hai chấm cho check_positive và khởi tạo danh sách mới bên trong append_item.",
                ],
                reference_ids=[],
            )
            self.assertEqual(output_validator(complete), [])
            return complete

        with patch("app.diagnosis.request_guidance", side_effect=fake_request_guidance):
            resp = await diagnose(req)
        self.assertEqual(resp.status, "success")
        self.assertIn("append_item", resp.answer)
        self.assertIn("check_positive", resp.answer)


class LoopMutationDiagnosisTests(unittest.IsolatedAsyncioTestCase):
    async def test_loop_mutation_rejects_empty_list_or_index_hallucinations_and_requires_safe_fix(self):
        buggy = (
            "def remove_negative_scores(scores):\n"
            "    for score in scores:\n"
            "        if score < 0:\n"
            "            scores.remove(score)\n"
            "    return scores\n"
        )
        req_l2 = DiagnoseRequest(
            request_id="550e8400-e29b-41d4-a716-446655440101",
            session_id="550e8400-e29b-41d4-a716-446655440102",
            hint_level="Level 2",
            message="Hàm này chạy không báo lỗi nhưng đôi khi vẫn còn sót số âm, tại sao vậy?",
            code_snippet=buggy,
            language="python",
            line_offset=1,
            scope_mode="SELECTION",
        )

        async def fake_l2(*args, output_validator=None, **kwargs):
            wrong_empty = HintDraft(
                steps=[
                    "Hàm không kiểm tra danh sách có rỗng hay không.",
                    "Cần thêm if scores else [] trước khi duyệt.",
                    "Hãy kiểm tra trường hợp danh sách rỗng.",
                ],
                reference_ids=[],
            )
            wrong_index = HintDraft(
                steps=[
                    "Vòng lặp vượt quá giới hạn độ dài danh sách.",
                    "Cận trên của vòng lặp làm chỉ số truy cập sai.",
                    "Hãy thêm kiểm tra `if i >= len(scores):` trước khi xóa.",
                ],
                reference_ids=[],
            )
            valid_l2 = HintDraft(
                steps=[
                    "Khi có nhiều số âm đứng cạnh nhau, hàm vẫn bỏ sót phần tử âm sau khi chạy.",
                    "Nguyên nhân là vừa duyệt vòng lặp vừa xóa trực tiếp trên danh sách đang duyệt, khiến các phần tử phía sau bị dịch chỉ số lên trước trong khi vòng lặp vẫn tiến tới nên phần tử kế tiếp bị nhảy qua.",
                    "Hãy thử in danh sách sau từng lượt xóa hoặc theo dõi với hai số âm nằm liền kề.",
                ],
                reference_ids=[],
            )
            self.assertTrue(output_validator(wrong_empty))
            self.assertTrue(output_validator(wrong_index))
            self.assertEqual(output_validator(valid_l2), [])
            return valid_l2

        with patch("app.diagnosis.request_guidance", side_effect=fake_l2):
            res_l2 = await diagnose(req_l2)
        self.assertEqual(res_l2.status, "success")
        self.assertIsNone(res_l2.suggested_code)

        req_l3 = DiagnoseRequest(
            request_id="550e8400-e29b-41d4-a716-446655440103",
            session_id="550e8400-e29b-41d4-a716-446655440102",
            hint_level="Level 3",
            message="Sửa giúp mình hàm remove_negative_scores",
            code_snippet=buggy,
            language="python",
            line_offset=1,
            scope_mode="SELECTION",
        )

        async def fake_l3(*args, output_validator=None, **kwargs):
            still_buggy = FixDraft(
                steps=[
                    "Hàm bỏ sót số âm liền kề.",
                    "Xóa trực tiếp trên danh sách đang duyệt làm dịch chỉ số và bỏ sót phần tử kế tiếp.",
                    "Tạo danh sách mới thay vì sửa trực tiếp khi duyệt.",
                    "Kiểm tra lại với hai số âm đứng cạnh nhau.",
                ],
                suggested_code=buggy,
                reference_ids=[],
            )
            fixed = FixDraft(
                steps=[
                    "Hàm bỏ sót số âm liền kề.",
                    "Xóa trực tiếp trên danh sách đang duyệt làm dịch chỉ số và bỏ sót phần tử kế tiếp.",
                    "Trả về danh sách mới giữ lại các điểm không âm bằng list comprehension.",
                    "Kiểm tra với hai số âm đứng cạnh nhau và danh sách toàn số âm.",
                ],
                suggested_code="def remove_negative_scores(scores):\n    return [score for score in scores if score >= 0]\n",
                reference_ids=[],
            )
            self.assertTrue(output_validator(still_buggy))
            self.assertEqual(output_validator(fixed), [])
            return fixed

        with patch("app.diagnosis.request_guidance", side_effect=fake_l3):
            res_l3 = await diagnose(req_l3)
        self.assertIn("for score in scores if score >= 0", res_l3.suggested_code)


class NewStaticFindingDiagnosisTests(unittest.IsolatedAsyncioTestCase):
    async def test_off_by_one_finding_is_required_in_answer_and_line_must_exist(self):
        buggy = (
            "def sum_pairs(arr):\n"
            "    total = 0\n"
            "    for i in range(len(arr)):\n"
            "        total += arr[i + 1]\n"
            "    return total\n"
        )
        req = DiagnoseRequest(
            request_id="550e8400-e29b-41d4-a716-446655440111",
            session_id="550e8400-e29b-41d4-a716-446655440112",
            hint_level="Level 2",
            message="Hàm sum_pairs bị sao vậy ạ?",
            code_snippet=buggy,
            language="python",
            line_offset=1,
            scope_mode="SELECTION",
        )
        captured = {}

        async def fake_guidance(*args, output_validator=None, **kwargs):
            captured["instructions"] = kwargs.get("instructions") or (args[1] if len(args) > 1 else "")
            vague = HintDraft(
                steps=[
                    "Hàm này có vẻ sai ở phần vòng lặp.",
                    "Bạn nên kiểm tra lại toàn bộ hàm.",
                    "Hãy chạy thử với vài mảng khác nhau.",
                ],
                reference_ids=[],
            )
            wrong_line = HintDraft(
                steps=[
                    "Hàm sum_pairs truy cập vượt chỉ số tại dòng 999 khi cộng phần tử kế tiếp.",
                    "Vòng lặp chạy tới cuối mảng nhưng vẫn lấy phần tử sau khiến IndexError.",
                    "Hãy thử mảng ba phần tử để thấy lượt cuối vượt quá chỉ số cuối.",
                ],
                reference_ids=[],
            )
            complete = HintDraft(
                steps=[
                    "Hàm sum_pairs truy cập vượt chỉ số khi lấy phần tử kế tiếp của mảng.",
                    "Vòng lặp range(len(arr)) lặp tới phần tử cuối nhưng biểu thức ở dòng 4 lại lấy thêm một vị trí phía sau nên gây IndexError ở lượt cuối.",
                    "Hãy thử với mảng ba phần tử và theo dõi chỉ số ở lượt lặp cuối cùng.",
                ],
                reference_ids=[],
            )
            self.assertTrue(any("vượt chỉ số" in v for v in output_validator(vague)))
            self.assertTrue(any("dòng 999" in v for v in output_validator(wrong_line)))
            self.assertEqual(output_validator(complete), [])
            return complete

        with patch("app.diagnosis.request_guidance", side_effect=fake_guidance):
            resp = await diagnose(req)
        self.assertEqual(resp.status, "success")
        self.assertIn("PHÁT HIỆN TĨNH CHẮC CHẮN", captured["instructions"])
        self.assertIn("sum_pairs", resp.answer)

    async def test_level1_single_finding_guidance_stays_socratic_and_rejects_leaked_answer(self):
        buggy = (
            "def sum_pairs(arr):\n"
            "    total = 0\n"
            "    for i in range(len(arr)):\n"
            "        total += arr[i + 1]\n"
            "    return total\n"
        )
        req = DiagnoseRequest(
            request_id="550e8400-e29b-41d4-a716-446655440121",
            session_id="550e8400-e29b-41d4-a716-446655440122",
            hint_level="Level 1",
            message="Hàm sum_pairs của mình chạy bị lỗi mà mình chưa hiểu vì sao.",
            code_snippet=buggy,
            language="python",
            line_offset=1,
            scope_mode="SELECTION",
        )
        captured = {}

        async def fake_guidance(*args, output_validator=None, **kwargs):
            captured["instructions"] = kwargs.get("instructions") or (args[1] if len(args) > 1 else "")
            leaky = HintDraft(
                steps=[
                    "Dòng 4: Truy cập arr[i + 1] trong vòng for i in range(len(arr)) gây IndexError.",
                    "Hãy chẩn đoán dựa trực tiếp trên phát hiện này, nêu đúng tên hàm và số dòng liên quan.",
                ],
                reference_ids=[],
            )
            leak_violations = output_validator(leaky)
            self.assertTrue(any("Level 1" in v for v in leak_violations))
            self.assertTrue(any("chép lại" in v for v in leak_violations))
            safe = HintDraft(
                steps=[
                    "Hãy quan sát kỹ vòng lặp duyệt các phần tử trong hàm và tự đối chiếu giới hạn của nó.",
                    "Ở lượt lặp cuối cùng, chỉ số truy cập có còn nằm trong phạm vi hợp lệ của mảng không?",
                ],
                reference_ids=[],
            )
            self.assertEqual(output_validator(safe), [])
            return safe

        with patch("app.diagnosis.request_guidance", side_effect=fake_guidance):
            resp = await diagnose(req)

        self.assertEqual(resp.status, "success")
        self.assertIn("GỢI MỞ KIỂU SOCRATES", captured["instructions"])
        self.assertNotIn("arr[i + 1]", captured["instructions"])
        self.assertNotIn("Hãy chẩn đoán dựa trực tiếp", captured["instructions"])


class BusinessDocsFocusAndOverviewTests(unittest.IsolatedAsyncioTestCase):
    async def test_business_docs_mode_includes_focused_section_metadata_and_remaining_overview(self):
        fake_rag = MagicMock()
        fake_rag.status = "ready"
        fake_rag.search.return_value = [
            {
                "chunk_id": "chunk-focus-1",
                "text": "Don VIP duoi 1 trieu giam 10%, tong giam toi da 30%.",
                "metadata": {
                    "document_id": "doc-vip",
                    "file_name": "srs_rules.md",
                    "page": 2,
                    "scope": "USER",
                    "programming_language": "plaintext",
                    "section_title": "Muc 2: Chinh sach VIP",
                },
                "relevance": 0.91,
            }
        ]
        fake_rag.get_user_document_overview.return_value = [
            {
                "chunk_id": "chunk-other-1",
                "text": "Don bi huy phai tra ve 0 VND va khong tinh phi ship.",
                "metadata": {
                    "document_id": "doc-vip",
                    "file_name": "srs_rules.md",
                    "page": 5,
                    "scope": "USER",
                    "programming_language": "plaintext",
                    "section_title": "Muc 5: Ngoai le don huy",
                    "chunk_index": 4,
                },
                "relevance": 0.55,
            }
        ]

        captured_prompts = []

        async def fake_guidance(*args, output_validator=None, **kwargs):
            input_payload = kwargs.get("input_data") or (args[0] if args else "")
            instructions_text = kwargs.get("instructions") or (args[1] if len(args) > 1 else "")
            captured_prompts.append((input_payload, instructions_text))
            draft = HintDraft(
                steps=[
                    "Hàm tính sai tỷ lệ giảm giá khi đơn bị hủy hoặc vượt trần VIP.",
                    "Theo Muc 2: Chinh sach VIP (srs_rules.md, trang 2), tổng giảm giá tối đa 30%; ngoài ra Muc 5 quy định đơn hủy phải trả về 0.",
                    "Hãy kiểm tra thêm điều kiện trạng thái đơn hàng trước khi tính giảm giá.",
                ],
                reference_ids=["REF-1", "REF-2"],
            )
            self.assertEqual(output_validator(draft), [])
            return draft

        req = DiagnoseRequest(
            request_id="550e8400-e29b-41d4-a716-446655440201",
            session_id="550e8400-e29b-41d4-a716-446655440202",
            hint_level="Level 2",
            user_id="user-1",
            use_user_docs=True,
            analysis_mode="BUSINESS_DOCS",
            selected_document_ids=["doc-vip"],
            user_doc_names=["srs_rules.md"],
            message="Kiem tra ham calculate_order_total theo SRS giup minh.",
            code_snippet="def calculate_order_total(subtotal, is_vip=False):\n    return subtotal * 0.85\n",
            relative_path="orders.py",
            scope_mode="SELECTION",
            line_offset=1,
            language="python",
        )

        with patch("app.diagnosis.rag_service", fake_rag), patch("app.diagnosis.request_guidance", side_effect=fake_guidance):
            resp = await diagnose(req)

        self.assertEqual(resp.status, "success")
        self.assertEqual(len(resp.references), 2)
        self.assertTrue(captured_prompts)
        input_payload, instructions_text = captured_prompts[0]
        self.assertIn("BEGIN_RETRIEVED_REFERENCE_DATA", input_payload)
        self.assertIn("END_RETRIEVED_REFERENCE_DATA", input_payload)
        self.assertIn("Muc 2: Chinh sach VIP", input_payload)
        self.assertIn("additional_document_sections", input_payload)
        self.assertIn("Muc 5: Ngoai le don huy", input_payload)
        self.assertIn("chunks", instructions_text)
        self.assertIn("additional_document_sections", instructions_text)
        fake_rag.get_user_document_overview.assert_called_once()

    async def test_level3_inherits_prior_explanation_without_rerunning_lower_levels(self):
        captured_instructions = []
        captured_inputs = []
        call_count = 0

        async def fake_l3(*args, output_validator=None, **kwargs):
            nonlocal call_count
            call_count += 1
            instructions_text = kwargs.get("instructions") or (args[1] if len(args) > 1 else "")
            captured_instructions.append(instructions_text)
            captured_inputs.append(args[0] if args else "")
            draft = FixDraft(
                steps=[
                    "Hàm sum_elements lỗi IndexError tại dòng 4.",
                    "Vòng lặp duyệt vượt cận trên của danh sách.",
                    "Sửa cận trên thành len(arr) để dừng đúng phần tử cuối.",
                    "Chạy lại với danh sách rỗng và nhiều phần tử để kiểm chứng.",
                ],
                suggested_code="def sum_elements(arr):\n    total = 0\n    for i in range(len(arr)):\n        total += arr[i]\n    return total\n",
                reference_ids=[],
            )
            self.assertEqual(output_validator(draft), [])
            return draft

        req = DiagnoseRequest(
            request_id="550e8400-e29b-41d4-a716-446655440205",
            session_id="550e8400-e29b-41d4-a716-446655440206",
            hint_level="Level 3",
            message="Dựa trên kết quả giải thích lỗi trước đó, hãy sửa giúp mình.",
            code_snippet="def sum_elements(arr):\n    total = 0\n    for i in range(len(arr) + 1):\n        total += arr[i]\n    return total\n",
            relative_path="test_loop.py",
            scope_mode="SELECTION",
            line_offset=1,
            language="python",
            conversation_history=[
                {"role": "user", "content": "Hàm này lỗi gì?", "hint_level": "Level 2"},
                {"role": "assistant", "content": "Lỗi Runtime IndexError ở dòng 4 do cận lặp vượt chiều dài danh sách.", "hint_level": "Level 2"},
            ],
        )

        with patch("app.diagnosis.request_guidance", side_effect=fake_l3):
            resp = await diagnose(req)

        self.assertEqual(resp.status, "success")
        self.assertEqual(call_count, 1)
        self.assertTrue(captured_instructions)
        self.assertIn("KẾ THỪA LỊCH SỬ MỨC 1", captured_instructions[0])
        self.assertIn("previous_mentor_answer", captured_inputs[0])
        self.assertNotIn("conversation_history", captured_inputs[0])


class LongFileWindowedDiagnosisTests(unittest.IsolatedAsyncioTestCase):
    async def test_long_active_file_sends_context_pack_and_skips_suggested_code_at_level_3(self):
        lines = ["# header", "import math", ""]
        for idx in range(170):
            lines += [
                f"def worker_{idx}(value):",
                "    result = value + 1",
                "    return result",
                "",
            ]
        code = "\n".join(lines)
        self.assertGreater(len(lines), 300)
        def_line = lines.index("def worker_150(value):") + 1
        error_line = def_line + 1
        req = DiagnoseRequest(
            request_id="550e8400-e29b-41d4-a716-446655440301",
            session_id="550e8400-e29b-41d4-a716-446655440302",
            hint_level="Level 3",
            message="Hàm worker_150 bị lỗi gì?",
            code_snippet=code,
            language="python",
            line_offset=1,
            scope_mode="ACTIVE_FILE",
            parsed_error=ParsedError(
                error_category="RUNTIME",
                error_type="NameError",
                error_message="name 'missing_value' is not defined",
                error_line=error_line,
            ),
        )
        captured = {}
        analyze_calls = 0

        async def fake_analyze(input_data, instructions, **kwargs):
            nonlocal analyze_calls
            analyze_calls += 1
            return (f"Lỗi nằm trong hàm worker_150 tại dòng {error_line}.", "RUNTIME")

        async def fake_guidance(input_data, instructions, *, allow_code=False, output_validator=None, **kwargs):
            captured["allow_code"] = allow_code
            captured["guidance_data"] = input_data
            captured["instructions"] = instructions
            draft = HintDraft(
                steps=[
                    f"Dấu hiệu: lỗi xảy ra trong hàm worker_150 tại dòng {error_line} khi tính giá trị trả về.",
                    "Nguyên nhân: biểu thức trong hàm worker_150 dùng một tên chưa được khởi tạo trong phạm vi hàm.",
                    "Hướng sửa: trong hàm worker_150 tại dòng cần sửa, khởi tạo hoặc truyền đúng giá trị cần dùng trước khi tính toán.",
                    "Kiểm chứng: gọi lại hàm worker_150 với vài giá trị đầu vào và xác nhận kết quả không còn báo lỗi tên chưa định nghĩa.",
                ],
                reference_ids=[],
            )
            if output_validator:
                bad_line = HintDraft(
                    steps=[
                        f"Dấu hiệu: lỗi xảy ra trong hàm worker_150 tại dòng {error_line + 500} khi tính giá trị trả về.",
                        "Nguyên nhân: biểu thức trong hàm worker_150 dùng một tên chưa được khởi tạo trong phạm vi hàm.",
                        "Hướng sửa: trong hàm worker_150 khởi tạo hoặc truyền đúng giá trị cần dùng trước khi tính toán.",
                        "Kiểm chứng: gọi lại hàm worker_150 với vài giá trị đầu vào và xác nhận kết quả không còn báo lỗi.",
                    ],
                    reference_ids=[],
                )
                bad_quote = HintDraft(
                    steps=[
                        f"Dấu hiệu: hàm worker_150 tại dòng {error_line} gán thành `result = value + 99`.",
                        "Nguyên nhân: biểu thức trong hàm worker_150 dùng một tên chưa được khởi tạo trong phạm vi hàm.",
                        "Hướng sửa: trong hàm worker_150 khởi tạo hoặc truyền đúng giá trị cần dùng trước khi tính toán.",
                        "Kiểm chứng: gọi lại hàm worker_150 với vài giá trị đầu vào và xác nhận kết quả không còn báo lỗi.",
                    ],
                    reference_ids=[],
                )
                captured["bad_line_violations"] = output_validator(bad_line)
                captured["bad_quote_violations"] = output_validator(bad_quote)
                captured["violations"] = output_validator(draft)
            return draft

        with patch("app.diagnosis.request_analysis_notes", side_effect=fake_analyze), patch(
            "app.diagnosis.request_guidance", side_effect=fake_guidance
        ):
            resp = await diagnose(req)

        self.assertEqual(resp.status, "success")
        self.assertIsNone(resp.suggested_code)
        self.assertFalse(captured["allow_code"])
        self.assertEqual(captured.get("violations"), [])
        self.assertTrue(any("không nằm trong" in v for v in captured["bad_line_violations"]))
        self.assertTrue(any("trích đoạn mã" in v for v in captured["bad_quote_violations"]))
        guidance_payload = json.loads(captured["guidance_data"])
        request_context = guidance_payload["request_context_untrusted"]
        self.assertNotIn("code_snippet", request_context)
        pack = request_context["context_pack"]
        self.assertTrue(pack["windowed"])
        self.assertEqual(pack["total_lines"], len(code.splitlines()))
        self.assertIn("worker_150", {item["name"] for item in pack["outline"]})
        self.assertTrue(
            any(w["start_line"] <= error_line <= w["end_line"] for w in pack["focus_windows"])
        )
        self.assertIn("CỬA SỔ TRỌNG TÂM", captured["instructions"])
        self.assertEqual(analyze_calls, 0)
        self.assertEqual(resp.agent_trace["analyzer_mode"], "deterministic")
        self.assertIn("worker_150", resp.answer)


if __name__ == "__main__":
    unittest.main()
