import hashlib
import json
import unittest

from ai_data_memory.database import Database
from ai_data_memory.embedding_preparation import prepare_passage, prepare_text
from ai_data_memory.importer import import_chat
from ai_data_memory.models import ChatInput


class PreparationTests(unittest.TestCase):
    def test_vague_reference_preserves_roles_and_source(self):
        with Database(":memory:") as db:
            imported = import_chat(db, ChatInput("context-test", "Invoice layout", [
                {"id": "a", "role": "user", "text": "Make the invoice headers blue."},
                {"id": "b", "role": "assistant", "text": "I can apply the blue header style to this invoice."},
                {"id": "c", "role": "user", "text": "Apply that change to the others.",
                 "created_at": "2026-11-04T15:00:00+00:00"}], project_id="billing"))
            row = db.conn.execute("SELECT * FROM passages WHERE source_version_id=? ORDER BY ordinal DESC",
                                  (imported["source_version_id"],)).fetchone()
            prepared = prepare_passage(db, row["id"])[0]
            self.assertIn("invoice headers blue", prepared["embedded_text"])
            self.assertIn("[assistant]", prepared["embedded_text"])
            self.assertIn("Passage [user]", prepared["embedded_text"])
            self.assertEqual(prepared["original_text"], "Apply that change to the others.")
            self.assertEqual(prepared["source_version_id"], imported["source_version_id"])
            self.assertEqual(prepared["project_id"], imported["project_id"])
            self.assertEqual(prepared["created_at"], "2026-11-04T15:00:00+00:00")
            self.assertEqual(prepare_passage(db, row["id"])[0], prepared)

    def test_partition_is_lossless_and_context_is_filtered(self):
        text = "Long material with whitespace.\n" * 150
        passage = {"id": "p", "text": text, "source_version_id": "v", "source_id": "s",
                   "project_id": "project", "ordinal": 3, "role": "user"}
        neighbors = [{**passage, "id": "foreign", "source_version_id": "old", "ordinal": 1,
                      "text": "secret unrelated old correction"},
                     {**passage, "id": "future", "ordinal": 4, "text": "future assertion"},
                     {**passage, "id": "valid", "ordinal": 2, "text": "relevant preceding context"}]
        prepared = prepare_text(passage, neighbors=neighbors)
        self.assertEqual("".join(part["original_text"] for part in prepared), text)
        for part in prepared:
            self.assertEqual(text[part["start_char"]:part["end_char"]], part["original_text"])
            self.assertLessEqual(len(part["original_text"]), 600)
            self.assertNotIn("secret unrelated", part["embedded_text"])
            self.assertNotIn("future assertion", part["embedded_text"])
            self.assertEqual(part["context_passage_ids"], ["valid"])
            self.assertEqual(part["text_hash"], hashlib.sha256(part["embedded_text"].encode()).hexdigest())

    def test_corrected_version_does_not_receive_old_context(self):
        with Database(":memory:") as db:
            before = import_chat(db, ChatInput("same", "Correction", [
                {"role": "user", "text": "Old secret context"},
                {"role": "user", "text": "Do that."}]))
            after = import_chat(db, ChatInput("same", "Correction", [
                {"role": "user", "text": "Corrected blue invoice instruction"},
                {"role": "user", "text": "Do that."}]))
            row = db.conn.execute("SELECT id FROM passages WHERE source_version_id=? ORDER BY ordinal DESC",
                                  (after["source_version_id"],)).fetchone()
            item = prepare_passage(db, row[0])[0]
            self.assertIn("Corrected blue", item["embedded_text"])
            self.assertNotIn("Old secret", item["embedded_text"])
            old = json.loads(db.conn.execute("SELECT content FROM source_versions WHERE id=?",
                                            (before["source_version_id"],)).fetchone()[0])
            self.assertEqual(old["messages"][0]["text"], "Old secret context")

    def test_unknown_and_empty(self):
        self.assertEqual(prepare_text({"id": "p", "source_version_id": "v", "text": "  "}), [])
        with Database(":memory:") as db:
            with self.assertRaises(KeyError):
                prepare_passage(db, "unknown")


if __name__ == "__main__":
    unittest.main()
