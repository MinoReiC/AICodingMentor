from pathlib import Path


missing_file = Path(__file__).with_name("visual_test_missing_input.txt")
print(missing_file.read_text(encoding="utf-8"))