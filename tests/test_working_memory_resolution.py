import copy
import unittest
from ai_data_memory.working_memory_resolution import resolve_working_memory


def record(identity, value='copper', day='2026-01-01', **extra):
    base = dict(id=identity, project_id='p', kind='decision', text='Use '+value+' as Aurora marker', quote='Use '+value+' as Aurora marker', passage_id='passage-'+identity, source_version_id='v', source_created_at=day+'T12:00:00Z', speaker='user', authority='user_statement', verification='unverified', subject='Aurora marker', predicate='use', value=value)
    base.update(extra)
    return base


def correction(identity='b', value='teal', previous='copper', day='2026-02-01', **extra):
    base=record(identity, value, day, quote='Actually change Aurora marker from '+previous+' to '+value)
    base.update(extra)
    return base


class WorkingMemoryResolutionTests(unittest.TestCase):
    def test_explicit_change_preserves_history(self):
        result=resolve_working_memory([correction(),record('a')])
        self.assertEqual([r['id'] for r in result['current']],['b'])
        self.assertEqual(result['history'][0]['value'],'copper')
        self.assertEqual(result['links'][0]['passage_id'],'passage-b')

    def test_chain_order_independent(self):
        result=resolve_working_memory([correction('c','violet','teal','2026-03-01'),record('a'),correction()])
        self.assertEqual([r['value'] for r in result['current']],['violet'])
        self.assertEqual(len(result['links']),2)

    def test_conflicting_declarations_not_newest_wins(self):
        result=resolve_working_memory([record('a'),record('b','teal','2026-02-01')])
        self.assertFalse(result['current'])
        self.assertEqual(len(result['unresolved']),2)
        self.assertEqual(len(result['conflicts']),1)

    def test_assistant_cannot_override(self):
        result=resolve_working_memory([record('a'),correction(speaker='assistant',authority='assistant_suggestion',supersedes_id='a')])
        self.assertEqual([r['id'] for r in result['current']],['a'])
        self.assertEqual(len(result['proposals']),1)
        self.assertFalse(result['links'])

    def test_cross_project(self):
        result=resolve_working_memory([record('a'),correction(project_id='other')])
        self.assertFalse(result['links'])
        self.assertEqual(len(result['unresolved_corrections']),1)
        self.assertEqual(len(resolve_working_memory(result['records'],project_id='p')['records']),1)

    def test_hypothetical_negated_quoted_question(self):
        for quote in ('If we change Aurora marker from copper to teal','Do not change Aurora marker from copper to teal','> Change Aurora marker from copper to teal','Should we change Aurora marker from copper to teal?'):
            self.assertFalse(resolve_working_memory([record('a'),correction(quote=quote)])['links'],quote)

    def test_requested_link_requires_previous_value(self):
        result=resolve_working_memory([record('a'),correction(previous='gold',supersedes_id='a')])
        self.assertFalse(result['links'])
        self.assertEqual(len(result['unresolved']),1)

    def test_model_link_not_authority(self):
        result=resolve_working_memory([record('a'),record('b','teal','2026-02-01',supersedes_id='a')])
        self.assertFalse(result['links'])
        self.assertEqual(len(result['conflicts']),1)

    def test_unknown_or_reversed_chronology(self):
        for date in ('2025-01-01T12:00:00Z',None,'unknown','2026-02-01'):
            self.assertFalse(resolve_working_memory([record('a'),correction(source_created_at=date,source_version_id='other')])['links'],date)

    def test_equal_timestamp_ordinal(self):
        self.assertEqual(len(resolve_working_memory([record('a',ordinal=1),correction(day='2026-01-01',ordinal=2)])['links']),1)

    def test_unrelated_subject_predicate_kind(self):
        for overrides in ({'subject':'Birch marker'},{'predicate':'contains'},{'kind':'constraint'}):
            self.assertFalse(resolve_working_memory([record('a'),correction(**overrides)])['links'])

    def test_expired_historical_external(self):
        result=resolve_working_memory([record('a',valid_until='2026-01-01T00:00:00Z'),record('b',current=False),record('c',speaker='unknown',authority='external_claim')],now='2026-05-01T00:00:00Z')
        self.assertFalse(result['current'])
        self.assertEqual(len(result['history']),2)
        self.assertEqual(len(result['reports']),1)

    def test_duplicate_same_value_not_conflict(self):
        self.assertFalse(resolve_working_memory([record('a'),record('b')])['conflicts'])

    def test_immutable_no_promotion(self):
        items=[record('a'),correction()];before=copy.deepcopy(items)
        result=resolve_working_memory(items)
        self.assertEqual(items,before)
        self.assertEqual(result['current'][0]['verification'],'unverified')
        self.assertEqual(result['current'][0]['authority'],'user_statement')

    def test_invalid_ids_and_naive_now(self):
        with self.assertRaises(ValueError):resolve_working_memory([record('a'),record('a')])
        with self.assertRaises(ValueError):resolve_working_memory([record('a')],now='2026-01-01')

    def test_missing_subject_and_value_are_not_literal_none_conflicts(self):
        rows=[record('a'),record('b','teal','2026-02-01')]
        for row in rows:row['subject']=None
        result=resolve_working_memory(rows)
        self.assertFalse(result['conflicts'])
        self.assertEqual(len(result['current']),2)

if __name__=='__main__':unittest.main()
