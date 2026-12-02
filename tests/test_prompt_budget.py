import json
import unittest
from unittest.mock import patch

from ai_data_memory.evidence import _excerpt, resolve_evidence


class PromptBudgetTests(unittest.TestCase):
    def packet(self, texts, budget=4000, **kwargs):
        rows = [dict(passage_id=str(i), source_version_id='v', source_id='s',
            source_uri='synthetic:budget', project_id='alpha', text=text,
            role='user', current=True, partial_source=False,
            created_at='2026-11-04T00:00:00+00:00',
            source_updated_at='2026-11-04T00:00:00+00:00')
            for i, text in enumerate(texts)]
        with patch('ai_data_memory.evidence.search_knowledge', return_value={'results': [], 'omitted_count': 0}), \
             patch('ai_data_memory.evidence.search_memory', return_value={'results': rows}):
            return resolve_evidence(None, 'copper interval', project_id='alpha',
                max_context_chars=budget, include_related=False, **kwargs)

    def test_checklist_cleanup_updates_omissions_and_follow_up(self):
        packet = self.packet(['copper'] * 4, budget=3000,
                             required_claims=['copper'] * 32)
        returned = {e['passage_id'] for e in packet['evidence']}
        removed = set(map(str, range(4))) - returned
        self.assertTrue(removed)
        self.assertEqual(packet['retrieval']['omitted_count'], len(removed))
        self.assertIn('context_budget_or_candidate_limit', packet['limitations'])
        self.assertTrue(set(packet['follow_up']['passage_ids']) <= removed)
        self.assertTrue(packet['follow_up']['passage_ids'])
        self.assertEqual(next(iter(packet)), 'follow_up')
        self.assertTrue(all(set(c['covered_by']) <= returned for c in packet['coverage']['claims']))
        self.assertEqual(packet['evidence_state'], 'coverage_not_reviewed')
        self.assertLessEqual(len(json.dumps(packet, ensure_ascii=False)), 3000)
        self.assertEqual(packet['context_chars'], len(json.dumps(packet, ensure_ascii=False)))

    def test_complete_short_source_survives_before_large_excerpt(self):
        packet = self.packet(['copper ' + 'detail ' * 160,
                              'copper ' + 'detail ' * 160,
                              'copper ' + 'detail ' * 160,
                              'Copper interval is 17 days.'])
        self.assertTrue(any(e['passage_id'] == '3' and not e['text_truncated']
                            for e in packet['evidence']))
        self.assertLessEqual(len(json.dumps(packet, ensure_ascii=False)), 4000)
        self.assertEqual(packet['context_chars'], len(json.dumps(packet, ensure_ascii=False)))
        self.assertIn('follow_up', packet)
        self.assertEqual(next(iter(packet)), 'follow_up')

    def test_query_window_retains_tail_and_exact_offset(self):
        text = 'ordinary background ' * 30 + 'Copper interval is 17 days. ' + 'more background ' * 10
        excerpt, offset = _excerpt(text, 'copper interval', 120)
        self.assertIn('Copper interval is 17 days.', excerpt)
        self.assertEqual(excerpt, text[offset:offset + len(excerpt)])

    def test_no_evidence_does_not_become_supported(self):
        with patch('ai_data_memory.evidence.search_knowledge', return_value={'results': [], 'omitted_count': 0}), \
             patch('ai_data_memory.evidence.search_memory', return_value={'results': []}):
            packet = resolve_evidence(None, 'absent', include_related=False)
        self.assertEqual(packet['evidence'], [])
        self.assertEqual(packet['status'], 'research_required')


if __name__ == '__main__':
    unittest.main()
