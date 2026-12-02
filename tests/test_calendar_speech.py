import unittest
from ai_data_memory.voice_service import spoken_text
class CalendarSpeechTests(unittest.TestCase):
    def test_date_and_adjacent_times(self):
        text=spoken_text('- 2026-11-10 | 9:30 AM 10:30 AM Lecture [S1]')
        self.assertIn('November tenth, two thousand and twenty six',text)
        self.assertIn('from nine thirty, A M to ten thirty, A M',text)
        self.assertTrue(text.endswith('.'))
        self.assertNotIn('[S1]',text)
    def test_range_and_zero_minutes(self):
        self.assertIn('from twelve, P M to one oh five, P M',spoken_text('12:00 PM - 1:05 PM Lunch'))
    def test_invalid_date_and_plain_numbers_preserved(self):
        self.assertIn('2026-02-30',spoken_text('2026-02-30'))
        self.assertEqual(spoken_text('ENGR 101 costs $25.'),'ENGR 101 costs $25.')
    def test_each_event_has_sentence_pause(self):
        self.assertEqual(spoken_text('9:30 AM Lecture\n2:00 PM Lab'),'nine thirty, A M Lecture.\ntwo, P M Lab.')
