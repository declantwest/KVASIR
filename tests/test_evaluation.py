import unittest

from ai_data_memory.evaluation import run_evaluation


class EvaluationTests(unittest.TestCase):
    def test_retrieval_and_restore_evaluation(self):
        result = run_evaluation()
        self.assertEqual(result["status"], "passed", result)
        self.assertEqual(result["passed"], result["total"])
        self.assertFalse(result["synthetic_data_in_production"])


if __name__ == "__main__":
    unittest.main()
