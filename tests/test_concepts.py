import json
import sqlite3
import unittest
from unittest.mock import patch
from ai_data_memory.database import Database
from ai_data_memory.importer import import_chat
from ai_data_memory.models import ChatInput, ROOT
from ai_data_memory.concepts import (save_concept, search_concepts, assign_concept,
    review_concept_assignment, search_related, link_concepts, configure_concept_policy,
    queue_concept_candidates, list_concept_assignments)
from ai_data_memory.workflow import begin_task
from ai_data_memory.evidence import resolve_evidence


class ConceptTests(unittest.TestCase):
    def setUp(self):
        self.db=Database(':memory:')
        self.c=save_concept(self.db,'direction and magnitude','math','spatial vector',
                            'An arrow has direction and magnitude.', ['spatial vector'])['id']
        self.a=self.passage('a','local','Direction and magnitude describe this arrow.')
        self.b=self.passage('b','game','Movement direction and speed are related.',role='assistant')
        self.assignment=assign_concept(self.db,self.c,self.b,'Movement direction and speed are related.',relation='analogy')['id']
        configure_concept_policy(self.db,'local',['game'])

    def tearDown(self):
        self.db.close()

    def passage(self,key,project,text,role='user'):
        r=import_chat(self.db,ChatInput(key,'Synthetic', [{'role':role,'text':text}],project_id=project,metadata={'partial':True}))
        return self.db.conn.execute('SELECT id FROM passages WHERE source_version_id=?',(r['source_version_id'],)).fetchone()[0]

    def accept(self):
        review_concept_assignment(self.db,self.assignment,'accepted','Context reviewed: analogy only.')

    def test_candidates_cannot_retrieve_and_rejection_is_append_only(self):
        self.assertFalse(search_related(self.db,'spatial vector','local')['related_context'])
        self.accept()
        self.assertEqual(len(search_related(self.db,'spatial vector','local')['related_context']),1)
        review_concept_assignment(self.db,self.assignment,'rejected','Withdraw ambiguous connection')
        self.assertFalse(search_related(self.db,'spatial vector','local')['related_context'])
        self.assertEqual(self.db.conn.execute('SELECT count(*) FROM concept_reviews').fetchone()[0],2)

    def test_authority_project_and_partial_source_preserved(self):
        self.accept()
        item=search_related(self.db,'spatial vector','local')['related_context'][0]
        self.assertEqual(item['relation'],'analogy')
        self.assertEqual(item['source']['role'],'assistant')
        self.assertTrue(item['source']['partial_source'])
        self.assertEqual(item['source']['verification'],'not_independently_fact_checked')
        self.assertNotEqual(item['source']['project_id'],self.db.conn.execute("SELECT id FROM projects WHERE name='local'").fetchone()[0])

    def test_project_allowlist_and_unknown_project(self):
        self.accept()
        self.assertFalse(search_related(self.db,'spatial vector','local',eligible_projects=[])['related_context'])
        with self.assertRaises(ValueError):
            search_related(self.db,'spatial vector','missing')
        with self.assertRaises(ValueError):
            configure_concept_policy(self.db,'local','game')

    def test_alias_ambiguity_and_word_boundaries(self):
        save_concept(self.db,'vector art','graphics','art','Vector artwork.', ['spatial vector'])
        self.assertFalse(search_concepts(self.db,'spatial vector')['concepts'])
        self.assertFalse(search_concepts(self.db,'spatial vectorscope')['concepts'])
        self.assertEqual(search_concepts(self.db,'direction and magnitude')['concepts'][0]['id'],self.c)

    def test_one_hop_and_no_transitive_leakage(self):
        self.accept()
        field=save_concept(self.db,'vector field','math','field','Position maps to an arrow.')['id']
        outer=save_concept(self.db,'outer concept','test','test','No recursive search.')['id']
        link_concepts(self.db,field,self.c,'A field arrow can be illustrated by movement.')
        link_concepts(self.db,outer,field,'Second hop must not be followed.')
        self.assertTrue(search_related(self.db,'vector field','local')['related_context'][0]['connection_path'])
        self.assertFalse(search_related(self.db,'outer concept','local')['related_context'])

    def test_superseded_source_assignments_do_not_transfer(self):
        self.accept()
        self.passage('b','game','A replacement unrelated discussion.',role='assistant')
        self.assertFalse(search_related(self.db,'spatial vector','local')['related_context'])

    def test_exact_quotes_foreign_keys_and_atomicity(self):
        with self.assertRaises(ValueError):
            assign_concept(self.db,self.c,self.b,'Invented words')
        with self.assertRaises(sqlite3.IntegrityError):
            assign_concept(self.db,'missing',self.b,'Movement direction and speed are related.')
        self.assertEqual(self.db.integrity_check()['integrity'],'ok')

    def test_new_imports_index_immediately_without_fact_approval(self):
        pid=self.passage('new','game','A spatial vector is mentioned.')
        rows=[r for r in list_concept_assignments(self.db)['assignments'] if r['passage_id']==pid]
        self.assertEqual(len(rows),1)
        self.assertEqual(rows[0]['status'],'automatic_indexed')
        self.assertEqual(queue_concept_candidates(self.db)['queued'],[])

    def test_limit_budget_deduplication_and_local_preservation(self):
        self.accept()
        for i in range(4):
            pid=self.passage('many'+str(i),'game','Movement example number '+str(i))
            a=assign_concept(self.db,self.c,pid,'Movement example number '+str(i))['id']
            review_concept_assignment(self.db,a,'accepted','Reviewed example')
        packet=search_related(self.db,'spatial vector','local')
        self.assertEqual(len(packet['related_context']),2)
        self.assertLessEqual(len(json.dumps(packet,ensure_ascii=False)),6000)
        self.assertEqual(packet['context_chars'],len(json.dumps(packet,ensure_ascii=False)))
        for resolver in (begin_task,resolve_evidence):
            strict=resolver(self.db,'Explain direction and magnitude','local',include_related=False)
            related=resolver(self.db,'Explain direction and magnitude','local',include_related=True)
            stripped={k:v for k,v in related.items() if k not in ('related_projects','context_chars')}
            original={k:v for k,v in strict.items() if k!='context_chars'}
            self.assertEqual(stripped,original)
            self.assertLessEqual(len(json.dumps(related,ensure_ascii=False)),12000)
        small=search_related(self.db,'spatial vector','local',max_context_chars=500)
        self.assertFalse(small['related_context'])

    def test_auto_mode_obeys_policy_without_magic_explanation_words(self):
        self.accept()
        self.assertNotIn('related_projects',begin_task(self.db,'Explain spatial vector','local'))
        configure_concept_policy(self.db,'local',['game'],automatic=True)
        self.assertIn('related_projects',begin_task(self.db,'Explain spatial vector','local'))
        self.assertIn('related_projects',begin_task(self.db,'Compute spatial vector','local'))
        self.assertNotIn('related_projects',begin_task(self.db,'Explain spatial vector','local',include_related=False))

    def test_migration_on_existing_v1_is_idempotent(self):
        # Drop only extension tables in this isolated in-memory database.
        with self.db.transaction() as conn:
            for table in ('automatic_index_runs','automatic_index_settings','concept_index_epoch','concept_discovery_policy',
                          'automatic_memory_versions','automatic_memories','automatic_concepts','concept_terms',
                          'concept_reviews','concept_assignments','concept_edges','concept_policy','concept_versions','concepts','concept_migrations'):
                conn.execute('DROP TABLE '+table)
        self.db._initialize()
        self.db._initialize()
        self.assertEqual(self.db.conn.execute('SELECT count(*) FROM concept_migrations').fetchone()[0],2)
        self.assertTrue(self.db.conn.execute('SELECT id FROM passages WHERE id=?',(self.a,)).fetchone())

    def test_catalog_identity_and_revision_history(self):
        changed=save_concept(self.db,'direction and magnitude','math','spatial vector',
                              'Clarified arrow definition.', ['motion arrow'])
        self.assertEqual(changed['id'],self.c)
        self.assertEqual(self.db.conn.execute('SELECT count(*) FROM concept_versions WHERE concept_id=?',(self.c,)).fetchone()[0],2)
        save_concept(self.db,'direction and magnitude','math','spatial vector',
                     'Clarified arrow definition.', ['motion arrow'])
        self.assertEqual(self.db.conn.execute('SELECT count(*) FROM concept_versions WHERE concept_id=?',(self.c,)).fetchone()[0],2)

    def test_hook_inherits_enabled_policy_without_promoting_new_tags(self):
        from ai_data_memory.hooks import handle_event, PROJECT_ROOT
        self.accept()
        configure_concept_policy(self.db,'local',['game'],automatic=True)
        with patch('ai_data_memory.hooks.project_for_directory',return_value='local'):
            result=handle_event(self.db,{'hook_event_name':'UserPromptSubmit','cwd':str(PROJECT_ROOT),
                'session_id':'concept-hook-test','turn_id':'one','prompt':'Explain spatial vector'})
        content=result['hookSpecificOutput']['additionalContext']
        packet=json.loads(content.split('\n',1)[1])
        self.assertEqual(packet['related_projects']['related_context'][0]['source']['passage_id'],self.b)
        self.assertEqual(self.db.conn.execute("SELECT count(*) FROM concept_reviews WHERE status='accepted'").fetchone()[0],1)

    def test_unsupported_extension_and_invalid_budgets(self):
        with self.assertRaises(ValueError):
            search_related(self.db,'spatial vector','local',max_context_chars=True)
        with self.assertRaises(ValueError):
            save_concept(self.db,'!!!','test','test','Invalid lexical identity.')
        with self.db.transaction() as conn:
            conn.execute('UPDATE concept_migrations SET version=99 WHERE version=1')
        with self.assertRaises(RuntimeError):
            self.db._initialize()
