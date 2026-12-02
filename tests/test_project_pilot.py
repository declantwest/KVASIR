import tempfile
import unittest

from ai_data_memory.models import ROOT
from evaluations.task8_project_pilot import isolated_roundtrip


class ProjectPilotTests(unittest.TestCase):
    def test_capture_review_isolation_and_recovery_end_to_end(self):
        build = ROOT / '.build'
        build.mkdir(exist_ok=True)
        with tempfile.TemporaryDirectory(prefix='test-project-pilot-', dir=build) as folder:
            result = isolated_roundtrip(folder)
        self.assertEqual(result['status'], 'passed')
        self.assertTrue(result['identical_search_knowledge_and_counts_after_restore'])
        self.assertEqual(result['roundtrip_counts']['knowledge_records'], 1)
        self.assertEqual(result['roundtrip_counts']['candidate_review_events'], 1)


if __name__ == '__main__':
    unittest.main()
