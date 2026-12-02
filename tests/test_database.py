import sqlite3
import unittest

from ai_data_memory.database import Database


class DatabaseTests(unittest.TestCase):
    def test_schema_foreign_keys_and_fts_trigger(self):
        with Database(":memory:") as db:
            c = db.conn
            with db.transaction():
                c.execute("INSERT INTO sources VALUES ('s',NULL,'test://s','note','2026-01-01T00:00:00Z')")
                c.execute("INSERT INTO source_versions VALUES ('v','s','h','battery choice','2026-01-01T00:00:00Z',NULL,'{}')")
                c.execute("INSERT INTO passages VALUES ('p','v',0,'user','battery choice','message:0',NULL)")
            self.assertEqual(c.execute("SELECT count(*) FROM passages_fts WHERE passages_fts MATCH ?", ('battery',)).fetchone()[0], 1)
            with self.assertRaises(sqlite3.IntegrityError):
                c.execute("INSERT INTO passages VALUES ('bad','missing',0,'user','bad','x',NULL)")
            c.execute("DELETE FROM passages WHERE id='p'")
            self.assertEqual(c.execute("SELECT count(*) FROM passages_fts WHERE passages_fts MATCH 'battery'").fetchone()[0], 0)
            self.assertEqual(db.integrity_check()["integrity"], "ok")

    def test_nested_rollback_preserves_outer_work(self):
        with Database(":memory:") as db:
            with db.transaction() as c:
                c.execute("INSERT INTO projects VALUES ('a','A','','x','x')")
                with self.assertRaises(ValueError):
                    with db.transaction():
                        c.execute("INSERT INTO projects VALUES ('b','B','','x','x')")
                        raise ValueError("rollback inner")
            self.assertEqual([r[0] for r in c.execute("SELECT id FROM projects")], ["a"])

    def test_path_escape_rejected(self):
        with self.assertRaises(ValueError):
            Database("../forbidden.sqlite")

    def test_evidence_and_head_constraints(self):
        with Database(":memory:") as db:
            c = db.conn
            c.execute("INSERT INTO sources VALUES ('s',NULL,'test://s','note','x')")
            c.execute("INSERT INTO sources VALUES ('other',NULL,'test://other','note','x')")
            c.execute("INSERT INTO source_versions VALUES ('v','s','h','content','x',NULL,'{}')")
            c.execute("INSERT INTO passages VALUES ('p','v',0,'user','content','x',NULL)")
            for evidence in (None, "", "   "):
                with self.assertRaises(sqlite3.IntegrityError):
                    c.execute("""INSERT INTO decisions(id,source_version_id,passage_id,text,origin,
                        verification,evidence,verified_at,created_at)
                        VALUES ('d','v','p','claim','explicit','fact_checked',?,'x','x')""", (evidence,))
            with self.assertRaises(sqlite3.IntegrityError):
                c.execute("INSERT INTO source_heads VALUES ('other','v','x')")
            c.execute("INSERT INTO source_heads VALUES ('s','v','x')")
            with self.assertRaises(sqlite3.IntegrityError):
                c.execute("UPDATE source_heads SET source_id='other'")
            c.execute("INSERT INTO labels VALUES ('subject','shared','subject')")
            c.execute("INSERT INTO labels VALUES ('keyword','shared','keyword')")
            with self.assertRaises(sqlite3.IntegrityError):
                c.execute("INSERT INTO labels VALUES ('duplicate','shared','keyword')")


if __name__ == "__main__":
    unittest.main()
