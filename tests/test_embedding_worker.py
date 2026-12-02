import tempfile
from pathlib import Path
import unittest
from unittest.mock import patch

from ai_data_memory.database import Database
from ai_data_memory.embedding_indexer import ensure_configuration
from ai_data_memory.embedding_store import activate_config, coverage, enqueue_jobs
from ai_data_memory.embedding_worker import WorkerLock, _paths, ensure_worker, run_worker, worker_status
from ai_data_memory.importer import import_chat
from ai_data_memory.models import ChatInput, ROOT, utc_now


class FakeProvider:
    config = {'model_id': 'synthetic-worker', 'model_revision': 'frozen-1',
              'dimensions': 3, 'options': {}}

    def encode(self, texts):
        return [[1., .5, .25] for _ in texts]


class UnavailableProvider(FakeProvider):
    def encode(self, texts):
        raise RuntimeError('Local model files are unavailable')


class WorkerTests(unittest.TestCase):
    def setUp(self):
        runtime = ROOT / '.test-runtime'
        runtime.mkdir(exist_ok=True)
        self.temporary = tempfile.TemporaryDirectory(dir=runtime)
        self.database = Path(self.temporary.name) / 'memory.sqlite'
        self.provider = FakeProvider()
        with Database(self.database) as db:
            self.config = ensure_configuration(db, self.provider)

    def tearDown(self):
        # Worker diagnostics live under the mandated project data directory.
        _, key, directory = _paths(self.database)
        for suffix in ('.lock', '.json', '.log'):
            path = directory / (key + suffix)
            if path.exists():
                path.unlink()
        self.temporary.cleanup()

    def add(self, text='A new sourced memory.', external_id='one'):
        with Database(self.database) as db:
            return import_chat(db, ChatInput(external_id, 'Worker test',
                               [{'role': 'user', 'text': text}], project_id='worker-project'))

    def activate(self):
        with Database(self.database) as db:
            activate_config(db, self.config['id'])

    def test_ingestion_queue_is_atomic_and_new_corrections_index(self):
        self.add()
        with Database(self.database) as db:
            count = db.conn.execute('SELECT count(*) FROM passage_embedding_queue').fetchone()[0]
            with self.assertRaises(RuntimeError):
                with db.transaction():
                    import_chat(db, ChatInput('rollback', 'Rollback', [{'role': 'user', 'text': 'Never committed.'}]))
                    raise RuntimeError('abort')
            self.assertEqual(db.conn.execute('SELECT count(*) FROM passage_embedding_queue').fetchone()[0], count)
        self.activate()
        run_worker(self.database, provider=self.provider, max_cycles=2, poll_seconds=0)
        corrected = self.add('The corrected sourced memory.')
        run_worker(self.database, provider=self.provider, max_cycles=2, poll_seconds=0)
        with Database(self.database) as db:
            self.assertEqual(coverage(db, self.config['id'], include_history=True)['indexed'], 2)
            self.assertEqual(db.conn.execute('SELECT count(*) FROM source_versions').fetchone()[0], 2)
            self.assertEqual(db.conn.execute('SELECT count(*) FROM passage_embeddings').fetchone()[0], 2)
            self.assertEqual(db.conn.execute('SELECT source_version_id FROM source_heads').fetchone()[0], corrected['source_version_id'])
        self.assertFalse(worker_status(self.database)['running'])

    def test_singleton_and_duplicate_start_do_not_load_or_spawn(self):
        self.activate()
        first, second = WorkerLock(self.database), WorkerLock(self.database)
        try:
            self.assertTrue(first.acquire())
            self.assertFalse(second.acquire())
            with patch('ai_data_memory.embedding_worker.subprocess.Popen') as spawn:
                self.assertTrue(ensure_worker(self.database)['running'])
                spawn.assert_not_called()
            self.assertEqual(run_worker(self.database, provider=self.provider, max_cycles=1)['status'], 'already_running')
        finally:
            second.close()
            first.close()
        self.assertTrue(second.acquire())
        second.close()

    def test_restart_recovers_dead_worker_lease_immediately(self):
        self.add()
        self.activate()
        _, key, _ = _paths(self.database)
        with Database(self.database) as db:
            enqueue_jobs(db, self.config['id'])
            db.conn.execute("""UPDATE embedding_jobs SET status='running',lease_owner=?,
                lease_until=9999999999,attempts=1,updated_at=?""", ('worker-' + key + '-dead', utc_now()))
        run_worker(self.database, provider=self.provider, max_cycles=1, poll_seconds=0)
        with Database(self.database) as db:
            self.assertEqual(coverage(db, self.config['id'], include_history=True)['indexed'], 1)

    def test_unavailable_model_leaves_keyword_evidence_and_jobs_pending(self):
        self.add('ExactIdentifier remains immediately available.')
        self.activate()
        report = run_worker(self.database, provider=UnavailableProvider(), max_cycles=1, poll_seconds=0)
        self.assertEqual(report['last_status'], 'model_unavailable')
        with Database(self.database) as db:
            self.assertEqual(coverage(db, self.config['id'], include_history=True)['pending'], 1)
            self.assertEqual(db.conn.execute('SELECT attempts FROM embedding_jobs').fetchone()[0], 0)
            self.assertEqual(db.conn.execute('SELECT text FROM passages').fetchone()[0], 'ExactIdentifier remains immediately available.')

    def test_unconfigured_database_does_not_spawn(self):
        with patch('ai_data_memory.embedding_worker.subprocess.Popen') as spawn:
            self.assertEqual(ensure_worker(self.database)['reason'], 'no_active_configuration')
            spawn.assert_not_called()


if __name__ == '__main__':
    unittest.main()
