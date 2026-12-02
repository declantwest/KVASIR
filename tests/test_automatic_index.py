import json
import unittest
from unittest.mock import patch
from ai_data_memory.database import Database
from ai_data_memory.models import ChatInput
from ai_data_memory.importer import import_chat
from ai_data_memory.automatic_index import maintain_automatic_index,index_source_automatically
from ai_data_memory.concepts import (search_concepts,search_related,save_concept,
    review_concept_assignment,configure_concept_policy)
from ai_data_memory.workflow import begin_task
from ai_data_memory.hooks import handle_event,PROJECT_ROOT


class AutomaticIndexTests(unittest.TestCase):
    def setUp(self):
        self.db=Database(':memory:')

    def tearDown(self):
        self.db.close()

    def source(self,key,text,project='game',role='assistant'):
        return import_chat(self.db,ChatInput(key,'Synthetic source',
            [{'role':role,'text':text}],project_id=project,metadata={'partial':True}))

    def test_novel_topic_is_saved_and_cross_project_searchable_without_review(self):
        self.source('math','Quaternion interpolation is used for camera rotation.','math')
        self.source('game','Our camera uses quaternion interpolation.','game')
        self.assertTrue(search_concepts(self.db,'quaternion interpolation')['concepts'])
        result=search_related(self.db,'quaternion interpolation','math')
        self.assertTrue(result['related_context'])
        item=result['related_context'][0]
        self.assertEqual(item['indexing'],'automatic_literal')
        self.assertEqual(item['relation'],'mentions')
        self.assertEqual(item['source']['role'],'assistant')
        self.assertEqual(self.db.conn.execute('SELECT count(*) FROM concept_reviews').fetchone()[0],0)
        self.assertEqual(self.db.conn.execute('SELECT count(*) FROM decisions').fetchone()[0],0)
        self.assertEqual(self.db.conn.execute('SELECT count(*) FROM automatic_memories').fetchone()[0],2)
        automatic=begin_task(self.db,'quaternion interpolation','math')
        self.assertTrue(automatic['related_projects']['related_context'])

    def test_changed_source_updates_index_and_preserves_original(self):
        old=self.source('game','Quaternion interpolation controls our camera.')
        self.source('math','Quaternion interpolation is useful.','math')
        new=self.source('game','Spherical harmonics now control our lighting.')
        self.assertNotEqual(old['source_version_id'],new['source_version_id'])
        self.assertFalse(search_related(self.db,'quaternion interpolation','math')['related_context'])
        self.assertTrue(search_related(self.db,'spherical harmonics','math')['related_context'])
        self.assertEqual(self.db.conn.execute('SELECT count(*) FROM automatic_memories').fetchone()[0],3)
        self.assertTrue(self.db.conn.execute('SELECT id FROM source_versions WHERE id=?',(old['source_version_id'],)).fetchone())

    def test_retries_do_not_duplicate_cards_or_reviews(self):
        self.source('game','Quaternion interpolation controls our camera.')
        before=[self.db.conn.execute('SELECT count(*) FROM '+t).fetchone()[0] for t in
                ('concepts','concept_assignments','automatic_memories','automatic_memory_versions')]
        self.source('game','Quaternion interpolation controls our camera.')
        maintain_automatic_index(self.db)
        after=[self.db.conn.execute('SELECT count(*) FROM '+t).fetchone()[0] for t in
               ('concepts','concept_assignments','automatic_memories','automatic_memory_versions')]
        self.assertEqual(before,after)

    def test_manual_rejection_overrides_automatic_and_survives_reindex(self):
        self.source('math','Quaternion interpolation is useful.','math')
        self.source('game','Quaternion interpolation controls our camera.')
        item=search_related(self.db,'quaternion interpolation','math')['related_context'][0]
        review_concept_assignment(self.db,item['assignment_id'],'rejected','Wrong context for this phrase.')
        maintain_automatic_index(self.db,force=True)
        self.assertFalse(search_related(self.db,'quaternion interpolation','math')['related_context'])

    def test_new_project_participates_without_a_fixed_allowlist(self):
        self.source('math','Quaternion interpolation is useful.','math')
        configure_concept_policy(self.db,'math',[],automatic=True,automatic_projects=True)
        self.source('later','Quaternion interpolation controls robotic arms.','robotics')
        result=search_related(self.db,'quaternion interpolation','math')
        self.assertEqual(result['related_context'][0]['source']['project_name'],'robotics')
        self.assertFalse(search_related(self.db,'quaternion interpolation','math',eligible_projects=[])['related_context'])

    def test_new_curated_alias_refreshes_old_cards_during_normal_hook_work(self):
        self.source('game','Quaternion interpolation controls our camera.')
        concept=save_concept(self.db,'quaternion orientation','mathematics','rotations','Rotation interpolation.',
                             aliases=['quaternion interpolation'])
        self.assertEqual(search_concepts(self.db,'quaternion interpolation')['concepts'][0]['id'],concept['id'])
        with patch('ai_data_memory.hooks.project_for_directory',return_value='game'):
            handle_event(self.db,{'hook_event_name':'SessionStart','cwd':str(PROJECT_ROOT),'session_id':'refresh'})
        self.source('math','A quaternion orientation example.','math')
        result=search_related(self.db,'quaternion orientation','math')
        self.assertTrue(result['related_context'])

    def test_hook_saves_new_prompt_and_reply_topics_without_manual_steps(self):
        self.source('math','Quaternion interpolation is useful.','math')
        with patch('ai_data_memory.hooks.project_for_directory',return_value='game'):
            event={'cwd':str(PROJECT_ROOT),'session_id':'automatic-hook','turn_id':'one'}
            handle_event(self.db,{**event,'hook_event_name':'UserPromptSubmit','prompt':'Use quaternion interpolation for camera rotation.'})
            handle_event(self.db,{**event,'hook_event_name':'Stop','last_assistant_message':'Spherical harmonics provide lighting coefficients.'})
        self.assertTrue(search_related(self.db,'quaternion interpolation','math')['related_context'])
        self.assertTrue(search_related(self.db,'spherical harmonics','math')['related_context'])
        roles={r[0] for r in self.db.conn.execute('SELECT source_role FROM automatic_memories')}
        self.assertEqual(roles,{'user','assistant'})

    def test_indexing_rolls_back_with_failed_import_transaction(self):
        with self.assertRaises(RuntimeError):
            with self.db.transaction():
                self.source('bad','Quaternion interpolation controls our camera.')
                raise RuntimeError('Abort import')
        self.assertEqual(self.db.conn.execute('SELECT count(*) FROM automatic_memories').fetchone()[0],0)
        self.assertEqual(self.db.conn.execute('SELECT count(*) FROM automatic_concepts').fetchone()[0],0)

    def test_imported_file_text_indexes_with_external_role_preserved(self):
        self.source('math','Quaternion interpolation is useful.','math')
        item=self.source('file','Quaternion interpolation controls robotic arms.','robotics',role='unknown')
        with self.db.transaction() as conn:
            conn.execute("UPDATE sources SET kind='file' WHERE id=?",(item['source_id'],))
            index_source_automatically(self.db,item['source_version_id'],force=True)
        result=search_related(self.db,'quaternion interpolation','math')
        self.assertEqual(result['related_context'][0]['source']['role'],'unknown')
        self.assertEqual(result['related_context'][0]['source']['verification'],'not_independently_fact_checked')

    def test_new_topic_backlinks_earlier_text_without_manual_rescan(self):
        headings=' '.join('**technical subject '+str(i)+'**' for i in range(8))
        self.source('old',headings+' Quaternion interpolation.','math')
        self.assertFalse(search_concepts(self.db,'quaternion interpolation')['concepts'])
        self.source('new','Quaternion interpolation controls camera rotation.','game')
        result=search_related(self.db,'quaternion interpolation','game')
        self.assertTrue(result['related_context'])
        self.assertEqual(result['related_context'][0]['source']['project_name'],'math')
