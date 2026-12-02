import sqlite3
import unittest
from ai_data_memory.database import Database
from ai_data_memory.importer import import_chat
from ai_data_memory.models import ChatInput
from ai_data_memory import agent_registry as agents
from ai_data_memory.ai_connections import register_connection,WorkflowConflict

class AgentRegistryTests(unittest.TestCase):
    def setUp(self):
        self.db=Database(':memory:')
        self.p=import_chat(self.db,ChatInput('agent-alpha','Alpha',[{'role':'user','text':'Use amber panels.'}],project_id='Agent alpha'))['project_id']
        self.q=import_chat(self.db,ChatInput('agent-beta','Beta',[{'role':'user','text':'Private beta project.'}],project_id='Agent beta'))['project_id']
        self.connection=register_connection(self.db,'other','manual-fixture','manual',project_ids=[self.p])
    def tearDown(self):self.db.close()
    def profile(self):return agents.create_profile(self.db,self.p,'Reviewer','Review sources; preserve uncertainty.',specialty='Evidence',permitted_tools=['read'])
    def make_run(self):
        profile=self.profile()
        return agents.create_agent_run(self.db,profile['id'],self.p,'Review amber panels',self.connection['id'])
    def test_absent_registry_read_does_not_create_tables(self):
        self.assertEqual(agents.list_profiles(self.db,self.p),[])
        self.assertFalse(agents._exists(self.db))
    def test_versions_are_pinned_and_history_immutable(self):
        run=self.make_run();profile_id=run['profile_id']
        agents.update_profile(self.db,profile_id,self.p,expected_version=1,instructions='New explicit instructions')
        self.assertEqual(agents.get_agent_run(self.db,run['id'],self.p)['profile']['version'],1)
        self.assertEqual(agents.get_profile(self.db,profile_id,self.p)['version'],2)
        with self.assertRaises(WorkflowConflict):agents.update_profile(self.db,profile_id,self.p,expected_version=1,name='stale')
        with self.assertRaises(sqlite3.IntegrityError):
            with self.db.transaction() as c:c.execute('DELETE FROM agent_profile_versions WHERE profile_id=?',(profile_id,))
    def test_project_scope_and_archival(self):
        profile=self.profile()
        with self.assertRaises(ValueError):agents.get_profile(self.db,profile['id'],self.q)
        agents.archive_profile(self.db,profile['id'],self.p,expected_version=1)
        self.assertEqual(agents.list_profiles(self.db,self.p),[])
        self.assertEqual(len(agents.list_profiles(self.db,self.p,include_archived=True)),1)
        with self.assertRaises(ValueError):agents.create_agent_run(self.db,profile['id'],self.p,'goal',self.connection['id'])
    def test_checkpoint_revisions_and_immutable_history(self):
        run=self.make_run();checkpoint=agents.save_checkpoint(self.db,run['id'],self.p,'Review',next_steps='Check sources',expected_revision=run['revision'])
        self.assertEqual(checkpoint['payload']['verification'],'unverified')
        with self.assertRaises(WorkflowConflict):agents.save_checkpoint(self.db,run['id'],self.p,'Stale write',expected_revision=run['revision'])
        with self.assertRaises(ValueError):agents.get_checkpoint(self.db,run['id'],self.q,checkpoint['id'])
        with self.assertRaises(sqlite3.IntegrityError):
            with self.db.transaction() as c:c.execute('UPDATE agent_checkpoints SET payload_json=? WHERE id=?',('{}',checkpoint['id']))
    def test_reconstruction_never_claims_native_restore(self):
        run=self.make_run();packet=agents.prepare_resume(self.db,run['id'],self.p)
        self.assertEqual(packet['continuation_mode'],'reconstructed');self.assertFalse(packet['native_session_resume_supported']);self.assertTrue(packet['validation']['valid'])
        agents.validate_resume_context(self.db,run['id'],self.p,packet)
        agents.save_checkpoint(self.db,run['id'],self.p,'Review',next_steps='New step')
        with self.assertRaises(WorkflowConflict):agents.validate_resume_context(self.db,run['id'],self.p,packet)
    def test_cross_scope_and_stale_source_rejected(self):
        run=self.make_run()
        query='SELECT p.id,p.source_version_id FROM passages p JOIN source_versions v ON v.id=p.source_version_id JOIN sources s ON s.id=v.source_id JOIN chats c ON c.id=s.chat_id WHERE c.project_id=?'
        row=self.db.conn.execute(query,(self.q,)).fetchone()
        with self.assertRaises(WorkflowConflict):agents.save_checkpoint(self.db,run['id'],self.p,'Review',source_refs=[dict(passage_id=row[0],source_version_id=row[1])])
        row=self.db.conn.execute(query,(self.p,)).fetchone()
        agents.save_checkpoint(self.db,run['id'],self.p,'Review',source_refs=[dict(passage_id=row[0],source_version_id=row[1])]);packet=agents.prepare_resume(self.db,run['id'],self.p)
        import_chat(self.db,ChatInput('agent-alpha','Alpha',[{'role':'user','text':'Use blue panels instead.'}],project_id='Agent alpha'))
        with self.assertRaises(WorkflowConflict):agents.validate_resume_context(self.db,run['id'],self.p,packet)
    def test_external_artifact_is_rejected(self):
        run=self.make_run()
        with self.assertRaises(ValueError):agents.save_checkpoint(self.db,run['id'],self.p,'Review',artifacts=['C:/Windows/win.ini'])

if __name__=='__main__':unittest.main()
