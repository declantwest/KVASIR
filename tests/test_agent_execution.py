"""Profile-backed execution keeps preview consent and revalidates saved context."""
import unittest
from unittest.mock import patch
from ai_data_memory.database import Database
from ai_data_memory.importer import import_chat
from ai_data_memory.models import ChatInput
from ai_data_memory import ai_connections as workflows


class AgentExecutionTests(unittest.TestCase):
    def setUp(self):
        from ai_data_memory import agent_registry
        self.api=agent_registry
        self.db=Database(':memory:')
        result=import_chat(self.db,ChatInput('agent-execution','Agent execution fixture',
            [{'role':'user','text':'The prototype uses amber panels.'}],project_id='Agent execution'))
        self.project=result['project_id']
        connection=workflows.register_connection(self.db,'ollama','fixture','local',project_ids=[self.project])
        self.profile=self.api.create_profile(self.db,self.project,'Reviewer','Check original evidence before proposing changes.',specialty='Review')
        self.run=self.api.create_agent_run(self.db,self.profile['id'],self.project,'Review prototype',connection['id'])

    def tearDown(self):self.db.close()

    def test_saved_profile_enters_exact_reviewed_prompt(self):
        run_id=self.run['id']
        self.api.save_checkpoint(self.db,run_id,self.project,'Review prototype',next_steps='Inspect panel choice')
        packet=workflows.prepare_handoff(self.db,run_id,self.project,'Continue the review')
        prompt=workflows.execution_prompt(packet)
        self.assertIn('Check original evidence before proposing changes.',prompt)
        self.assertIn('Inspect panel choice',prompt)
        with patch('ai_data_memory.ai_provider_transport.generate',return_value={'text':'Amber panels are documented.'}) as send:
            result=workflows.execute_workflow(self.db,run_id,self.project,packet['query'],prepared_handoff_id=packet['handoff_id'])
        self.assertEqual(send.call_args.args[1],prompt)
        self.assertEqual(result['workflow']['status'],'waiting')
        self.assertFalse(result['goal_completed'])

    def test_new_checkpoint_invalidates_preview_without_sending(self):
        run_id=self.run['id']
        self.api.save_checkpoint(self.db,run_id,self.project,'First checkpoint')
        packet=workflows.prepare_handoff(self.db,run_id,self.project,'Continue')
        self.api.save_checkpoint(self.db,run_id,self.project,'Updated checkpoint')
        with patch('ai_data_memory.ai_provider_transport.generate') as send:
            with self.assertRaises((ValueError,workflows.WorkflowConflict)):
                workflows.execute_workflow(self.db,run_id,self.project,'Continue',prepared_handoff_id=packet['handoff_id'])
        send.assert_not_called()


if __name__=='__main__':unittest.main()
