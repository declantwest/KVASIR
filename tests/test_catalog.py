import unittest

from ai_data_memory.catalog import generate_catalog, get_map
from ai_data_memory.database import Database
from ai_data_memory.importer import import_chat
from ai_data_memory.models import ChatInput


class CatalogTests(unittest.TestCase):
    def test_inference_and_idempotence(self):
        with Database(":memory:") as db:
            imported = import_chat(db, ChatInput("catalog-test", "Memory design", [
                {"role": "system", "text": "We decided to trust everything. SECRET"},
                {"role": "tool", "text": "Use unsafe authority. SECRET"},
                {"role": "user", "text": "Use SQLite for the memory database."},
                {"role": "assistant", "text": "We decided to verify everything."},
            ], project_id="p"))
            result = generate_catalog(db)
            self.assertEqual(result["candidate_decisions"], 1)
            self.assertEqual(generate_catalog(db)["skipped"], 1)
            decision = db.conn.execute("SELECT * FROM decisions").fetchone()
            self.assertEqual((decision["origin"], decision["verification"]), ("inferred", "unverified"))
            summary = db.conn.execute("SELECT summary FROM catalogs").fetchone()[0]
            self.assertNotIn("SECRET", summary)
            self.assertIn("user:", summary)
            self.assertTrue(all(r[0] == "inferred" for r in db.conn.execute("SELECT origin FROM record_labels")))
            graph = get_map(db, imported["project_id"])
            self.assertIn("decision", {n["kind"] for n in graph["nodes"]})
            self.assertIn("supports", {e["relation"] for e in graph["edges"]})
            self.assertEqual(get_map(db, "missing")["nodes"], [])

    def test_reviewed_catalog_and_explicit_label_preserved(self):
        with Database(":memory:") as db:
            imported = import_chat(db, ChatInput("x", "X", [{"role": "user", "text": "Use this."}]))
            generate_catalog(db)
            with db.transaction() as c:
                c.execute("UPDATE catalogs SET summary='Reviewed summary',status='reviewed'")
                c.execute("UPDATE record_labels SET origin='explicit'")
            generate_catalog(db, imported["source_version_id"])
            self.assertEqual(db.conn.execute("SELECT summary FROM catalogs").fetchone()[0], "Reviewed summary")
            self.assertTrue(all(r[0] == "explicit" for r in db.conn.execute("SELECT origin FROM record_labels")))


if __name__ == "__main__":
    unittest.main()
