"""Working-memory integration behavior; no live services or model processes."""
import json
from pathlib import Path
import tempfile
import threading
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch
from ai_data_memory.database import Database
from ai_data_memory.hooks import PROJECT_ROOT, handle_event
from ai_data_memory.importer import import_chat
from ai_data_memory.models import ChatInput, ROOT
from ai_data_memory.service import save_memory
from ai_data_memory.workflow import begin_task
from ai_data_memory.working_memory_runtime import enrich_desktop_packet, install_panel_memory, run_idle_batch

class RuntimeIntegrationTests(unittest.TestCase):
    def setUp(self):self.db=Database(':memory:')
    def tearDown(self):self.db.close()
    def add(self,external='runtime',project='Runtime fixture'):
        return import_chat(self.db,ChatInput(external,'Connector choice',[
            dict(role='user',text='Use copper for connector.',created_at='2026-11-01T10:00:00Z'),
            dict(role='assistant',text='Implemented the connector adapter. Tests passed.',created_at='2026-11-01T10:01:00Z')],project_id=project))
    def test_ingestion_immediately_derives_attributed_memory_and_outcomes(self):
        source=self.add()
        rows=[dict(r) for r in self.db.conn.execute('SELECT * FROM working_memory_records WHERE source_version_id=?',(source['source_version_id'],))]
        self.assertTrue(any(r['kind']=='decision' and r['authority']=='user_statement' for r in rows))
        self.assertTrue(any(r['speaker']=='assistant' and r['authority']=='assistant_report' for r in rows))
        self.assertTrue(all(r['verification']=='unverified' for r in rows))
        self.assertGreater(self.db.conn.execute('SELECT count(*) FROM working_outcome_evidence').fetchone()[0],0)
    def test_task_start_retains_budget_freshness_and_original_source(self):
        source=self.add()
        packet=begin_task(self.db,'What connector did I choose?',project_id=source['project_id'],mode='keyword',max_context_chars=6000,changing_topic=True,max_age_days=1)
        self.assertLessEqual(len(json.dumps(packet,ensure_ascii=False)),6000)
        self.assertTrue(packet.get('changing_topic'))
        self.assertEqual(packet.get('max_age_days'),1)
        self.assertIn(source['source_version_id'],json.dumps(packet))
    def test_hook_retrieves_before_current_prompt_capture_without_model(self):
        base=dict(cwd=str(PROJECT_ROOT),session_id='runtime-hook',turn_id='turn-a')
        handle_event(self.db,dict(base,hook_event_name='UserPromptSubmit',prompt='Use copper for connector.'))
        prompt='I prefer violet runtime sentinel connectors.'
        with patch('ai_data_memory.local_generation.GenerationManager.stream',side_effect=AssertionError('Hooks must not run a model')):
            result=handle_event(self.db,dict(base,turn_id='turn-b',hook_event_name='UserPromptSubmit',prompt=prompt))
        context=result['hookSpecificOutput']['additionalContext'].split('\n',1)[1]
        packet=json.loads(context)
        self.assertLessEqual(len(json.dumps(packet,ensure_ascii=False)),6000)
        from ai_data_memory.working_memory_benchmark import evidence_rows
        self.assertNotIn('violet runtime sentinel',json.dumps(evidence_rows(packet)))
        self.assertTrue(self.db.conn.execute("SELECT 1 FROM passages WHERE text LIKE '%violet runtime sentinel%'").fetchone())
    def test_note_kind_transition_does_not_create_user_declaration(self):
        save_memory(self.db,'I prefer copper connectors.',source_uri='note:runtime-authority',role='user',origin='explicit',project_id=None)
        rows=self.db.conn.execute("SELECT w.authority,w.verification FROM working_memory_records w JOIN sources s ON s.id=w.source_id WHERE s.kind='note'").fetchall()
        self.assertTrue(rows)
        self.assertTrue(all(r['authority']=='external_claim' and r['verification']=='unverified' for r in rows))
        self.assertEqual(self.db.conn.execute("SELECT origin FROM decisions").fetchone()[0],'explicit')
    def test_pre_cancelled_idle_job_never_calls_model(self):
        cancel=threading.Event();cancel.set();manager=Mock()
        self.assertEqual(run_idle_batch(self.db,manager,cancel)['status'],'cancelled')
        manager.stream.assert_not_called()

