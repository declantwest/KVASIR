import unittest

from ai_data_memory.catalog import generate_catalog
from ai_data_memory.database import Database
from ai_data_memory.importer import import_chat
from ai_data_memory.models import ChatInput, utc_now
from ai_data_memory.search import read_source, search_memory


class SearchTests(unittest.TestCase):
    def setUp(self):
        self.db = Database(":memory:")

    def tearDown(self):
        self.db.close()

    def chat(self, external_id, text, project="memory", title="Test", metadata=None):
        return import_chat(self.db, ChatInput(external_id, title,
            [{"role": "user", "text": text}], project_id=project, metadata=metadata or {}))

    def test_known_question_project_and_unknown(self):
        self.chat("one", "The local memory database uses SQLite and FTS5.")
        self.chat("two", "SQLite appears in another project.", project="coursework")
        result = search_memory(self.db, "What database does memory use?", project_id="memory")
        self.assertEqual(result["status"], "found")
        self.assertEqual(len(result["results"]), 1)
        self.assertIn("SQLite", result["results"][0]["text"])
        self.assertFalse(result["results"][0]["verified"])
        self.assertEqual(search_memory(self.db, "quasar neutrino")['status'], "no_match")
        self.assertEqual(search_memory(self.db, '" OR * ()')['status'], "no_match")

    def test_current_history_reversion_and_exact_source(self):
        old = self.chat("one", "  purple\n  theme ")
        new = self.chat("one", "green theme")
        self.assertEqual(search_memory(self.db, "purple")["status"], "no_match")
        result = search_memory(self.db, "purple", include_history=True)["results"][0]
        self.assertTrue(result["historical"])
        original = read_source(self.db, result["passage_id"])
        self.assertEqual(original["original_message"]["text"], "  purple\n  theme ")
        self.assertEqual(read_source(self.db, new["source_id"])["source_version_id"], new["source_version_id"])
        self.chat("one", "  purple\n  theme ")
        self.assertEqual(search_memory(self.db, "purple")["results"][0]["source_version_id"], old["source_version_id"])
        self.assertEqual(read_source(self.db, "does-not-exist")["status"], "not_found")

    def decision(self, name, imported, passage, verification="fact_checked", valid_until=None, supersedes=None):
        now = utc_now()
        self.db.conn.execute("""INSERT INTO decisions
            (id,source_version_id,passage_id,project_id,text,origin,verification,evidence,verified_at,valid_until,created_at,supersedes_id)
            VALUES (?,?,?,?,?,'explicit',?,?,?,?,?,?)""",
            (name, imported["source_version_id"], passage, imported["project_id"], name,
             verification, "test evidence", now, valid_until, now, supersedes))

    def test_verified_filter_expiry_and_supersession(self):
        imported = import_chat(self.db, ChatInput("one", "Preferences", [
            {"role": "user", "text": "purple choice"},
            {"role": "user", "text": "green choice"},
            {"role": "assistant", "text": "stale measurement"},
            {"role": "assistant", "text": "fresh measurement"}]))
        passages = [r[0] for r in self.db.conn.execute("SELECT id FROM passages ORDER BY ordinal")]
        self.decision("old", imported, passages[0])
        self.decision("new", imported, passages[1], verification="source_checked", supersedes="old")
        self.decision("expired", imported, passages[2], valid_until="2020-01-01T00:00:00+00:00")
        self.decision("fresh", imported, passages[3], valid_until="2099-01-01T00:00:00+00:00")
        old = search_memory(self.db, "purple")["results"][0]
        self.assertTrue(old["has_superseded_decisions"])
        self.assertFalse(old["decisions"][0]["active"])
        self.assertEqual(search_memory(self.db, "purple", verified_only=True)["status"], "no_match")
        self.assertEqual(search_memory(self.db, "green", verified_only=True)["status"], "no_match")
        self.assertEqual(search_memory(self.db, "stale", verified_only=True)["status"], "no_match")
        self.assertTrue(search_memory(self.db, "fresh", verified_only=True)["results"][0]["verified"])

    def test_metadata_match_partial_coverage_and_unicode(self):
        imported = self.chat("one", "A café has searchable Unicode text.", title="Bluetooth component", metadata={"partial": True})
        generate_catalog(self.db)
        result = search_memory(self.db, "Bluetooth")["results"][0]
        self.assertEqual(result["match_basis"], "title_catalog_or_label")
        self.assertTrue(result["partial_source"])
        self.assertEqual(search_memory(self.db, "café")["status"], "found")
        self.assertTrue(read_source(self.db, imported["source_id"])["partial_source"])

    def test_source_pagination_and_claim_scope(self):
        imported = self.chat("one", "source " * 2000)
        first = read_source(self.db, imported["source_id"], max_chars=100)
        self.assertEqual(len(first["content"]), 100)
        self.assertEqual(first["next_offset"], 100)
        self.assertIsNone(first["parsed_content"])
        pieces, offset = [], 0
        while True:
            page = read_source(self.db, imported["source_id"], max_chars=400, offset=offset)
            pieces.append(page["content"])
            if page["next_offset"] is None:
                break
            offset = page["next_offset"]
        original = self.db.conn.execute("SELECT content FROM source_versions").fetchone()[0]
        self.assertEqual("".join(pieces), original)
        with self.assertRaises(ValueError):
            read_source(self.db, imported["source_id"], offset=-1)


if __name__ == "__main__":
    unittest.main()
