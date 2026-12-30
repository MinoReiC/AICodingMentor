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


if __name__ == "__main__":
    unittest.main()
