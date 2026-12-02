import io
import json
from pathlib import Path
import tempfile
import threading
import unittest
from unittest.mock import patch

from ai_data_memory import local_embeddings as module
from ai_data_memory.models import ROOT


class Bridge:
    def __init__(self, blocked=False):
        self.stdin = io.StringIO()
        self.stopped = threading.Event()
        self.stdout = self if blocked else io.StringIO('{"vectors":[[1.0,0.0]]}\n')

    def poll(self):
        return None

    def readline(self):
        self.stopped.wait(2)
        return ''

    def terminate(self):
        self.stopped.set()

    def wait(self, timeout=None):
        return 0


class LocalProviderGuards(unittest.TestCase):
    def setUp(self):
        directory = ROOT / '.test-runtime'
        directory.mkdir(exist_ok=True)
        self.temporary = tempfile.TemporaryDirectory(dir=directory)
        self.root = Path(self.temporary.name)
        self.manifest_path = self.root / 'manifest.json'
        executable = self.root / '.venv/Scripts/python.exe'
        executable.parent.mkdir(parents=True)
        executable.touch()
        self.manifest = {'config': {'model_revision': 'same-weights', 'options': {'max_tokens': 256}},
                         'sha256': {'tokenizer.json': 'old-tokenizer'}}
        self.write(self.manifest)

    def tearDown(self):
        self.temporary.cleanup()

    def write(self, value):
        self.manifest_path.write_text(json.dumps(value), encoding='utf-8')

    def test_changed_manifest_cannot_relabel_an_existing_provider(self):
        with patch.object(module, 'MANIFEST', self.manifest_path):
            provider = module.LocalEmbeddingProvider()
            self.write({**self.manifest, 'sha256': {'tokenizer.json': 'new-tokenizer'}})
            with patch.object(module.subprocess, 'Popen') as spawn:
                with self.assertRaisesRegex(module.EmbeddingUnavailable, 'configuration changed'):
                    provider.encode(['question'])
                spawn.assert_not_called()

    def test_same_revision_with_different_manifest_cannot_reuse_old_bridge(self):
        old_key = module._fingerprint(self.manifest)
        self.write({**self.manifest, 'sha256': {'tokenizer.json': 'new-tokenizer'}})
        bridge = Bridge()
        with patch.object(module, 'MANIFEST', self.manifest_path), patch.object(module, 'ROOT', self.root), \
                patch.object(module, '_bridges', {old_key: Bridge()}), \
                patch.object(module.subprocess, 'Popen', return_value=bridge) as spawn:
            provider = module.LocalEmbeddingProvider()
            self.assertEqual(provider.encode(['question']), [[1.0, 0.0]])
            spawn.assert_called_once()
            self.assertNotEqual(spawn.call_args.args[0][-1], old_key)

    def test_hung_owned_bridge_times_out_for_keyword_fallback(self):
        bridge = Bridge(blocked=True)
        with patch.object(module, 'MANIFEST', self.manifest_path), \
                patch.object(module, '_bridges', {module._fingerprint(self.manifest): bridge}), \
                patch.object(module, 'INFERENCE_TIMEOUT_SECONDS', 0.01):
            provider = module.LocalEmbeddingProvider()
            with self.assertRaisesRegex(module.EmbeddingUnavailable, 'timed out'):
                provider.encode(['question'])
            self.assertTrue(bridge.stopped.is_set())


if __name__ == '__main__':
    unittest.main()
