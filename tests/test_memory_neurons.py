import unittest
from ai_data_memory.database import Database
from ai_data_memory.importer import import_chat
from ai_data_memory.models import ChatInput
from ai_data_memory.working_memory import extract_source
from run_explorer import graph_inputs,detail
from desktop_neurons import neuron_scene,topic_color

class MemoryNeuronTests(unittest.TestCase):
    def setUp(self):
        self.db=Database(':memory:')
        self.imported=import_chat(self.db,ChatInput('neuron-chat','Connectors',[dict(role='user',text='I prefer copper connectors.',created_at='2026-11-20T10:00:00Z')],project_id='neuron-project'))
        extract_source(self.db,self.imported['source_version_id'])
    def tearDown(self):self.db.close()
    def test_derived_neuron_opens_exact_original_evidence(self):
        payload=graph_inputs(self.db.conn)
        node=next(n for n in payload['nodes'] if n.get('derived_memory'))
        evidence=detail(self.db.conn,node['id'])['evidence'][0]
        self.assertEqual(evidence['text'],'I prefer copper connectors.')
        self.assertEqual(evidence['role'],'user')
        self.assertEqual(evidence['source_version_id'],self.imported['source_version_id'])
        self.assertTrue(evidence['current_source'])
        self.assertTrue(any(e['source']==node['id'] and e['target']=='chat:'+self.imported['chat_id'] and e['kind']=='evidence' for e in payload['edges']))
    def test_revised_source_does_not_leave_old_memory_current(self):
        old={n['id'] for n in graph_inputs(self.db.conn)['nodes'] if n.get('derived_memory')}
        import_chat(self.db,ChatInput('neuron-chat','Connectors',[dict(role='user',text='I prefer steel connectors.',created_at='2026-11-21T10:00:00Z')],project_id='neuron-project'))
        new={n['id'] for n in graph_inputs(self.db.conn)['nodes'] if n.get('derived_memory')}
        self.assertFalse(old & new)
    def test_neuron_scene_does_not_invent_records_or_edges(self):
        payload=graph_inputs(self.db.conn);scene=neuron_scene(payload['nodes'],payload['edges'],limit=4)
        self.assertTrue({n['id'] for n in scene['nodes']}<={n['id'] for n in payload['nodes']})
        self.assertLessEqual(scene['shown'],4)
        self.assertTrue(all(e in payload['edges'] for e in scene['edges']))
        self.assertEqual(topic_color('topic-a'),topic_color('topic-a'))
        self.assertNotEqual(topic_color('topic-a'),topic_color('topic-b'))
    def test_scope_and_source_highlights_are_grounded(self):
        other=import_chat(self.db,ChatInput('other','Other',[dict(role='user',text='I prefer oak furniture.')],project_id='different-project'))
        payload=graph_inputs(self.db.conn)
        scene=neuron_scene(payload['nodes'],payload['edges'],self.imported['project_id'],sources=[{'source_uri':next(n['source_uri'] for n in payload['nodes'] if n['id']=='chat:'+self.imported['chat_id'])}])
        self.assertTrue(any(n['active'] for n in scene['nodes']))
        self.assertTrue(all(n.get('project')==self.imported['project_id'] for n in scene['nodes']))
        self.assertNotIn('chat:'+other['chat_id'],{n['id'] for n in scene['nodes']})

    def test_intricate_morphology_is_repeatable_and_render_ids_are_real(self):
        from desktop_neurons import cell_morphology,render_neural_tissue
        cell=cell_morphology('stable',100,100,7,True)
        self.assertEqual(cell,cell_morphology('stable',100,100,7,True))
        self.assertGreater(len(cell['branches']),80)
        self.assertGreater(len(cell['spines']),100)
        self.assertEqual(len(cell['soma']),18)
        payload=graph_inputs(self.db.conn);scene=neuron_scene(payload['nodes'],payload['edges'])
        image,positions,radii,curves,segments=render_neural_tissue(scene,(450,355))
        self.assertEqual(image.size,(450,355))
        self.assertEqual(set(positions),{n['id'] for n in scene['nodes']})
        self.assertEqual(len(curves),len(scene['edges']))
        self.assertGreater(segments,100)
    def test_only_resolved_recorded_paths_become_activation_edges(self):
        from desktop_neurons import NeuronCanvas
        canvas=object.__new__(NeuronCanvas)
        canvas.scene={'nodes':[dict(id='a',source_uri='chat:a',type='chat'),dict(id='b',source_uri='chat:b',type='chat'),dict(id='project:p',type='project')]}
        canvas._activation_trace=[dict(seed_passage_id='pa',associated_passage_id='pb',concept_id='c'),dict(seed_passage_id='missing',associated_passage_id='pb'),dict(seed_passage_id=None,associated_passage_id='pb')]
        canvas._apply_activation_trace([dict(passage_id='pa',source_uri='chat:a'),dict(passage_id='pb',source_uri='chat:b')])
        self.assertEqual(len(canvas.scene['activation_edges']),1)
        self.assertEqual(canvas.scene['activation_edges'][0]['source'],'a')
        self.assertEqual(canvas.scene['activation_edges'][0]['target'],'b')

if __name__=='__main__':unittest.main()
