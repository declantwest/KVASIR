from datetime import datetime, timedelta, timezone
import json
import unittest

from ai_data_memory.database import Database
from ai_data_memory.service import save_memory
from ai_data_memory.workflow import begin_task, complete_task


class WorkflowTests(unittest.TestCase):
    def test_retrieve_before_reuse_stale_dynamic_and_missing(self):
        with Database(":memory:") as db:
            old = (datetime.now(timezone.utc) - timedelta(days=120)).isoformat()
            save_memory(db, "Copper conductor measurement was 12 units.", source_uri="note:measurement",
                        verification="fact_checked", evidence="Instrument record 42", verified_at=old)
            packet = begin_task(db, "copper measurement")
            self.assertEqual(packet["status"], "context_found")
            item = packet["context"][0]
            self.assertIn("Copper", item["match"]["text"])
            self.assertTrue(item["source"]["full_content_deferred"])
            self.assertEqual(item["reusable_claims"], [])
            self.assertIn("review_date_missing_or_old", item["claims_requiring_review"][0]["review_reasons"])
            now = datetime.now(timezone.utc).isoformat()
            save_memory(db, "Fresh software release measurement is 13 units.", source_uri="note:release",
                        verification="fact_checked", evidence="Release record 43", verified_at=now)
            stable = begin_task(db, "fresh software")
            self.assertTrue(stable["context"][0]["reusable_claims"])
            dynamic = begin_task(db, "fresh software", changing_topic=True)
            self.assertEqual(dynamic["context"][0]["reusable_claims"], [])
            self.assertEqual(begin_task(db, "unindexedquasar")["status"], "research_required")

    def test_save_result_retrieve_without_trust_promotion_and_atomic_rollback(self):
        with Database(":memory:") as db:
            result = complete_task(db, [{"text": "Use a copper connector for the prototype.",
                                        "source_uri": "note:prototype", "origin": "explicit", "role": "user"}],
                                   authorized=True)
            self.assertEqual(result["saved"][0]["verification"], "unverified")
            packet = begin_task(db, "copper connector")
            self.assertEqual(packet["status"], "context_found")
            self.assertEqual(packet["context"][0]["reusable_claims"], [])
            with self.assertRaises(ValueError):
                complete_task(db, [{"text": "atomicrollbacktoken", "source_uri": "note:atomic"},
                                   {"text": "bad", "source_uri": "invalid"}], authorized=True)
            self.assertEqual(begin_task(db, "atomicrollbacktoken")["status"], "research_required")
            with self.assertRaises(PermissionError):
                complete_task(db, [{"text": "unauthorized", "source_uri": "note:no"}])

    def test_user_preference_scope_and_compact_context(self):
        with Database(":memory:") as db:
            save_memory(db, "Save prototype files only in AI_Data_Memory.", source_uri="note:folder",
                        role="user", origin="explicit", verification="source_checked",
                        evidence="Exact user instruction", verified_at="2020-01-01T00:00:00+00:00")
            packet = begin_task(db, "prototype files", changing_topic=True)
            item = packet["context"][0]
            self.assertEqual(len(item["reusable_user_decisions"]), 1)
            self.assertEqual(item["reusable_claims"], [])
            self.assertEqual(item["reusable_user_decisions"][0]["verification"], "source_checked")
            self.assertNotIn("results", packet["retrieval"])
            self.assertNotIn("content", item["source"])
            self.assertNotIn("parsed_content", item["source"])
            self.assertNotIn("original_message", item["source"])
            self.assertNotIn("decisions", item["match"])
            self.assertLessEqual(len(json.dumps(packet, ensure_ascii=False)), 12000)
            for index in range(10):
                save_memory(db, "connector " + "x" * 1100, title=f"Large {index}", source_uri=f"note:large-{index}")
            bounded = begin_task(db, "connector", max_context_chars=3000)
            self.assertLessEqual(len(json.dumps(bounded, ensure_ascii=False)), 3000)
            self.assertGreater(bounded["retrieval"]["omitted_count"], 0)


if __name__ == "__main__":
    unittest.main()
