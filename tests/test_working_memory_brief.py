import json
import unittest
from types import SimpleNamespace
from ai_data_memory.database import Database
from ai_data_memory.importer import import_chat
from ai_data_memory.models import ChatInput
from ai_data_memory.working_memory import extract_source,VERSION
from ai_data_memory.working_memory_brief import build_project_brief,get_project_brief
from ai_data_memory.service import save_memory

class BriefTests(unittest.TestCase):
    def setUp(self):
        self.db=Database(':memory:')
        self.messages=[dict(role='user',text='Use copper as Aurora marker. Never use glue. I want a working boat.',created_at='2026-01-01T10:00:00Z'),dict(role='assistant',text='I prefer brass connectors. Implemented the adapter.',created_at='2026-01-01T10:01:00Z')]
        self.imported=import_chat(self.db,ChatInput('brief-test','Synthetic brief',self.messages,project_id='fixture'))
        self.version=self.imported['source_version_id']
        self.pid=self.db.conn.execute('SELECT project_id FROM chats').fetchone()[0]
        extract_source(self.db,self.version)
    def tearDown(self):self.db.close()
    def entries(self,packet):return [r for rows in packet['sections'].values() for r in rows]
    def test_authority_and_sources(self):
        brief=build_project_brief(self.db,self.pid,max_chars=12000)
        self.assertTrue(brief['sections']['active_decisions'])
        self.assertEqual(brief['sections']['proposals'][0]['authority'],'assistant_suggestion')
        self.assertTrue(all(r['passage_id'] and r['source_version_id'] for r in self.entries(brief)))
        self.assertTrue(all(r['verification']=='unverified' for r in self.entries(brief)))
        self.assertEqual(brief['coverage']['sources_with_complete_extraction'],1)
    def test_readonly_no_ddl_and_size(self):
        self.db.conn.execute('PRAGMA query_only=ON')
        readonly=SimpleNamespace(conn=self.db.conn)
        for budget in (1200,1800,2000,6000):
            brief=get_project_brief(readonly,self.pid,max_chars=budget)
            self.assertLessEqual(len(json.dumps(brief,ensure_ascii=False)),budget)
        self.assertFalse(self.db.conn.execute("SELECT 1 FROM sqlite_master WHERE name='project_working_briefs'").fetchone())
    def test_cache_rebuilt_after_source_head_change(self):
        first=build_project_brief(self.db,self.pid)
        again=build_project_brief(self.db,self.pid)
        self.assertEqual(first,again)
        changed=self.messages+[dict(role='user',text='Actually change Aurora marker from copper to teal.',created_at='2026-02-01T10:00:00Z')]
        imported=import_chat(self.db,ChatInput('brief-test','Synthetic brief',changed,project_id='fixture'))
        extract_source(self.db,imported['source_version_id'])
        latest=build_project_brief(self.db,self.pid,max_chars=12000)
        self.assertNotEqual(first['fingerprint'],latest['fingerprint'])
        self.assertTrue(latest['sections']['recent_corrections'])
        self.assertNotIn('Use copper as Aurora marker.',[r['text'] for r in latest['sections']['active_decisions']])
    def test_conflicts_not_newest_wins(self):
        with self.db.transaction() as conn:
            conn.execute("UPDATE working_memory_records SET value='teal',subject='Aurora marker',predicate='choice',kind='decision',authority='user_statement',speaker='user' WHERE kind='constraint'")
        brief=build_project_brief(self.db,self.pid,max_chars=12000)
        self.assertTrue(brief['sections']['conflicts'])
        self.assertFalse(brief['sections']['active_decisions'])
    def test_explicit_save_memory_included(self):
        passage=self.db.conn.execute("SELECT id FROM passages WHERE source_version_id=? AND role='user'",(self.version,)).fetchone()[0]
        saved=save_memory(self.db,'Never use glue.',title='Glue restriction',passage_id=passage,origin='explicit',role='user')
        brief=build_project_brief(self.db,self.pid,max_chars=12000)
        self.assertTrue(any(r['id']==saved['decision_id'] and r['authority']=='user_decision' for r in self.entries(brief)))
    def test_coverage_ignores_obsolete_extractor(self):
        with self.db.transaction() as conn:
            conn.execute("UPDATE working_memory_runs SET extractor='obsolete-version'")
        brief=build_project_brief(self.db,self.pid,max_chars=12000)
        self.assertEqual(brief['coverage']['sources_with_complete_extraction'],0)
        self.assertEqual(brief['coverage']['sources_without_extraction'],1)
    def test_project_isolation(self):
        imported=import_chat(self.db,ChatInput('other','Other brief',[dict(role='user',text='I want a helicopter.')],project_id='other'))
        extract_source(self.db,imported['source_version_id'])
        brief=build_project_brief(self.db,self.pid,max_chars=12000)
        self.assertNotIn('helicopter',json.dumps(brief))

if __name__=='__main__':unittest.main()
