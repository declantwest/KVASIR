import sqlite3
import unittest
from pathlib import Path

from ai_data_memory.database import Database
from ai_data_memory.importer import import_chat
from ai_data_memory.embedding_preparation import prepare_passage, PREPARATION_VERSION
from ai_data_memory.embedding_store import (register_config, save_prepared, store_vector,
    decode_vector, enqueue_jobs, claim_jobs, complete_job, fail_job, coverage)


class EmbeddingStoreTests(unittest.TestCase):
    def setUp(self):
        self.db = Database(':memory:')
        result = import_chat(self.db, {'external_id':'embedding-test','title':'Example',
            'project_id':'example','messages':[{'role':'user','text':'Use a cobalt finish.'}]})
        self.pid = self.db.conn.execute('SELECT id FROM passages WHERE source_version_id=?',
                                       (result['source_version_id'],)).fetchone()[0]
        self.cfg = register_config(self.db,'test-model','immutable-revision',3,PREPARATION_VERSION)

    def tearDown(self):
        self.db.close()

    def test_provenance_dimension_and_immutable_vectors(self):
        item = prepare_passage(self.db,self.pid)[0]
        prepared = save_prepared(self.db,item)
        self.assertEqual(prepared,save_prepared(self.db,item))
        self.assertTrue(store_vector(self.db,prepared,self.cfg['id'],[3,0,4]))
        self.assertFalse(store_vector(self.db,prepared,self.cfg['id'],[0,1,0]))
        row=self.db.conn.execute('SELECT * FROM passage_embeddings').fetchone()
        self.assertAlmostEqual(decode_vector(row['vector'],3)[0],.6,places=6)
        with self.assertRaises(ValueError):store_vector(self.db,prepared,self.cfg['id'],[1,2])
        with self.assertRaises(ValueError):save_prepared(self.db,{**item,'text_hash':'bad'})
        with self.assertRaises(sqlite3.IntegrityError):
            self.db.conn.execute('UPDATE passage_embeddings SET dimensions=1')
        other=register_config(self.db,'test-model','other-revision',3,PREPARATION_VERSION)
        self.assertNotEqual(self.cfg['id'],other['id'])
        self.assertTrue(store_vector(self.db,prepared,other['id'],[0,1,0]))

    def test_transactional_queue_and_resumable_leases(self):
        self.assertEqual(self.db.conn.execute('SELECT count(*) FROM passage_embedding_queue').fetchone()[0],1)
        with self.assertRaises(RuntimeError):
            with self.db.transaction():
                import_chat(self.db,{'external_id':'rolled-back','title':'x','messages':[{'text':'lost','role':'user'}]})
                raise RuntimeError('interrupt')
        self.assertEqual(self.db.conn.execute('SELECT count(*) FROM passage_embedding_queue').fetchone()[0],1)
        self.assertEqual(enqueue_jobs(self.db,self.cfg['id']),1)
        self.assertEqual(enqueue_jobs(self.db,self.cfg['id']),0)
        job=claim_jobs(self.db,self.cfg['id'],'worker')[0]
        self.assertEqual(job['attempts'],1)
        self.assertEqual(claim_jobs(self.db,self.cfg['id'],'other'),[])
        self.db.conn.execute('UPDATE embedding_jobs SET lease_until=0')
        job=claim_jobs(self.db,self.cfg['id'],'other')[0]
        self.assertEqual(job['attempts'],2)
        with self.assertRaises(ValueError):complete_job(self.db,self.pid,self.cfg['id'],'worker')
        fail_job(self.db,self.pid,self.cfg['id'],'other','temporary',retry_delay=0)
        claim_jobs(self.db,self.cfg['id'],'other')
        complete_job(self.db,self.pid,self.cfg['id'],'other')
        self.assertEqual(coverage(self.db,self.cfg['id'])['indexed'],1)

    def test_early_extension_without_offsets_migrates_without_losing_sources(self):
        schema = (Path(__file__).parents[1] / 'ai_data_memory' / 'embeddings.sql').read_text()
        old_table = schema.split('CREATE TABLE IF NOT EXISTS embedding_prepared (', 1)[1].split('\n);', 1)[0]
        old_table = '\n'.join(line for line in old_table.splitlines() if 'start_char INTEGER' not in line)
        self.db.conn.execute('DROP TABLE embedding_prepared')
        self.db.conn.execute('CREATE TABLE embedding_prepared (' + old_table + '\n)')
        self.db._initialize()
        item = prepare_passage(self.db, self.pid)[0]
        prepared_id = save_prepared(self.db, item)
        row = self.db.conn.execute('SELECT * FROM embedding_prepared WHERE id=?', (prepared_id,)).fetchone()
        self.assertEqual((row['start_char'], row['end_char']), (item['start_char'], item['end_char']))
        self.assertEqual(self.db.conn.execute('SELECT count(*) FROM passages').fetchone()[0], 1)


if __name__=='__main__':unittest.main()
