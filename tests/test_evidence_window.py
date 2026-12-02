import random,re,unittest
from ai_data_memory.evidence import _excerpt
from ai_data_memory.decision_resolution import is_referential_selection
class EvidenceWindowTests(unittest.TestCase):
 def test_sweep_matches_original_scoring(self):
  rng=random.Random(41)
  for _ in range(50):
   text=' '.join(rng.choice(['copper','teal','other','sample']) for _ in range(100));capacity=rng.randint(20,100);query='copper teal';terms=set(query.split());hits=[m for m in re.finditer(r'\w+',text) if m.group() in terms];starts={0,max(0,len(text)-capacity)};starts.update(max(0,min(len(text)-capacity,m.start()-capacity//3)) for m in hits)
   start=max(sorted(starts),key=lambda s:(len({m.group() for m in hits if s<=m.start() and m.end()<=s+capacity}),sum(s<=m.start() and m.end()<=s+capacity for m in hits),-s))
   self.assertEqual(_excerpt(text,query,capacity),(text[start:start+capacity],start))
 def test_attachment_is_not_previous_sample_acceptance(self):
  self.assertFalse(is_referential_selection(dict(role='user',text='Use this mp3 file.',source_kind='chat')))
  self.assertTrue(is_referential_selection(dict(role='user',text='Use that voice now.',source_kind='chat')))
 def test_long_repeated_evidence_is_bounded(self):
  text='copper marker '*10000
  excerpt,offset=_excerpt(text,'marker',1200);self.assertEqual(len(excerpt),1200);self.assertEqual(excerpt,text[offset:offset+1200])
