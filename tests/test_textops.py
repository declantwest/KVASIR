"""Accelerator parity, Unicode handling, and bounded chunks."""
import random
import unittest
from ai_data_memory import textops


class TextOperationsTests(unittest.TestCase):
    def test_unicode_parity(self):
        samples = ["", " \t\n", " a  b\r\n", "A\u00a0B\u2003C", "😀 café\t中文"]
        rng = random.Random(43)
        alphabet = "abc 😀\t\n\r\u00a0\u2003é中文"
        samples.extend("".join(rng.choice(alphabet) for _ in range(1000)) for _ in range(30))
        for sample in samples:
            expected = " ".join(sample.split())
            self.assertEqual(textops.normalize_text_python(sample), expected)
            self.assertEqual(textops.normalize_text(sample), expected)

    def test_chunks(self):
        self.assertEqual(textops.chunk_text(" ab cd ef ", 4), ["ab", "cd", "ef"])
        self.assertEqual(textops.chunk_text("abcdefgh", 3), ["abc", "def", "gh"])
        self.assertEqual(textops.chunk_text("   "), [])
        for invalid in (0, -1, True, 1.5):
            with self.assertRaises(ValueError):
                textops.chunk_text("abc", invalid)


if __name__ == "__main__":
    unittest.main()
