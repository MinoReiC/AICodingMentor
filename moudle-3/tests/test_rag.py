import io
import sys
import unittest
from pathlib import Path
from unittest.mock import patch

import fitz
from docx import Document

from app.rag import (
    RagService,
    _HashedLexicalEmbedder,
    _chunk_page_with_sections,
    build_scope_filter,
    chunk_text,
    extract_document_text,
    stable_chunk_id,
)


class RagUtilityTests(unittest.TestCase):
    def test_user_scope_includes_global_and_only_matching_user(self):
        scope_filter = build_scope_filter(use_user_docs=True, user_id="user-1")

        self.assertEqual(
            scope_filter,
            {
                "$or": [
                    {"scope": "GLOBAL"},
                    {"$and": [{"scope": "USER"}, {"user_id": "user-1"}]},
                ]
            },
        )

    def test_missing_user_identity_never_queries_user_documents(self):
        self.assertEqual(
            build_scope_filter(use_user_docs=True, user_id=None),
            {"scope": "GLOBAL"},
        )
        self.assertEqual(
            build_scope_filter(use_user_docs=False, user_id="user-1"),
            {"scope": "GLOBAL"},
        )

    def test_chunking_is_bounded_and_stable_ids_are_document_version_specific(self):
        chunks = chunk_text("A" * 1400, chunk_size=600, chunk_overlap=80)

        self.assertGreater(len(chunks), 1)
        self.assertTrue(all(0 < len(chunk) <= 600 for chunk in chunks))
        self.assertEqual(stable_chunk_id("doc-1", "version-a", 0), stable_chunk_id("doc-1", "version-a", 0))
        self.assertNotEqual(stable_chunk_id("doc-1", "version-a", 0), stable_chunk_id("doc-1", "version-b", 0))

    def test_extracts_pdf_docx_markdown_and_text_documents(self):
        pdf = fitz.open()
        page = pdf.new_page()
        page.insert_text((72, 72), "A PDF troubleshooting note.")
        pdf_bytes = pdf.tobytes()
        pdf.close()

        document = Document()
        document.add_paragraph("A DOCX troubleshooting note.")
        docx_buffer = io.BytesIO()
        document.save(docx_buffer)

        pdf_pages = extract_document_text("guide.pdf", pdf_bytes)
        docx_pages = extract_document_text("guide.docx", docx_buffer.getvalue())
        md_pages = extract_document_text("rules.md", "# Business Rules\nVIP discount <= 15%".encode("utf-8"))
        txt_pages = extract_document_text("notes.txt", b"Order cancelled total must be 0")

        self.assertIn("A PDF troubleshooting note.", pdf_pages[0]["text"])
        self.assertIn("A DOCX troubleshooting note.", docx_pages[0]["text"])
        self.assertIn("VIP discount", md_pages[0]["text"])
        self.assertIn("Order cancelled", txt_pages[0]["text"])

    def test_rejects_empty_or_unsupported_documents(self):
        with self.assertRaises(ValueError):
            extract_document_text("empty.pdf", b"")
        with self.assertRaises(ValueError):
            extract_document_text("binary.exe", b"MZ\x90\x00binary")
        with self.assertRaises(ValueError):
            extract_document_text("bad.md", b"\x00\x01\x02")

    def test_reranker_prioritizes_matching_language_and_keywords_and_dedupes(self):
        class FakeCollection:
            def count(self):
                return 3

            def query(self, **_kwargs):
                return {
                    "ids": [["c1", "c2", "c3"]],
                    "documents": [[
                        "Java NullPointerException occurs when dereferencing null.",
                        "Python IndexError: list index out of range in range(len(arr) + 1).",
                        "Python IndexError: list index out of range in range(len(arr) + 1).",
                    ]],
                    "metadatas": [[
                        {"document_id": "seed:java", "file_name": "java-debugging.md", "page": 1, "scope": "GLOBAL", "programming_language": "java"},
                        {"document_id": "seed:python", "file_name": "python-debugging.md", "page": 1, "scope": "GLOBAL", "programming_language": "python"},
                        {"document_id": "seed:python", "file_name": "python-debugging.md", "page": 1, "scope": "GLOBAL", "programming_language": "python"},
                    ]],
                    "distances": [[0.25, 0.30, 0.31]],
                }

        service = RagService()
        service._ready = True
        service._collection = FakeCollection()
        service._encode = lambda texts: [[0.1, 0.2]]

        results = service.search(
            query="Python IndexError: list index out of range",
            user_id=None,
            use_user_docs=False,
            top_k=4,
            language="python",
        )

        self.assertEqual(len(results), 2)
        self.assertEqual(results[0]["chunk_id"], "c2")
        self.assertGreater(results[0]["relevance"], results[1]["relevance"])

    def test_business_docs_mode_filters_selected_ids_and_reserves_user_chunks(self):
        seen_wheres = []

        class FakeCollection:
            def count(self):
                return 4

            def query(self, **kwargs):
                where = kwargs.get("where")
                seen_wheres.append(where)
                if where and any("USER" in str(v) for v in ([where] if not isinstance(where, dict) else where.values())):
                    return {
                        "ids": [["u1", "u2"]],
                        "documents": [[
                            "VIP discount under 1,000,000 VND must be 10%, max total discount 30%.",
                            "Cancelled orders must return total 0 VND with no shipping fee.",
                        ]],
                        "metadatas": [[
                            {"document_id": "doc-vip", "file_name": "order_rules.md", "page": 1, "scope": "USER", "programming_language": "plaintext"},
                            {"document_id": "doc-vip", "file_name": "order_rules.md", "page": 1, "scope": "USER", "programming_language": "plaintext"},
                        ]],
                        "distances": [[0.52, 0.55]],
                    }
                return {
                    "ids": [["g1", "g2"]],
                    "documents": [[
                        "Python def function parameters.",
                        "Python loop bounds.",
                    ]],
                    "metadatas": [[
                        {"document_id": "seed:python", "file_name": "python-debugging.md", "page": 1, "scope": "GLOBAL", "programming_language": "python"},
                        {"document_id": "seed:python", "file_name": "python-debugging.md", "page": 1, "scope": "GLOBAL", "programming_language": "python"},
                    ]],
                    "distances": [[0.20, 0.25]],
                }

        service = RagService()
        service._ready = True
        service._collection = FakeCollection()
        service._encode = lambda texts: [[0.1, 0.2]]

        results = service.search(
            query="Kiểm tra calculate_order_total theo quy tắc nghiệp vụ",
            user_id="user-1",
            use_user_docs=True,
            top_k=3,
            language="python",
            selected_document_ids=["doc-vip"],
            analysis_mode="BUSINESS_DOCS",
        )

        self.assertEqual(
            seen_wheres[0],
            {"$and": [{"scope": "USER"}, {"user_id": "user-1"}, {"document_id": "doc-vip"}]},
        )
        user_chunks = [r for r in results if r["metadata"].get("scope") == "USER"]
        self.assertGreaterEqual(len(user_chunks), 2)

    def test_hashed_lexical_embedder_falls_back_when_sentence_transformers_is_missing(self):
        service = RagService()
        with patch.dict(sys.modules, {"sentence_transformers": None}):
            embedder = service._load_embedder("sentence-transformers/all-MiniLM-L6-v2", Path("."))

        self.assertIsInstance(embedder, _HashedLexicalEmbedder)
        vectors = embedder.encode(
            [
                "Python IndexError: list index out of range",
                "Java NullPointerException when dereferencing null",
            ]
        ).tolist()
        self.assertEqual(len(vectors), 2)
        self.assertEqual(len(vectors[0]), _HashedLexicalEmbedder.dimension)
        self.assertAlmostEqual(sum(value * value for value in vectors[0]), 1.0, places=5)
        query = embedder.encode(["Python IndexError list index out of range"]).tolist()[0]
        python_similarity = sum(a * b for a, b in zip(query, vectors[0]))
        java_similarity = sum(a * b for a, b in zip(query, vectors[1]))
        self.assertGreater(python_similarity, java_similarity)

    def test_chunk_page_with_sections_and_overview_preserves_reading_order(self):
        chunks = _chunk_page_with_sections(
            "# Muc 1: Giam gia VIP\nKhach VIP giam 10% cho don hop le.\n\n## Muc 2: Don huy\nDon huy tra ve 0 VND.\n",
            chunk_size=45,
            chunk_overlap=0,
        )
        self.assertGreaterEqual(len(chunks), 2)
        self.assertIn("Giam gia VIP", chunks[0]["section_title"])
        self.assertIn("Don huy", chunks[-1]["section_title"])
        self.assertEqual([c["chunk_index"] for c in chunks], list(range(len(chunks))))

        class FakeOverviewCollection:
            def get(self, **_kwargs):
                return {
                    "ids": ["u2", "u1", "u0"],
                    "documents": [
                        "Phan 2: Ngoai le don huy tra 0 VND.",
                        "Phan 1b: Gioi han toi da 30%.",
                        "Phan 1a: Giam gia VIP co ban.",
                    ],
                    "metadatas": [
                        {"document_id": "doc-vip", "file_name": "srs.md", "page": 2, "chunk_index": 0, "section_title": "Muc 2: Don huy"},
                        {"document_id": "doc-vip", "file_name": "srs.md", "page": 1, "chunk_index": 1, "section_title": "Muc 1: Giam gia"},
                        {"document_id": "doc-vip", "file_name": "srs.md", "page": 1, "chunk_index": 0, "section_title": "Muc 1: Giam gia"},
                    ],
                }

        service = RagService()
        service._ready = True
        service._collection = FakeOverviewCollection()

        overview = service.get_user_document_overview(
            user_id="user-1",
            selected_document_ids=["doc-vip"],
            exclude_chunk_ids={"u0"},
            max_chars=500,
        )
        self.assertEqual([item["chunk_id"] for item in overview], ["u1", "u2"])
        self.assertEqual(overview[0]["metadata"]["section_title"], "Muc 1: Giam gia")


if __name__ == "__main__":
    unittest.main()
