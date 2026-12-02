"""Browser release inventories preserve manifests without pairing secrets."""
import unittest
from ai_data_memory.version_history import source_files

class BrowserSourceHistoryTests(unittest.TestCase):
    def test_browser_assets_and_no_pairing_configuration(self):
        files=source_files()
        self.assertIn('browser-extension/timetree/manifest.json',files)
        self.assertIn('tests/test_timetree_extension.cjs',files)
        self.assertNotIn('data/browser-bridge/pairing.dpapi',files)
        self.assertNotIn('connections.json',files)
        self.assertNotIn('.codex/config.toml',files)

if __name__=='__main__':unittest.main()
