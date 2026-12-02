"""Plumbing and policy tests use synthetic vectors, not a model-quality claim."""
import json
import unittest
from unittest.mock import patch

from ai_data_memory.database import Database
from ai_data_memory.importer import import_chat
from ai_data_memory.models import ChatInput
from ai_data_memory.embedding_indexer import run_indexing
from ai_data_memory.embedding_store import activate_config
from ai_data_memory.search import search_memory, search_keywords
from ai_data_memory.vector_search import search_vectors
from ai_data_memory.evidence import resolve_evidence
from ai_data_memory.workflow import begin_task
from ai_data_memory.concepts import configure_concept_policy, search_related


class SyntheticProvider:
    config = {'model_id': 'synthetic-policy-test', 'model_revision': 'fixed-r1',
              'dimensions': 3, 'options': {}}

    def encode(self, texts):
        return [[1, 0, 0] if any(word in text.lower() for word in ('bicycle', 'pedal', 'cycle'))
                else [0, 1, 0] for text in texts]


class HybridSearchTests(unittest.TestCase):
    def setUp(self):
        self.db = Database(':memory:')
        self.provider = SyntheticProvider()

    def tearDown(self):
        self.db.close()

    def chat(self, name, text, project='alpha'):
        result = import_chat(self.db, ChatInput(name, 'Transport',
            [{'role': 'user', 'text': text, 'created_at': '2026-11-04T12:00:00+00:00'}], project_id=project))
        return self.db.conn.execute('SELECT id FROM passages WHERE source_version_id=?',
                                    (result['source_version_id'],)).fetchone()[0]

    def index(self):
        result = run_indexing(self.db, self.provider)
        activate_config(self.db, result['config_id'], 'hybrid')

    def vectors(self, *args, **kwargs):
        kwargs['provider'] = self.provider
        return search_vectors(*args, **kwargs)

    def test_paraphrase_channels_fusion_and_keyword_contract(self):
        pid = self.chat('bike', 'A bicycle supports inexpensive travel.')
        self.chat('other', 'Lunar quartz is blue.')
        self.index()
        result = search_memory(self.db, 'pedal', project_id='alpha', provider=self.provider)
        self.assertEqual([item['passage_id'] for item in result['results']], [pid])
        self.assertEqual(result['results'][0]['retrieval_method'], 'vector')
        self.assertEqual(result['results'][0]['text'], 'A bicycle supports inexpensive travel.')
        both = search_memory(self.db, 'bicycle', project_id='alpha', provider=self.provider)
        self.assertEqual(both['results'][0]['retrieval_method'], 'both')
        self.assertEqual(both['results'][0]['retrieval_channels'], ['keyword', 'vector'])
        self.assertFalse(both['results'][0]['verified'])
        self.assertEqual(search_memory(self.db, 'bicycle', mode='keyword'),
                         search_keywords(self.db, 'bicycle'))
        self.assertEqual(result['indexing']['pending'], 0)

    def test_unavailable_falls_back_and_corrections_project_history_stay_scoped(self):
        old = self.chat('changed', 'The bicycle is red.')
        self.index()
        self.chat('changed', 'Lunar quartz replaces the previous choice.')
        other = self.chat('other-project', 'The bicycle is blue.', 'beta')
        self.index()
        current = search_memory(self.db, 'pedal', project_id='alpha', provider=self.provider)
        self.assertEqual(current['results'], [])
        history = search_memory(self.db, 'pedal', project_id='alpha', include_history=True,
                                provider=self.provider)
        self.assertIn(old, [item['passage_id'] for item in history['results']])
        self.assertNotIn(other, [item['passage_id'] for item in history['results']])
        with patch('ai_data_memory.vector_search.search_vectors', side_effect=RuntimeError('model absent')):
            fallback = search_memory(self.db, 'quartz', project_id='alpha')
        self.assertEqual(fallback['effective_mode'], 'keyword')
        self.assertEqual(fallback['fallback']['detail'], 'model absent')
        self.assertEqual(fallback['results'][0]['retrieval_channels'], ['keyword'])

    def test_evidence_and_task_start_share_engine_channels_and_budget(self):
        self.chat('bike', 'A bicycle supports inexpensive travel.')
        self.index()
        with patch('ai_data_memory.vector_search.search_vectors', side_effect=self.vectors):
            for resolver in (resolve_evidence, begin_task):
                packet = resolver(self.db, 'pedal', 'alpha', max_context_chars=3000, include_related=False)
                self.assertEqual(packet['evidence'][0]['retrieval_channels'], ['vector'])
                self.assertEqual(packet['retrieval']['effective_mode'], 'hybrid')
                self.assertLessEqual(len(json.dumps(packet, ensure_ascii=False)), 3000)

    def test_related_semantic_suggestions_obey_allowlist_and_keyword_override(self):
        self.chat('local', 'Lunar quartz is blue.')
        beta = self.chat('allowed', 'A bicycle supports inexpensive travel.', 'beta')
        gamma = self.chat('forbidden', 'A bicycle supports expensive travel.', 'gamma')
        self.index()
        configure_concept_policy(self.db, 'alpha', ['beta'], automatic=True)
        with patch('ai_data_memory.vector_search.search_vectors', side_effect=self.vectors):
            packet = search_related(self.db, 'pedal', 'alpha')
            self.assertEqual([item['source']['passage_id'] for item in packet['related_context']], [beta])
            self.assertNotIn(gamma, json.dumps(packet))
            self.assertEqual(packet['related_context'][0]['relation'], 'suggested_semantic_similarity')
            self.assertEqual(packet['related_context'][0]['source']['role'], 'user')
            self.assertEqual(search_related(self.db, 'pedal', 'alpha', mode='keyword')['related_context'], [])
            self.assertEqual(search_related(self.db, 'pedal', 'alpha', eligible_projects=[])['related_context'], [])


if __name__ == '__main__':
    unittest.main()