class RuntimeDesktopFilterTests(unittest.TestCase):
    def setUp(self):
        self.folder=tempfile.TemporaryDirectory(dir=str(ROOT/'.build'),prefix='runtime-integration-')
        self.path=Path(self.folder.name)/'fixture.sqlite'
        with Database(self.path) as db:
            self.a=import_chat(db,ChatInput('runtime-a','Copper fixture',[dict(role='user',text='Use copper for connector.',created_at='2026-11-01T10:00:00Z')],project_id='Runtime fixture A'))
            self.b=import_chat(db,ChatInput('runtime-b','Copper fixture',[dict(role='user',text='Use copper for connector.',created_at='2026-11-01T10:00:00Z')],project_id='Runtime fixture B'))
            self.ids=[r[0] for r in db.conn.execute('SELECT id FROM passages')]
    def tearDown(self):self.folder.cleanup()
    def enrich(self,**overrides):
        scope=dict(project_id=self.a['project_id'],category='All memories',date_from='',date_to='');scope.update(overrides)
        context=dict(evidence=[dict(passage_id=p) for p in self.ids],coverage={},conflicts=[])
        with patch('ai_data_memory.working_memory_context.build_task_context',return_value=context):
            return enrich_desktop_packet(dict(query='connector',results=[]),'What connector?',self.path,scope)
    def test_original_additions_obey_project_date_and_category_filters(self):
        packet=self.enrich()
        self.assertEqual(len(packet['results']),1)
        self.assertEqual(packet['results'][0]['project_id'],self.a['project_id'])
        self.assertEqual(self.enrich(date_from='2026-11-02')['results'],[])
        self.assertEqual(self.enrich(category='Saved knowledge')['results'],[])
    def test_opaque_provider_packet_is_preserved_without_disk_lookup(self):
        packet=dict(results=[dict(passage_id='opaque')])
        with patch('ai_data_memory.working_memory_runtime.sqlite3.connect',side_effect=AssertionError('Opaque provider must remain untouched')):
            self.assertIs(enrich_desktop_packet(packet,'connector',self.path,{}),packet)
    def test_invalid_scoped_context_keeps_archive_packet_with_diagnostic(self):
        packet=dict(query='connector',results=[])
        result=enrich_desktop_packet(packet,'connector',self.path,dict(project_id='absent',category='All memories'))
        self.assertEqual(result['results'],[])
        self.assertEqual(result['working_memory_diagnostics']['status'],'unavailable')

class DeferredThread:
    instances=[]
    def __init__(self,target,**kwargs):self.target=target;self.started=False;self.__class__.instances.append(self)
    def start(self):self.started=True
    def is_alive(self):return self.started

class Panel:
    def __init__(self):
        self._closed=False;self.busy=False;self.token=1;self.question='I prefer copper connectors.'
        self._scope={};self._conversation_id='resumed-conversation';self._engine_lock=threading.Lock()
        self._engine=SimpleNamespace(manager=SimpleNamespace(status=lambda:dict(status='ready')),database_path=':memory:')
        self.callbacks={};self.cancelled=[];self.handled=[];self.invalidations=0
    def _busy(self,value):self.busy=value
    def _handle(self,event):self.handled.append(event);self._conversation_id='saved-conversation'
    def _invalidate(self):self.invalidations+=1
    def close(self):self._closed=True
    def after(self,delay,callback):key=str(len(self.callbacks));self.callbacks[key]=callback;return key
    def after_cancel(self,key):self.cancelled.append(key)
    def winfo_ismapped(self):return True

class NativeMemoryLifecycleTests(unittest.TestCase):
    def setUp(self):DeferredThread.instances=[]
    def test_foreground_busy_cancels_idle_and_reuses_owned_manager(self):
        panel=Panel();seen=[]
        with patch('ai_data_memory.working_memory_runtime.threading.Thread',DeferredThread),patch('ai_data_memory.working_memory_runtime._worker_status'),patch('ai_data_memory.working_memory_runtime.run_idle_batch',side_effect=lambda db,manager,cancel:seen.append((manager,cancel.is_set())) or {'status':'cancelled'}):
            install_panel_memory(panel);panel.callbacks['0']()
            self.assertEqual(len(DeferredThread.instances),1)
            panel._busy(True)
            DeferredThread.instances[0].target()
            self.assertEqual(seen,[(panel._engine.manager,True)])
            self.assertTrue(panel._engine_lock.acquire(blocking=False));panel._engine_lock.release();panel.close()
    def test_scope_invalidation_cancels_idle_job(self):
        panel=Panel();seen=[]
        with patch('ai_data_memory.working_memory_runtime.threading.Thread',DeferredThread),patch('ai_data_memory.working_memory_runtime._worker_status'),patch('ai_data_memory.working_memory_runtime.run_idle_batch',side_effect=lambda db,manager,cancel:seen.append(cancel.is_set()) or {'status':'cancelled'}):
            install_panel_memory(panel);panel.callbacks['0']();panel._invalidate();DeferredThread.instances[0].target()
            self.assertEqual(seen,[True]);self.assertEqual(panel.invalidations,1);panel.close()
    def test_user_capture_occurs_after_success_only_and_deduplicates_event(self):
        panel=Panel()
        with patch('ai_data_memory.working_memory_runtime.threading.Thread',DeferredThread),patch('ai_data_memory.working_memory_outcomes.capture_app_turn') as capture,patch('ai_data_memory.working_memory_runtime._worker_status'):
            install_panel_memory(panel);panel._busy(True)
            self.assertFalse(DeferredThread.instances)
            panel._handle(dict(type='done',error='failed'))
            self.assertFalse(DeferredThread.instances)
            panel._handle(dict(type='done'));panel._handle(dict(type='done'))
            self.assertEqual(len(DeferredThread.instances),1)
            DeferredThread.instances[0].target()
            self.assertEqual(capture.call_count,1)
            self.assertEqual(capture.call_args.args[1],'saved-conversation')
            self.assertEqual(capture.call_args.args[3],panel.question)
            self.assertIn(':1',capture.call_args.kwargs['turn_id'])
            self.assertNotIn('answer',capture.call_args.kwargs);panel.close()
            self.assertTrue(panel.cancelled)

if __name__=='__main__':unittest.main()
