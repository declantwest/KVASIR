import unittest
from unittest.mock import patch
from ai_data_memory.database import Database
from ai_data_memory.importer import import_chat
from ai_data_memory.models import ChatInput
from ai_data_memory.ai_connections import *

class ConnectionsTests(unittest.TestCase):
    def setUp(self):
        self.db=Database(':memory:')
        self.a=import_chat(self.db,ChatInput('conn-a','Alpha',[{'role':'user','text':'We decided amber panels for the lunar prototype.'}],project_id='Connection alpha'))
        self.b=import_chat(self.db,ChatInput('conn-b','Beta',[{'role':'user','text':'Secret violet telemetry belongs to beta.'}],project_id='Connection beta'))
        self.p=self.a['project_id'];self.q=self.b['project_id']
    def tearDown(self):self.db.close()
    def connection(self,provider='ollama',model='fixture',transport='local',projects=None):return register_connection(self.db,provider,model,transport,project_ids=projects or [self.p])
    def run_item(self):return create_workflow(self.db,self.p,'Build lunar prototype',self.connection()['id'])
    def test_reads_on_absent_schema_do_not_write(self):
        self.assertEqual(list_connections(self.db),[]);self.assertEqual(list_workflows(self.db,self.p),[])
        self.assertFalse(self.db.conn.execute("SELECT 1 FROM sqlite_master WHERE name='ai_connections'").fetchone())
    def test_registration_requires_scope_and_does_not_claim_authentication(self):
        with self.assertRaises(ValueError):register_connection(self.db,'openai','fixture','api')
        item=self.connection();self.assertEqual(item['status'],'configured_unverified');self.assertEqual(item['project_ids'],[self.p])
    def test_cross_project_connection_and_parent_blocked(self):
        conn=self.connection()
        with self.assertRaises(ValueError):create_workflow(self.db,self.q,'Wrong project',conn['id'])
        parent=create_workflow(self.db,self.p,'Parent',conn['id']);other=self.connection(projects=[self.q])
        with self.assertRaises(ValueError):create_workflow(self.db,self.q,'Child',other['id'],parent_run_id=parent['id'])
    def test_lifecycle_revision_and_terminal_history(self):
        item=self.run_item();started=transition_workflow(self.db,item['id'],self.p,'running',expected_revision=1)
        with self.assertRaises(WorkflowConflict):transition_workflow(self.db,item['id'],self.p,'waiting',expected_revision=1)
        done=transition_workflow(self.db,item['id'],self.p,'completed',expected_revision=started['revision'])
        with self.assertRaises(ValueError):transition_workflow(self.db,item['id'],self.p,'running')
        self.assertEqual(done['verification'],'unverified');self.assertGreaterEqual(len(done['events']),3)
    def test_handoff_original_scoped_evidence_without_execution(self):
        item=self.run_item()
        with patch('ai_data_memory.ai_provider_transport.generate') as send:packet=prepare_handoff(self.db,item['id'],self.p,'What panels did we decide for lunar prototype?')
        send.assert_not_called();self.assertEqual(packet['delivery_status'],'prepared_locally');self.assertTrue(packet['memory']['evidence'])
        for e in packet['memory']['evidence']:self.assertEqual(e['project_id'],self.p);self.assertIn('passage_id',e)
        self.assertNotIn('Secret violet',str(packet))
    def test_remote_requires_explicit_send(self):
        conn=self.connection('openai','fixture','api');item=create_workflow(self.db,self.p,'Goal',conn['id'])
        with patch('ai_data_memory.ai_provider_transport.generate') as send:
            with self.assertRaises(ValueError):execute_workflow(self.db,item['id'],self.p,'Continue')
        send.assert_not_called();self.assertEqual(get_workflow(self.db,item['id'],self.p)['status'],'queued')
    def test_saved_preview_is_exact_and_one_use(self):
        item=self.run_item();packet=prepare_handoff(self.db,item['id'],self.p,'What panels did we decide?')
        with patch('ai_data_memory.ai_provider_transport.generate',return_value={'text':'Inspect amber panels.'}) as send:
            result=execute_workflow(self.db,item['id'],self.p,packet['query'],prepared_handoff_id=packet['handoff_id'])
            self.assertEqual(send.call_args.args[1],execution_prompt(packet))
            with self.assertRaises(WorkflowConflict):execute_workflow(self.db,item['id'],self.p,packet['query'],prepared_handoff_id=packet['handoff_id'])
        self.assertEqual(send.call_count,1);self.assertFalse(result['goal_completed']);self.assertEqual(result['workflow']['status'],'waiting')
        saved=[e for e in result['workflow']['events'] if e['kind']=='assistant_response'][0];self.assertEqual(saved['payload']['verification'],'unverified')
    def test_failed_request_not_retried(self):
        item=self.run_item()
        with patch('ai_data_memory.ai_provider_transport.generate',side_effect=RuntimeError('fixture')) as send:
            with self.assertRaises(RuntimeError):execute_workflow(self.db,item['id'],self.p,'Continue')
        self.assertEqual(send.call_count,1);self.assertEqual(get_workflow(self.db,item['id'],self.p)['status'],'failed')
    def test_concurrent_cancel_is_not_overwritten(self):
        item=self.run_item()
        def send(*args,**kwargs):
            transition_workflow(self.db,item['id'],self.p,'cancelled');return {'text':'Late result'}
        with patch('ai_data_memory.ai_provider_transport.generate',side_effect=send):result=execute_workflow(self.db,item['id'],self.p,'Continue')
        self.assertTrue(result['concurrent_state_change']);self.assertEqual(result['workflow']['status'],'cancelled')
    def test_child_receives_parent_visible_response_as_unverified(self):
        parent=self.run_item()
        with patch('ai_data_memory.ai_provider_transport.generate',return_value={'text':'Proposed amber panel review.'}):execute_workflow(self.db,parent['id'],self.p,'Plan prototype')
        child=create_workflow(self.db,self.p,'Review plan',parent['connection_id'],agent_name='reviewer',parent_run_id=parent['id'])
        packet=prepare_handoff(self.db,child['id'],self.p,'Review the parent plan')
        self.assertIn('Proposed amber panel review.',str(packet['parent_work']));self.assertEqual(packet['parent_work']['verification'],'unverified')
    def test_stale_request_or_source_cannot_send(self):
        item=self.run_item();packet=prepare_handoff(self.db,item['id'],self.p,'What panels did we decide?')
        with patch('ai_data_memory.ai_provider_transport.generate') as send:
            with self.assertRaises(ValueError):execute_workflow(self.db,item['id'],self.p,'Changed query',prepared_handoff_id=packet['handoff_id'])
            import_chat(self.db,ChatInput('conn-a','Alpha',[{'role':'user','text':'We changed to blue panels.'}],project_id='Connection alpha'))
            with self.assertRaises(WorkflowConflict):execute_workflow(self.db,item['id'],self.p,packet['query'],prepared_handoff_id=packet['handoff_id'])
        send.assert_not_called()

if __name__=='__main__':unittest.main()
