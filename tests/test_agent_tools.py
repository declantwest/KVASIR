"""Agent tool transport validation and preservation of existing MCP tools."""
import unittest
from ai_data_memory.mcp_server import FUNCTIONS, TOOLS, _AGENT_TOOLS, _validate_arguments


class AgentToolSchemaTests(unittest.TestCase):
    def test_agent_tools_unique_and_existing_core_available(self):
        names=[tool['name'] for tool in TOOLS]
        self.assertEqual(len(names),len(set(names)))
        for name in ('begin_task','search_memory','save_memory','ai_prepare_handoff','ai_execute_workflow'):
            self.assertIn(name,FUNCTIONS)
        for name,_,_,_,_ in _AGENT_TOOLS:
            self.assertIn(name,FUNCTIONS)

    def test_checkpoint_object_arrays_accept_metadata_not_scalars(self):
        payload={'project_id':'p','run_id':'r','objective':'Continue',
                 'artifacts':[{'path':'docs/persistent-agents.md'}],
                 'source_refs':[{'passage_id':'p','source_version_id':'v'}]}
        _validate_arguments('agent_save_checkpoint',payload)
        for invalid in (['secret string'],[1],[None]):
            with self.assertRaises(ValueError):
                _validate_arguments('agent_save_checkpoint',{**payload,'artifacts':invalid})

    def test_profiles_reject_unknown_fields_and_invalid_version(self):
        with self.assertRaises(ValueError):
            _validate_arguments('agent_create_profile',{'project_id':'p','name':'n','instructions':'i','api_key':'secret'})
        for version in (True,0,-1,'1'):
            with self.assertRaises(ValueError):
                _validate_arguments('agent_update_profile',{'project_id':'p','profile_id':'a','expected_version':version})
        with self.assertRaises(ValueError):
            _validate_arguments('agent_create_profile',{'project_id':'p','name':'n','instructions':'i','permitted_tools':[{}]})


if __name__=='__main__':unittest.main()
