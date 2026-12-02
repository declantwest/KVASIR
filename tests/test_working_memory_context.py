import json
from pathlib import Path
import sqlite3
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import patch
from ai_data_memory.database import Database
from ai_data_memory.importer import import_chat
from ai_data_memory.models import ChatInput, ROOT
from ai_data_memory.working_memory import extract_source
from ai_data_memory.working_memory_context import build_task_context, attach_task_context, ActivityRecorder

class TaskContextTests(unittest.TestCase):
    def setUp(self):
        self.db=Database(':memory:')
        self.a=import_chat(self.db,ChatInput('context-a','Boat connector',[
            dict(role='user',text='I choose copper for boat connector.',created_at='2026-11-01T10:00:00Z'),
            dict(role='assistant',text='I suggest gold for boat connector.',created_at='2026-11-01T10:01:00Z'),
            dict(role='user',text='Change boat connector from copper to steel.',created_at='2026-11-02T10:00:00Z')],project_id='context-fixture'))
        self.b=import_chat(self.db,ChatInput('context-b','Boat connector other project',[
            dict(role='user',text='I choose platinum for boat connector.',created_at='2026-11-03T10:00:00Z')],project_id='other-fixture'))
        extract_source(self.db,self.a['source_version_id'])
    def tearDown(self):self.db.close()
    def test_project_isolation_and_current_correction(self):
        packet=build_task_context(self.db,'Which boat connector did I choose?',self.a['project_id'],max_context_chars=12000)
        self.assertTrue(all(x['project_id']==self.a['project_id'] for x in packet['evidence']+packet['memories']))
        self.assertNotIn('platinum',json.dumps(packet).lower())
        self.assertTrue(any('steel' in m['text'] for m in packet['memories']))
        self.assertFalse(any(m['text']=='I choose copper for boat connector.' for m in packet['memories']))
        self.assertTrue(packet['corrections'])
        self.assertTrue(any(any(s['status']=='superseded' for s in e.get('working_memory_states',[])) for e in packet['evidence']))
    def test_short_answer_uses_neighboring_question_context(self):
        imported=import_chat(self.db,ChatInput('context-qa','Orbital status',[
            dict(role='assistant',text='How often should orbital status sync?'),
            dict(role='user',text='Only on weekends.')],project_id='qa-fixture'))
        packet=build_task_context(self.db,'What did I decide about orbital status syncing?',imported['project_id'])
        self.assertTrue(any(e['role']=='user' and 'Only on weekends.' in e['text'] for e in packet['evidence']))
    def test_total_default_json_budget_and_policy_preserved(self):
        packet=build_task_context(self.db,'boat connector '*60,self.a['project_id'],max_context_chars=1800)
        self.assertLessEqual(len(json.dumps(packet,ensure_ascii=False)),1800)
        legacy=dict(status='context_found',changing_topic=True,max_age_days=7,limitations=['partial_source'],evidence=[dict(text='x'*10000)])
        attached=attach_task_context(self.db,legacy,'boat connector',self.a['project_id'],max_context_chars=2200)
        self.assertLessEqual(len(json.dumps(attached,ensure_ascii=False)),2200)
        self.assertTrue(attached['changing_topic']);self.assertEqual(attached['max_age_days'],7)
    def test_build_does_not_write_or_create_schema(self):
        before=self.db.conn.total_changes
        denied={sqlite3.SQLITE_INSERT,sqlite3.SQLITE_UPDATE,sqlite3.SQLITE_DELETE,sqlite3.SQLITE_CREATE_TABLE,sqlite3.SQLITE_CREATE_INDEX,sqlite3.SQLITE_ALTER_TABLE}
        self.db.conn.set_authorizer(lambda action,*args:sqlite3.SQLITE_DENY if action in denied else sqlite3.SQLITE_OK)
        try:packet=build_task_context(self.db,'boat connector',self.a['project_id'])
        finally:self.db.conn.set_authorizer(None)
        self.assertEqual(self.db.conn.total_changes,before)
        self.assertEqual(packet['evidence_state'],'assessment_required')
    def test_activity_records_only_actual_events_and_sources(self):
        folder=ROOT/'.build';folder.mkdir(exist_ok=True)
        with tempfile.TemporaryDirectory(dir=folder) as tmp:
            target=Path(tmp)/'activity.json'
            self.assertIn(ROOT.resolve(),target.resolve().parents)
            recorder=ActivityRecorder('boat connector',self.a['project_id'],enabled=True)
            with patch('ai_data_memory.working_memory_context.confined_path',return_value=target):
                recorder.stage('search','Looking for original chats')
                recorder.stage('recalled','One source selected',[dict(passage_id='actual-fixture-source')])
            saved=json.loads(target.read_text())
            self.assertEqual([e['stage'] for e in saved['events']],['search','recalled'])
            self.assertEqual(saved['events'][1]['source_ids'],['actual-fixture-source'])
            self.assertTrue(saved['observed_at']);self.assertFalse(list(Path(tmp).glob('*.tmp')))
    def test_duplicate_capture_preserves_alias_ids(self):
        # Same original source URI and text, independently imported through hook and connector.
        messages=[dict(role='user',text='I choose silver for signal connector.',created_at='2026-11-01T10:00:00Z')]
        x=import_chat(self.db,ChatInput('duplicate-a','Signal choice',messages,provider='fixture-hook',project_id='duplicate-fixture',source_uri='codex-thread:duplicate'))
        y=import_chat(self.db,ChatInput('duplicate-b','Signal choice',messages,provider='fixture-connector',project_id=x['project_id'],source_uri='codex-thread:duplicate',metadata={'text_turn_pagination_complete':True}))
        packet=build_task_context(self.db,'Which signal connector did I choose?',x['project_id'])
        item=next(e for e in packet['evidence'] if e['source_uri']=='codex-thread:duplicate')
        aliases=item.get('equivalent_passage_ids',[])
        self.assertEqual(len(aliases),1)
        self.assertNotEqual(aliases[0],item['passage_id'])
        self.assertIn('not independent corroboration',item['equivalence_basis'])
    def test_unrelated_question_is_not_an_answer(self):
        packet=build_task_context(self.db,'Explain quasar porcupine migration.',self.a['project_id'])
        self.assertEqual(packet['evidence'],[])
        self.assertEqual(packet['evidence_state'],'assessment_required')
        self.assertNotIn('supported_answer',packet)

    def test_project_brief_survives_normal_budget_and_resume_control(self):
        packet=build_task_context(self.db,'Which boat connector did I choose?',self.a['project_id'],max_context_chars=6000)
        self.assertIsNotNone(packet['project_brief'])
        self.assertTrue(all(e.get('chat_id') for e in packet['evidence']))
        resumed=build_task_context(self.db,'usage reset keep working',self.a['project_id'],max_context_chars=6000)
        self.assertIsNotNone(resumed['project_brief'])
        self.assertEqual(resumed['evidence'],[])

    def test_compaction_preserves_grounded_existing_hybrid_hit(self):
        extra=import_chat(self.db,ChatInput('context-semantic','Prior release checklist',[
            dict(role='user',text='Keep the winter release checklist available.',created_at='2026-11-04T10:00:00Z')],project_id=self.a['project_id']))
        row=self.db.conn.execute('SELECT id FROM passages WHERE source_version_id=?',(extra['source_version_id'],)).fetchone()
        legacy=dict(status='context_found',changing_topic=True,max_age_days=7,evidence=[
            dict(passage_id=row['id'],text='Forged replacement text',role='assistant',verification='fact_checked',project_id=self.b['project_id'])],padding='x'*10000)
        packet=attach_task_context(self.db,legacy,'boat connector',self.a['project_id'],max_context_chars=2600)
        source=next(e for e in packet['evidence'] if e['passage_id']==row['id'])
        self.assertEqual(source['text'],'Keep the winter release checklist available.')
        self.assertEqual(source['role'],'user');self.assertEqual(source['verification'],'unverified')
        self.assertEqual(source['project_id'],self.a['project_id'])
        self.assertEqual(source['retrieval_origin'],'existing_archive')
        self.assertLessEqual(len(json.dumps(packet,ensure_ascii=False)),2600)
    def test_archive_fusion_rejects_stale_foreign_and_fabricated_ids(self):
        old=import_chat(self.db,ChatInput('context-stale','Outdated checklist',[
            dict(role='user',text='Never use red packaging.')],project_id=self.a['project_id']))
        old_id=self.db.conn.execute('SELECT id FROM passages WHERE source_version_id=?',(old['source_version_id'],)).fetchone()[0]
        import_chat(self.db,ChatInput('context-stale','Revised checklist',[
            dict(role='user',text='Use blue packaging instead.')],project_id=self.a['project_id']))
        foreign=self.db.conn.execute('SELECT id FROM passages WHERE source_version_id=?',(self.b['source_version_id'],)).fetchone()[0]
        legacy=dict(evidence=[dict(passage_id=x) for x in (old_id,foreign,'not-a-real-passage')])
        packet=build_task_context(self.db,'boat connector',self.a['project_id'],archive_packet=legacy)
        self.assertTrue(all(e['passage_id'] not in {old_id,foreign,'not-a-real-passage'} for e in packet['evidence']))
        self.assertFalse(any(e.get('retrieval_origin')=='existing_archive' for e in packet['evidence']))

if __name__=='__main__':unittest.main()
