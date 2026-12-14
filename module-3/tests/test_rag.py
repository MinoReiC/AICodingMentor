import io
import unittest

import fitz
from docx import Document

from app.rag import RagService, build_scope_filter, chunk_text, extract_document_text, stable_chunk_id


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

    def test_extracts_pdf_pages_and_docx_paragraphs(self):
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

        self.assertIn("A PDF troubleshooting note.", pdf_pages[0]["text"])
        self.assertIn("A DOCX troubleshooting note.", docx_pages[0]["text"])

    def test_rejects_empty_or_unsupported_documents(self):
        with self.assertRaises(ValueError):
            extract_document_text("empty.pdf", b"")
        with self.assertRaises(ValueError):
            extract_document_text("guide.txt", b"plain text")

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


if __name__ == "__main__":
    unittest.main()
