import unittest

from ai_data_memory.database import Database
from ai_data_memory.importer import import_chat, import_payload, normalize_chat
from ai_data_memory.models import ChatInput


class ImporterTests(unittest.TestCase):
    def setUp(self):
        self.db = Database(":memory:")

    def tearDown(self):
        self.db.close()

    def chat(self, text="Use SQLite for local memory."):
        return ChatInput("test-chat", "Memory design", [{"id": "m1", "role": "user", "text": text}], project_id="memory")

    def test_deduplication_and_reversion(self):
        first = import_chat(self.db, self.chat())
        self.assertEqual(import_chat(self.db, self.chat())["status"], "unchanged")
        second = import_chat(self.db, self.chat("Use local full-text search."))
        self.assertNotEqual(first["source_version_id"], second["source_version_id"])
        reverted = import_chat(self.db, self.chat())
        self.assertEqual(reverted["source_version_id"], first["source_version_id"])
        self.assertEqual(reverted["status"], "imported")
        self.assertEqual(self.db.conn.execute("SELECT count(*) FROM source_versions").fetchone()[0], 2)
        self.assertEqual(self.db.conn.execute("SELECT source_version_id FROM source_heads").fetchone()[0], first["source_version_id"])
        self.assertEqual(self.db.conn.execute("SELECT count(*) FROM passages_fts WHERE passages_fts MATCH 'SQLite'").fetchone()[0], 1)
        self.db.integrity_check()

    def test_partial_import_and_ledger(self):
        report = import_payload(self.db, [self.chat(), {"external_id": "bad", "title": "Bad", "messages": [{"text": 42}]}])
        self.assertEqual((report["status"], report["imported"], report["failed"]), ("partial", 1, 1))
        self.assertEqual(self.db.conn.execute("SELECT count(*) FROM chats").fetchone()[0], 1)
        self.assertEqual(self.db.conn.execute("SELECT count(*) FROM import_items").fetchone()[0], 2)

    def test_active_chatgpt_branch_and_source_text(self):
        def message(text, role="user"):
            return {"id": text, "author": {"role": role}, "content": {"parts": [text]}}
        raw = {"id": "c1", "title": "Export", "current_node": "chosen", "mapping": {
            "root": {"parent": None, "message": None},
            "question": {"parent": "root", "message": message("Question")},
            "chosen": {"parent": "question", "message": message("Chosen\n  answer", "assistant")},
            "abandoned": {"parent": "question", "message": message("Wrong branch", "assistant")}}}
        chat = normalize_chat(raw)
        self.assertEqual([m["text"] for m in chat.messages], ["Question", "Chosen\n  answer"])
        report = import_payload(self.db, [raw])
        self.assertEqual(report["imported"], 1)
        version = self.db.conn.execute("SELECT content FROM source_versions").fetchone()[0]
        self.assertIn("Chosen\\n  answer", version)
        self.assertNotIn("Wrong branch", version)

    def test_chunking_long_message_retains_original(self):
        original = "  important\n" * 500
        result = import_chat(self.db, self.chat(original))
        passages = self.db.conn.execute("SELECT text FROM passages WHERE source_version_id=?", (result["source_version_id"],)).fetchall()
        self.assertGreater(len(passages), 1)
        self.assertTrue(all(len(p[0]) <= 1200 for p in passages))
        import json
        source = json.loads(self.db.conn.execute("SELECT content FROM source_versions").fetchone()[0])
        self.assertEqual(source["messages"][0]["text"], original)

    def test_older_dated_export_does_not_replace_current_head(self):
        current = ChatInput("dated", "Current title", [{"role": "user", "text": "newer source"}],
                            updated_at="2026-10-20T00:00:00+00:00", metadata={"current": True})
        old = ChatInput("dated", "Obsolete title", [{"role": "user", "text": "older source"}],
                        updated_at="2026-10-10T00:00:00+00:00")
        first = import_chat(self.db, current)
        historical = import_chat(self.db, old)
        self.assertTrue(historical["stale_observation"])
        self.assertFalse(historical["promoted_to_current"])
        self.assertEqual(self.db.conn.execute("SELECT source_version_id FROM source_heads").fetchone()[0], first["source_version_id"])
        self.assertEqual(self.db.conn.execute("SELECT title FROM chats").fetchone()[0], "Current title")
        self.assertEqual(self.db.conn.execute("SELECT count(*) FROM source_versions").fetchone()[0], 2)
        self.assertEqual(import_chat(self.db, old)["status"], "unchanged")

    def test_connected_text_snapshot_preserves_dates_and_partial_coverage(self):
        raw={"thread":{"id":"snapshot","title":"Connected fixture","kind":"codex"},
             "page":{"order":"newest_first","hasMore":False,"nextCursor":None},
             "turns":[{"id":"turn","startedAt":1793657237,"items":[
                 {"type":"userMessage","id":"u","text":"A dated user message."},
                 {"type":"agentMessage","id":"a","text":"A dated assistant message.",
                  "createdAt":"2026-11-02T22:08:00+00:00"},
                 {"type":"commandExecution","text":"This must remain omitted."}]}]}
        chat=normalize_chat(raw)
        self.assertEqual(len(chat.messages),2)
        self.assertEqual(chat.messages[0]['created_at'],'2026-11-02T22:07:17+00:00')
        self.assertEqual(chat.messages[1]['created_at'],'2026-11-02T22:08:00+00:00')
        self.assertTrue(chat.metadata['partial'])
        self.assertTrue(chat.metadata['text_turn_pagination_complete'])
        self.assertTrue(chat.metadata['limitations'])
        raw['page']['hasMore']=True
        raw['page']['nextCursor']='older-turns'
        chat=normalize_chat(raw)
        self.assertFalse(chat.metadata['text_turn_pagination_complete'])
        self.assertEqual(chat.metadata['next_cursor'],'older-turns')


if __name__ == "__main__":
    unittest.main()
