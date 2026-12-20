import asyncio
import unittest

from app.ai import AIRequestTimeout
from app.diagnosis import _filter_reference_ids, _processing_deadline, _resolve_reference_ids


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


class ProcessingDeadlineTests(unittest.IsolatedAsyncioTestCase):
    async def test_deadline_is_reported_as_ai_timeout(self):
        with self.assertRaises(AIRequestTimeout):
            async with _processing_deadline(0.001):
                await asyncio.sleep(0.01)


if __name__ == "__main__":
    unittest.main()
