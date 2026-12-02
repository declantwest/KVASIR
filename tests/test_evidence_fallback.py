import json
import unittest

from ai_data_memory.database import Database
from ai_data_memory.evidence import resolve_evidence
from ai_data_memory.importer import import_chat
from ai_data_memory.knowledge import save_knowledge, add_knowledge_link
from ai_data_memory.models import ChatInput, utc_now
from ai_data_memory.workflow import begin_task


class EvidenceFallbackTests(unittest.TestCase):
    def setUp(self):
        self.db = Database(':memory:')

    def tearDown(self):
        self.db.close()

    def passage(self, key, text, project='alpha', partial=False, role='user'):
        result = import_chat(self.db, ChatInput(key, 'Synthetic evidence test',
            [{'role': role, 'text': text}], project_id=project,
            metadata={'partial': partial}))
        return self.db.conn.execute('SELECT id FROM passages WHERE source_version_id=?',
                                   (result['source_version_id'],)).fetchone()[0]

    def record(self, key, text, **kwargs):
        passage = self.passage(key, text)
        return save_knowledge(self.db, text, 'decision', passage,
            authority='user_decision',
            verification='source_checked', verified_at=utc_now(),
            evidence='Exact synthetic fixture excerpt', **kwargs)

    def test_related_record_cannot_hide_answer_passage(self):
        self.record('related', 'Copper calibration needs a qualified technician.')
        answer = self.passage('answer', 'Copper calibration interval is 17 days.')
        result = resolve_evidence(self.db, 'copper calibration interval', project_id='alpha',
                                  required_claims=['interval is 17 days'])
        self.assertTrue(result['retrieval']['passage_fallback_searched'])
        self.assertEqual(result['evidence_state'], 'supported')
        self.assertIn(answer, result['coverage']['claims'][0]['covered_by'])
        self.assertEqual(result['assessment_scope'], 'literal_checklist_only')
        self.assertTrue(result['assessment_required'])

    def test_related_candidates_do_not_become_supported_without_review(self):
        self.record('related', 'Copper calibration needs a qualified technician.')
        result = begin_task(self.db, 'copper calibration interval', project_id='alpha',
                            expand_evidence=True)
        self.assertEqual(result['evidence_state'], 'coverage_not_reviewed')
        self.assertFalse(result['coverage']['checked'])
        missing = resolve_evidence(self.db, 'copper calibration interval', project_id='alpha',
                                   required_claims=['interval is 17 days'])
        self.assertEqual(missing['evidence_state'], 'insufficient_indexed_evidence')

    def test_conflicting_decisions_are_not_silently_resolved(self):
        first = self.record('a', 'Copper interval is 17 days.')
        second = self.record('b', 'Copper interval is 24 days.')
        add_knowledge_link(self.db, first['id'], 'contradicts', second['id'])
        result = resolve_evidence(self.db, 'copper interval', project_id='alpha',
                                  required_claims=['interval is 17 days'])
        self.assertEqual(result['evidence_state'], 'conflicting_evidence')
        self.assertTrue(any('conflicting_evidence' in e['flags'] for e in result['evidence']))

    def test_partial_source_and_missing_answer_are_explicit(self):
        self.passage('partial', 'Copper observation includes a red indicator.', partial=True)
        result = resolve_evidence(self.db, 'copper observation', project_id='alpha',
                                  required_claims=['red indicator', 'operating voltage is 12'])
        self.assertEqual(result['evidence_state'], 'partially_supported')
        self.assertIn('partial_source_coverage', result['limitations'])
        absent = resolve_evidence(self.db, 'unindexedquasar', project_id='alpha')
        self.assertEqual(absent['evidence_state'], 'insufficient_indexed_evidence')
        self.assertEqual(absent['evidence'], [])

    def test_project_isolation_and_changing_topic(self):
        self.passage('a', 'Copper interval is 17 days.', project='alpha')
        wrong = self.passage('b', 'Copper interval is 24 days.', project='beta')
        result = resolve_evidence(self.db, 'copper interval', project_id='alpha',
                                  required_claims=['interval is 24 days'])
        self.assertEqual(result['evidence_state'], 'insufficient_indexed_evidence')
        self.assertNotIn(wrong, [e['passage_id'] for e in result['evidence']])
        fresh = resolve_evidence(self.db, 'copper interval', project_id='alpha',
                                 changing_topic=True, required_claims=['interval is 17 days'])
        self.assertEqual(fresh['evidence_state'], 'evidence_needs_fresh_verification')

    def test_budget_invalidates_omitted_coverage(self):
        for index in range(8):
            self.passage(str(index), 'Copper interval ' + str(index) + ' ' + 'long detail ' * 300)
        result = resolve_evidence(self.db, 'copper interval', project_id='alpha',
            max_context_chars=2000, required_claims=['not anywhere in the indexed text'])
        self.assertLessEqual(len(json.dumps(result, ensure_ascii=False)), 2000)
        self.assertEqual(result['context_chars'], len(json.dumps(result, ensure_ascii=False)))
        returned = {e['passage_id'] for e in result['evidence']}
        self.assertTrue(all(set(c['covered_by']) <= returned for c in result['coverage']['claims']))
        self.assertGreater(result['retrieval']['omitted_count'], 0)

    def test_review_due_and_authority_remain_distinct_from_support(self):
        passage = self.passage('assistant', 'Copper interval is 17 days.', role='assistant')
        save_knowledge(self.db, 'Copper interval is 17 days.', 'fact', passage,
            authority='assistant_suggestion', verification='source_checked',
            evidence='Exact historical synthetic suggestion',
            verified_at='2020-01-01T00:00:00+00:00',
            review_after='2021-01-01T00:00:00+00:00')
        result = resolve_evidence(self.db, 'copper interval', project_id='alpha',
                                  required_claims=['interval is 17 days'])
        self.assertEqual(result['evidence_state'], 'evidence_needs_fresh_verification')
        found = next(e for e in result['evidence'] if e['passage_id'] == passage)
        self.assertEqual(found['authority'], 'assistant_suggestion')
        self.assertEqual(found['verification'], 'source_checked')
        self.assertEqual(found['role'], 'assistant')


if __name__ == '__main__':
    unittest.main()
