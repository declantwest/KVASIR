import json
from pathlib import Path
import subprocess
import tempfile
import unittest
from unittest.mock import patch
from ai_data_memory.database import Database
from ai_data_memory.models import ROOT, ChatInput
from ai_data_memory.importer import import_chat
from ai_data_memory import agent_registry as agents
from ai_data_memory import ai_connections as workflows
from ai_data_memory.backup import create_backup, restore_backup

class AgentPersistenceIntegrationTests(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory(prefix='agent-integration-',dir=ROOT/'cache')
        self.directory=Path(self.temp.name);self.path=self.directory/'fixture.sqlite';self.db=Database(self.path)
        self.p=import_chat(self.db,ChatInput('persist-alpha','Alpha',[{'role':'user','text':'Use amber panels for the lunar prototype.'}],project_id='Persistence alpha'))['project_id']
        self.connection=workflows.register_connection(self.db,'ollama','fixture','local',project_ids=[self.p])
        self.profile=agents.create_profile(self.db,self.p,'Reviewer','Read originals and report uncertainty.',permitted_tools=['read'])
        self.run=agents.create_agent_run(self.db,self.profile['id'],self.p,'Review prototype',self.connection['id'],host_session_id='fixture-host-id')
    def tearDown(self):
        self.db.close();self.temp.cleanup()
    def checkpoint(self,**kw):
        return agents.save_checkpoint(self.db,self.run['id'],self.p,'Review prototype',completed='Inspected original user choice',next_steps='Verify panel specification',**kw)
    def test_real_subprocess_reopen_pins_profile_and_preserves_checkpoint(self):
        cp=self.checkpoint()
        agents.update_profile(self.db,self.profile['id'],self.p,expected_version=1,instructions='Replacement profile instructions');self.db.close()
        script="import json,sys;from ai_data_memory.database import Database;from ai_data_memory.agent_registry import prepare_resume;db=Database(sys.argv[1]);print(json.dumps(prepare_resume(db,sys.argv[2],sys.argv[3])));db.close()"
        result=subprocess.run([str(ROOT/'runtime/python/python.exe'),'-B','-c',script,str(self.path),self.run['id'],self.p],cwd=ROOT,capture_output=True,text=True,timeout=30,check=True)
        packet=json.loads(result.stdout)
        self.assertEqual(packet['profile']['version'],1);self.assertEqual(packet['profile']['instructions'],'Read originals and report uncertainty.')
        self.assertEqual(packet['checkpoint']['id'],cp['id']);self.assertEqual(packet['checkpoint']['payload']['next_steps'],'Verify panel specification')
        self.assertTrue(packet['validation']['valid']);self.assertFalse(packet['native_session_resume_supported']);self.assertEqual(packet['delivery_status'],'prepared_locally')
        self.db=Database(self.path)
    def test_changed_artifact_blocks_saved_preview_before_provider_call(self):
        artifact=self.directory/'draft.txt';artifact.write_text('original',encoding='utf-8');self.checkpoint(artifacts=[str(artifact)])
        packet=workflows.prepare_handoff(self.db,self.run['id'],self.p,'Continue review');artifact.write_text('changed after preview',encoding='utf-8')
        with patch('ai_data_memory.ai_provider_transport.generate') as send:
            with self.assertRaises(workflows.WorkflowConflict):workflows.execute_workflow(self.db,self.run['id'],self.p,packet['query'],prepared_handoff_id=packet['handoff_id'])
        send.assert_not_called();self.assertEqual(workflows.get_workflow(self.db,self.run['id'],self.p)['status'],'queued')
    def test_checkpoint_and_immutable_history_survive_existing_backup_restore(self):
        cp=self.checkpoint();backup=create_backup(self.db,self.directory/'snapshot.sqlite');restored=self.directory/'restored-fixture.sqlite'
        restore_backup(backup['backup_path'],restored)
        with Database(restored) as other:
            packet=agents.prepare_resume(other,self.run['id'],self.p)
            self.assertEqual(packet['checkpoint']['id'],cp['id']);self.assertEqual(packet['profile']['id'],self.profile['id']);self.assertTrue(packet['validation']['valid'])
            self.assertEqual(other.integrity_check(),{'integrity':'ok','foreign_keys':'ok','fts':'ok'})
            import sqlite3
            with self.assertRaises(sqlite3.IntegrityError):
                with other.transaction() as c:c.execute('DELETE FROM agent_checkpoints WHERE id=?',(cp['id'],))
    def test_new_checkpoint_invalidates_prepared_execution(self):
        self.checkpoint();packet=workflows.prepare_handoff(self.db,self.run['id'],self.p,'Continue review');self.checkpoint(findings='Additional source inspected')
        with patch('ai_data_memory.ai_provider_transport.generate') as send:
            with self.assertRaises(workflows.WorkflowConflict):workflows.execute_workflow(self.db,self.run['id'],self.p,packet['query'],prepared_handoff_id=packet['handoff_id'])
        send.assert_not_called()

if __name__=='__main__':unittest.main()
