import json
from pathlib import Path
import tempfile
import threading
import unittest
from urllib.error import HTTPError
from urllib.request import Request,urlopen

from ai_data_memory.database import Database
from ai_data_memory.embedding_indexer import run_indexing
from ai_data_memory.embedding_store import activate_config
from ai_data_memory.importer import import_chat
from ai_data_memory.local_search import SearchServer,_request,ensure_pipeline
from ai_data_memory.models import ROOT,ChatInput


class Provider:
    config={'model_id':'service-test','model_revision':'frozen-1','dimensions':3,'options':{}}
    def encode(self,texts):return [[1,0,0] for _ in texts]


class LocalSearchTests(unittest.TestCase):
    def setUp(self):
        directory=ROOT/'.test-runtime'
        directory.mkdir(exist_ok=True)
        self.temp=tempfile.TemporaryDirectory(dir=directory)
        self.path=Path(self.temp.name)/'memory.sqlite'
        with Database(self.path) as db:
            import_chat(db,ChatInput('service','Service source',[{'role':'user','text':'Copper wiring carries current.'}],project_id='service'))
            report=run_indexing(db,Provider())
            activate_config(db,report['config_id'])
        self.server=SearchServer(self.path,Provider())
        self.thread=threading.Thread(target=self.server.serve_forever,daemon=True)
        self.thread.start()
        self.state={'port':self.server.server_port,'token':self.server.token}

    def tearDown(self):
        self.server.shutdown()
        self.server.server_close()
        self.thread.join()
        self.temp.cleanup()

    def test_shared_engine_channels_original_evidence_and_progress(self):
        result=_request(self.state,'/search',{'query':'copper','mode':'hybrid'})
        self.assertEqual(result['effective_mode'],'hybrid')
        self.assertEqual(result['results'][0]['retrieval_method'],'both')
        self.assertEqual(result['results'][0]['text'],'Copper wiring carries current.')
        self.assertEqual(result['results'][0]['role'],'user')
        self.assertEqual(result['indexing_status']['coverage']['indexed'],1)
        self.assertTrue(_request(self.state,'/status')['running'])

    def test_token_origin_and_argument_guards(self):
        url=f'http://127.0.0.1:{self.server.server_port}/search'
        for headers in ({},{'X-Memory-Token':self.server.token,'Origin':'https://example.org'}):
            with self.assertRaises(HTTPError) as error:
                urlopen(Request(url,data=b'{}',headers=headers),timeout=2)
            self.assertEqual(error.exception.code,403)
        with self.assertRaises(HTTPError) as error:
            _request(self.state,'/search',{'query':'copper','mode':'wrong'})
        self.assertEqual(error.exception.code,400)


if __name__=='__main__':unittest.main()
