import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch
from ai_data_memory.models import ROOT, check_installation
from ai_data_memory.hooks import PROJECT_ROOT, project_for_directory


class LocationPolicyTests(unittest.TestCase):
    def test_moved_and_retired_installations_fail_closed(self):
        with tempfile.TemporaryDirectory(dir=ROOT / '.test-runtime') as temp:
            root = Path(temp)
            marker = root / 'installation.json'
            marker.write_text(json.dumps({'canonical_root': str(root / 'elsewhere')}))
            with self.assertRaisesRegex(RuntimeError, 'repair-location'):
                check_installation(root)
            marker.write_text(json.dumps({'canonical_root': str(root), 'retired': True}))
            with self.assertRaisesRegex(RuntimeError, 'retired'):
                check_installation(root)

    def test_cloud_destination_rejected(self):
        with tempfile.TemporaryDirectory(dir=ROOT / '.test-runtime') as temp:
            root = Path(temp)
            (root / 'installation.json').write_text(json.dumps({'canonical_root': str(root)}))
            with patch.dict('os.environ', {'OneDrive': str(root.parent)}):
                with self.assertRaisesRegex(RuntimeError, 'outside OneDrive'):
                    check_installation(root)

    def test_desktop_is_not_implicitly_connected(self):
        self.assertEqual(PROJECT_ROOT, ROOT)
        self.assertEqual(project_for_directory(ROOT), 'memory-system')
        with self.assertRaises(ValueError):
            project_for_directory(ROOT.parent / 'unrelated-desktop-folder')
