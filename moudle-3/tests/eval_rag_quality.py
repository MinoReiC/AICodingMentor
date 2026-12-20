"""Evaluate RAG retrieval precision@5 against SRS NFR-AI-03 (>= 0.6)."""

import json
from pathlib import Path
import sys

MODULE_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(MODULE_ROOT))

from app.rag import rag_service

EVAL_CASES = [
    {
        "name": "python_index_error",
        "language": "python",
        "query": "Python IndexError: list index out of range for i in range(len(arr) + 1)",
        "expected_lang": "python",
        "keywords": ["indexerror", "range(len", "off-by-one", "index", "boundary", "empty"],
    },
    {
        "name": "python_key_error",
        "language": "python",
        "query": "Python KeyError accessing missing dictionary key mapping[key]",
        "expected_lang": "python",
        "keywords": ["keyerror", "dictionary", "mapping.get", "key", "python"],
    },
    {
        "name": "python_none_attribute_error",
        "language": "python",
        "query": "Python AttributeError: 'NoneType' object has no attribute",
        "expected_lang": "python",
        "keywords": ["attributeerror", "nonetype", "none", "return", "python"],
    },
    {
        "name": "python_zero_division",
        "language": "python",
        "query": "Python ZeroDivisionError division by zero sum(nums) / len(nums) empty list",
        "expected_lang": "python",
        "keywords": ["zerodivisionerror", "zero", "denominator", "empty", "python"],
    },
    {
        "name": "java_null_pointer",
        "language": "java",
        "query": "Java NullPointerException Spring Boot service dependency injection null reference",
        "expected_lang": "java",
        "keywords": ["nullpointerexception", "null", "spring", "autowired", "java"],
    },
    {
        "name": "java_index_out_of_bounds",
        "language": "java",
        "query": "Java IndexOutOfBoundsException ArrayIndexOutOfBoundsException list.size()",
        "expected_lang": "java",
        "keywords": ["indexoutofboundsexception", "size()", "off-by-one", "java"],
    },
    {
        "name": "java_arithmetic_number_format",
        "language": "java",
        "query": "Java ArithmeticException / by zero Integer.parseInt NumberFormatException",
        "expected_lang": "java",
        "keywords": ["arithmeticexception", "numberformatexception", "parseint", "java"],
    },
    {
        "name": "cpp_vector_bounds",
        "language": "cpp",
        "query": "C++ std::vector out of bounds operator[] segmentation fault SIGSEGV",
        "expected_lang": "cpp",
        "keywords": ["vector", "out-of-bounds", "sigsegv", ".at(", "c++", "cpp"],
    },
    {
        "name": "cpp_null_dangling_pointer",
        "language": "cpp",
        "query": "C++ nullptr dereference dangling pointer use-after-free AddressSanitizer",
        "expected_lang": "cpp",
        "keywords": ["nullptr", "dangling", "use-after-free", "unique_ptr", "sanitizer", "c++"],
    },
    {
        "name": "cpp_signed_unsigned",
        "language": "cpp",
        "query": "C++ signed unsigned size_t underflow infinite loop uninitialized variable",
        "expected_lang": "cpp",
        "keywords": ["size_t", "unsigned", "uninitialized", "overflow", "c++"],
    },
    {
        "name": "js_undefined_typeerror",
        "language": "javascript",
        "query": "JavaScript TypeError: Cannot read properties of undefined null optional chaining",
        "expected_lang": "javascript",
        "keywords": ["typeerror", "undefined", "null", "optional chaining", "javascript"],
    },
    {
        "name": "js_async_promise",
        "language": "javascript",
        "query": "JavaScript async await unhandled Promise rejection race condition",
        "expected_lang": "javascript",
        "keywords": ["async", "await", "promise", "rejection", "javascript"],
    },
]


def is_relevant_chunk(chunk: dict, expected_lang: str, keywords: list[str]) -> bool:
    meta_lang = str(chunk["metadata"].get("programming_language") or "").lower()
    text = f"{chunk['metadata'].get('file_name', '')}\n{chunk['text']}".lower()
    keyword_match = any(kw in text for kw in keywords)
    lang_match = meta_lang in {expected_lang, "plaintext"}
    return keyword_match and lang_match


def evaluate() -> dict:
    rag_service.initialize()
    case_results = []
    precisions = []
    for case in EVAL_CASES:
        chunks = rag_service.search(
            query=case["query"],
            user_id=None,
            use_user_docs=False,
            top_k=5,
            language=case["language"],
        )
        relevant_hits = sum(
            1 for c in chunks if is_relevant_chunk(c, case["expected_lang"], case["keywords"])
        )
        denom = len(chunks) if chunks else 1
        p_at_5 = relevant_hits / max(1, min(5, denom))
        precisions.append(p_at_5)
        case_results.append(
            {
                "name": case["name"],
                "retrieved": len(chunks),
                "relevant": relevant_hits,
                "precision_at_5": round(p_at_5, 3),
                "top_files": [c["metadata"].get("file_name") for c in chunks],
            }
        )

    mean_p5 = sum(precisions) / len(precisions)
    report = {
        "total_cases": len(EVAL_CASES),
        "mean_precision_at_5": round(mean_p5, 4),
        "threshold": 0.6,
        "passed": mean_p5 >= 0.6,
        "cases": case_results,
    }
    return report


if __name__ == "__main__":
    result = evaluate()
    print(json.dumps(result, ensure_ascii=False, indent=2))
    if not result["passed"]:
        raise SystemExit(1)
