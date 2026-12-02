import unittest

from ai_data_memory.database import Database
from ai_data_memory.embedding_indexer import ensure_configuration, index_batch, run_indexing
from ai_data_memory.embedding_store import claim_jobs, coverage, enqueue_jobs
from ai_data_memory.importer import import_chat
from ai_data_memory.models import ChatInput


class FakeProvider:
    config = {'model_id': 'synthetic-test', 'model_revision': 'immutable-r1',
              'dimensions': 3, 'options': {'vector_normalization': 'l2-float32-v1'}}

    def __init__(self):
        self.calls = []
        self.fail = False
        self.interrupt = False

    def encode(self, texts):
        self.calls.append(list(texts))
        if self.interrupt:
            raise KeyboardInterrupt()
        if self.fail:
            raise RuntimeError('synthetic retry failure')
        return [[1, len(text) % 13 + 1, len(text) % 7 + 1] for text in texts]


class EmbeddingIndexerTests(unittest.TestCase):
    def setUp(self):
        self.db = Database(':memory:')
        self.provider = FakeProvider()

    def tearDown(self):
        self.db.close()

    def chat(self, external, text, role='user'):
        return import_chat(self.db, ChatInput(external, 'Indexer test',
                           [{'role': role, 'text': text}], project_id='index-test'))

    def count(self, table):
        return self.db.conn.execute('SELECT count(*) FROM ' + table).fetchone()[0]

    def test_resumes_all_versions_without_duplicate_vectors_and_bounded_encoding(self):
        self.chat('a', 'Old copper choice. ' * 65)
        self.chat('a', 'Corrected silver choice. ' * 65)
        self.chat('b', 'Another independent message.')
        self.chat('system', 'Internal excluded material.', 'system')
        first = run_indexing(self.db, self.provider, batch_size=2, max_batches=1)
        self.assertGreater(first['coverage']['pending'], 0)
        final = run_indexing(self.db, self.provider, batch_size=2)
        self.assertEqual(final['coverage']['pending'], 0)
        self.assertEqual(final['coverage']['failed'], 0)
        self.assertEqual(final['coverage']['excluded'], 1)
        self.assertGreater(final['coverage']['indexed'], final['current_coverage']['indexed'])
        self.assertTrue(all(len(batch) <= 2 for batch in self.provider.calls))
        vectors = self.count('passage_embeddings')
        calls = len(self.provider.calls)
        repeated = run_indexing(self.db, self.provider, batch_size=2)
        self.assertEqual(repeated['enqueued'], 0)
        self.assertEqual(repeated['batches'], 0)
        self.assertEqual(self.count('passage_embeddings'), vectors)
        self.assertEqual(len(self.provider.calls), calls)
        self.assertIsNone(self.db.conn.execute('SELECT active_config_id FROM embedding_settings').fetchone()[0])

    def test_failed_batch_retries_and_all_chunks_commit_atomically(self):
        self.chat('one', 'Long evidence statement. ' * 100)
        config = ensure_configuration(self.db, self.provider)
        enqueue_jobs(self.db, config['id'])
        self.provider.fail = True
        failed = index_batch(self.db, self.provider, config['id'], batch_size=2, retry_delay=0)
        self.assertGreater(failed['failed'], 0)
        self.assertEqual(self.count('passage_embeddings'), 0)
        self.assertGreater(self.count('embedding_prepared'), 0)
        self.provider.fail = False
        fixed = run_indexing(self.db, self.provider, config['id'], batch_size=2)
        self.assertEqual(fixed['coverage']['pending'], 0)
        self.assertGreater(self.count('passage_embeddings'), 0)
        generated = self.count('passage_embeddings')
        # Simulate crash after a vector commit but before an obsolete checkpoint.
        self.db.conn.execute("UPDATE embedding_jobs SET status='pending' WHERE config_id=?", (config['id'],))
        reused = run_indexing(self.db, self.provider, config['id'], batch_size=2)
        self.assertEqual(reused['vectors_generated'], 0)
        self.assertEqual(reused['vectors_reused'], generated)
        self.assertEqual(self.count('passage_embeddings'), generated)

    def test_expired_leases_and_graceful_interruption_recover(self):
        self.chat('one', 'Resumable copper evidence.')
        config = ensure_configuration(self.db, self.provider)
        enqueue_jobs(self.db, config['id'])
        claimed = claim_jobs(self.db, config['id'], 'dead-worker')
        self.assertEqual(len(claimed), 1)
        self.db.conn.execute('UPDATE embedding_jobs SET lease_until=0')
        self.provider.interrupt = True
        with self.assertRaises(KeyboardInterrupt):
            index_batch(self.db, self.provider, config['id'])
        self.assertEqual(coverage(self.db, config['id'])['pending'], 1)
        self.assertEqual(coverage(self.db, config['id'])['running'], 0)
        self.provider.interrupt = False
        final = run_indexing(self.db, self.provider, config['id'])
        self.assertEqual(final['coverage']['indexed'], 1)


if __name__ == '__main__':
    unittest.main()
