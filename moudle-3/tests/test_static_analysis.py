import unittest

from app.static_analysis import analyze_source, validate_suggested_code


class StaticAnalysisTests(unittest.TestCase):
    def test_parses_all_srs_languages_and_reports_function_symbols(self):
        samples = {
            "python": "def add(a, b):\n    return a + b\n",
            "java": "class Sample { int add(int a, int b) { return a + b; } }",
            "cpp": "int add(int a, int b) { return a + b; }",
            "javascript": "function add(a, b) { return a + b; }",
        }

        for language, source in samples.items():
            with self.subTest(language=language):
                result = analyze_source(language, source, line_offset=10)
                self.assertTrue(result["supported"])
                self.assertTrue(result["syntax_valid"])
                self.assertTrue(result["symbols"])

    def test_maps_syntax_error_to_absolute_line_when_offset_is_known(self):
        result = analyze_source("python", "def add(:\n    return 1\n", line_offset=30)

        self.assertFalse(result["syntax_valid"])
        self.assertEqual(result["errors"][0]["file_line"], 30)

    def test_plaintext_is_reported_as_unanalyzed_not_valid(self):
        result = analyze_source("plaintext", "arbitrary log text")

        self.assertFalse(result["supported"])
        self.assertIsNone(result["syntax_valid"])
        self.assertEqual(result["control_flow"], [])
        self.assertEqual(result["assignments"], [])

    def test_extracts_control_flow_and_assignment_targets_with_absolute_lines(self):
        source = "total = 0\nif total == 0:\n    total = 1"

        result = analyze_source("python", source, line_offset=20)

        self.assertTrue(result["control_flow"])
        self.assertTrue(result["assignments"])
        self.assertEqual(result["control_flow"][0]["file_line"], 21)
        self.assertEqual(result["assignments"][0]["file_line"], 20)

    def test_suggested_code_must_parse_for_supported_languages(self):
        valid = validate_suggested_code("javascript", "function add(a, b) { return a + b; }")
        invalid = validate_suggested_code("java", "class Sample {")

        self.assertTrue(valid["syntax_valid"])
        self.assertFalse(invalid["syntax_valid"])

    def test_python_ast_flags_missing_colons_and_semicolon_headers(self):
        broken = (
            "def check_positive(value)\n"
            "    if value > 0\n"
            "        return True\n"
            "    return False\n"
        )
        analysis = analyze_source("python", broken, line_offset=9)
        self.assertFalse(analysis["syntax_valid"])
        lines = [item["file_line"] for item in analysis["errors"]]
        self.assertIn(9, lines)
        self.assertIn(10, lines)
        self.assertTrue(any(":" in str(item.get("detail", "")) for item in analysis["errors"]))

        bad_suggestion = validate_suggested_code(
            "python",
            "def check_positive(value):\n    if value > 0;\n        return True\n    return False\n",
        )
        self.assertFalse(bad_suggestion["syntax_valid"])

    def test_detects_python_mutable_default_even_alongside_syntax_error(self):
        full_file = (
            "# test file\n"
            "\n"
            "\n"
            "def append_item(item, bucket=[]):\n"
            "    bucket.append(item)\n"
            "    return bucket\n"
            "\n"
            "\n"
            "def check_positive(value)\n"
            "    if value > 0\n"
            "        return True\n"
            "    return False\n"
        )
        result = analyze_source("python", full_file, line_offset=1)

        self.assertFalse(result["syntax_valid"])
        self.assertGreaterEqual(len(result["errors"]), 2)
        issues = result.get("issues") or []
        self.assertEqual(len(issues), 1)
        self.assertEqual(issues[0]["kind"], "mutable_default")
        self.assertEqual(issues[0]["symbol"], "append_item")
        self.assertEqual(issues[0]["parameter"], "bucket")
        self.assertEqual(issues[0]["file_line"], 4)
        self.assertNotIn("`", issues[0]["detail"])

        clean_append = analyze_source(
            "python",
            "def append_item(item, bucket=[]):\n    bucket.append(item)\n    return bucket\n",
            line_offset=4,
        )
        self.assertTrue(clean_append["syntax_valid"])
        self.assertEqual(clean_append["errors"], [])
        self.assertEqual(len(clean_append["issues"]), 1)

    def test_detects_python_mutating_list_while_iterating_and_accepts_safe_patterns(self):
        buggy = (
            "def remove_negative_scores(scores):\n"
            "    for score in scores:\n"
            "        if score < 0:\n"
            "            scores.remove(score)\n"
            "    return scores\n"
        )
        buggy_res = analyze_source("python", buggy, line_offset=14)
        self.assertTrue(buggy_res["syntax_valid"])
        issues = buggy_res.get("issues") or []
        self.assertEqual(len(issues), 1)
        self.assertEqual(issues[0]["kind"], "mutating_collection_while_iterating")
        self.assertEqual(issues[0]["symbol"], "remove_negative_scores")
        self.assertEqual(issues[0]["target"], "scores")
        self.assertEqual(issues[0]["method"], "remove")
        self.assertEqual(issues[0]["file_line"], 17)
        self.assertNotIn("`", issues[0]["detail"])

        safe_slice = (
            "def remove_negative_scores(scores):\n"
            "    for score in scores[:]:\n"
            "        if score < 0:\n"
            "            scores.remove(score)\n"
            "    return scores\n"
        )
        safe_comp = (
            "def remove_negative_scores(scores):\n"
            "    return [score for score in scores if score >= 0]\n"
        )
        safe_break = (
            "def remove_first_negative(scores):\n"
            "    for score in scores:\n"
            "        if score < 0:\n"
            "            scores.remove(score)\n"
            "            break\n"
            "    return scores\n"
        )
        self.assertEqual(analyze_source("python", safe_slice)["issues"], [])
        self.assertEqual(analyze_source("python", safe_comp)["issues"], [])
        self.assertEqual(analyze_source("python", safe_break)["issues"], [])


if __name__ == "__main__":
    unittest.main()
