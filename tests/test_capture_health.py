import json
from pathlib import Path
import sqlite3
import tempfile
from concurrent.futures import ThreadPoolExecutor
import threading
import time
import unittest
from unittest.mock import patch

from ai_data_memory.database import Database
from ai_data_memory.capture_health import capture_health
from ai_data_memory.hooks import handle_event, process_event, PROJECT_ROOT
from ai_data_memory.models import ROOT


class CaptureHealthTests(unittest.TestCase):
    def setUp(self):
        (ROOT / '.build').mkdir(exist_ok=True)
        self.temp = tempfile.TemporaryDirectory(dir=ROOT / '.build')
        self.folder = Path(self.temp.name)
        self.path = self.folder / 'capture.sqlite'
        self.journal = self.folder / 'journal'
        with Database(self.path):
            pass

    def tearDown(self):
        self.temp.cleanup()

    def event(self, name='UserPromptSubmit', session='synthetic-health', **extra):
        return dict(hook_event_name=name, cwd=str(PROJECT_ROOT), session_id=session,
                    turn_id='turn1', **extra)

    def test_duplicate_retry_and_empty_stop_visible(self):
        with Database(self.path) as db:
            event = self.event(prompt='Synthetic distinctive capture health sentence.')
            handle_event(db, event)
            handle_event(db, event)
            handle_event(db, self.event('Stop', last_assistant_message=None))
            health = capture_health(db, journal_dir=self.journal)
            self.assertTrue(health['last_successful_prompt_capture'])
            self.assertTrue(health['last_retrieval_event'])
            self.assertIsNone(health['last_successful_completed_reply_capture'])
            self.assertEqual(health['checkpoint_health']['messages'], 1)
            self.assertTrue(any(e['duplicate'] for e in health['recent_events']))
            self.assertTrue(any(e['omission'] == 'no_completed_reply_text' for e in health['recent_events']))
            self.assertEqual(health['checkpoint_health']['status'], 'ok')
            self.assertEqual(health['partial_source_coverage']['partial_sources'], 1)

    def test_retry_journal_and_failure_exclude_source_text(self):
        event = self.event(prompt='SENSITIVE_SENTINEL_SHOULD_NOT_APPEAR_IN_JOURNAL')
        real = Database
        calls = 0
        def factory(*args, **kwargs):
            nonlocal calls
            calls += 1
            if calls == 1:
                raise sqlite3.OperationalError('database is locked')
            return real(*args, **kwargs)
        with patch('ai_data_memory.database.Database', side_effect=factory):
            process_event(event, database_path=self.path, journal_dir=self.journal)
        with self.assertRaises(ValueError):
            process_event(dict(event, cwd=str(PROJECT_ROOT.parent)), database_path=self.path,
                          journal_dir=self.journal)
        with Database(self.path) as db:
            health = capture_health(db, journal_dir=self.journal)
        self.assertEqual(len(health['recent_retries']), 1)
        self.assertEqual(len(health['recent_failures']), 1)
        self.assertNotIn('SENSITIVE_SENTINEL', ''.join(p.read_text() for p in self.journal.glob('*.json')))

    def test_actual_temporary_lock_and_concurrent_sessions(self):
        ready = threading.Event()
        def lock():
            conn = sqlite3.connect(self.path)
            conn.execute('BEGIN EXCLUSIVE')
            ready.set()
            time.sleep(.2)
            conn.rollback()
            conn.close()
        thread = threading.Thread(target=lock)
        thread.start()
        ready.wait(2)
        process_event(self.event(prompt='Temporary lock waits without losing capture.'),
                      database_path=self.path, journal_dir=self.journal)
        thread.join()
        with ThreadPoolExecutor(max_workers=2) as pool:
            futures = [pool.submit(process_event, self.event(session=f'concurrent-{i}',
                prompt=f'Concurrent synthetic capture {i}.'), database_path=self.path,
                journal_dir=self.journal) for i in range(2)]
            for future in futures:
                future.result(timeout=20)
        with Database(self.path) as db:
            self.assertEqual(capture_health(db, journal_dir=self.journal)['checkpoint_health']['messages'], 3)
            self.assertEqual(db.integrity_check()['integrity'], 'ok')

    def test_failure_journal_when_database_cannot_open(self):
        with patch('ai_data_memory.database.Database', side_effect=sqlite3.OperationalError('database is locked')):
            with self.assertRaises(sqlite3.OperationalError):
                process_event(self.event(prompt='Synthetic no-store event.'), database_path=self.path,
                              journal_dir=self.journal, attempts=2)
        entries = [json.loads(p.read_text()) for p in self.journal.glob('*.json')]
        self.assertEqual(entries[0]['outcome'], 'failed')
        self.assertEqual(entries[0]['attempts'], 2)

    def test_real_persistent_lock_fails_and_journals_with_short_budget(self):
        lock = sqlite3.connect(self.path)
        lock.execute('BEGIN EXCLUSIVE')
        started = time.monotonic()
        try:
            with self.assertRaises(sqlite3.OperationalError):
                process_event(self.event(prompt='Persistent lock synthetic event.'),
                              database_path=self.path, journal_dir=self.journal,
                              attempts=2, busy_timeout_ms=25)
            self.assertLess(time.monotonic() - started, 1.0)
        finally:
            lock.rollback()
            lock.close()
        entries = [json.loads(p.read_text()) for p in self.journal.glob('*.json')]
        self.assertEqual(entries[0]['outcome'], 'failed')
        self.assertEqual(entries[0]['attempts'], 2)
        with Database(self.path) as db:
            self.assertEqual(db.conn.execute('PRAGMA busy_timeout').fetchone()[0], 10000)


if __name__ == '__main__':
    unittest.main()
