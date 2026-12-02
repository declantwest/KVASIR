"""Independent command-center route and control parity; no live services."""
import queue,re
import tkinter as tk
import unittest
from unittest.mock import Mock,patch
from kvasir_desktop import App

class Backend:
    def __init__(self):
        self.events=queue.Queue();self.number=0
        self.speak=Mock(side_effect=self.next);self.stop=Mock();self.close=Mock()
        self.start=Mock(side_effect=self.next);self.finish=Mock();self.cancel=Mock()
    def next(self,*args):self.number+=1;return self.number
    def available(self):return True

class CommandCenterParity(unittest.TestCase):
    def setUp(self):
        self.root=tk.Tk();self.root.withdraw();self.voice=Backend();self.mic=Backend()
        self.patches=[patch.object(App,'refresh'),patch('ai_data_memory.voice_service.VoiceService',return_value=self.voice),patch('ai_data_memory.voice_input.VoiceInput',return_value=self.mic)]
        for p in self.patches:p.start()
        self.app=App(self.root);self.center=self.app.command_center;self.panel=self.app.ask_panel
        self.center.chat();self.app.tab_changed();self.root.update_idletasks()
    def tearDown(self):
        self.app.close()
        for p in reversed(self.patches):p.stop()
    def test_reuses_existing_panel_and_reaches_original_tools(self):
        c=self.center;p=self.panel
        self.assertIs(c.panel,p);self.assertEqual(p.composer.winfo_manager(),'place');self.assertEqual(p.transcript_card.winfo_manager(),'place')
        self.assertEqual(set(c.nav),{'Chat','Memory','Projects','Calendar','Connections'})
        menu=c.settings_menu
        labels=[menu.entrycget(i,'label') for i in range(menu.index('end')+1) if menu.type(i)!='separator']
        for label in ('New conversation','Resume last saved conversation','Save answer as note','Project work tools','Replay last reply','Unload local model','Speak replies','Look online when local information is incomplete','Voice and microphone status','Larger text','Smaller text','Refresh local memory'):
            self.assertIn(label,labels)
    def test_memory_and_chat_navigation_preserve_draft(self):
        self.panel.prompt.set('Preserved draft');self.center.memory();self.app.tab_changed();self.root.update_idletasks()
        self.assertEqual(self.app.filter_controls.winfo_manager(),'pack')
        self.assertEqual(self.app.search_tabs.select(),str(self.app.search_tab))
        self.center.chat();self.app.tab_changed();self.root.update_idletasks();self.assertEqual(self.app.search_tabs.select(),str(self.panel))
        self.assertEqual(self.panel.prompt.get(),'Preserved draft')
    def test_mic_keeps_review_before_send(self):
        self.panel.prompt.set('Draft:');self.center.mic_button.invoke();self.mic.start.assert_called_once()
        token=self.panel.microphone_controls._token
        self.panel.microphone_controls._handle_event(dict(type='transcript',token=token,text='check tomorrow'))
        self.assertEqual(self.panel.prompt.get(),'Draft: check tomorrow');self.assertEqual(self.panel.history,[]);self.assertFalse(self.panel.busy)
        self.panel.microphone_controls._handle_event(dict(type='input_status',token=token,state='ready'))
        self.assertFalse(self.panel.microphone_controls.active)
    def test_mute_stop_and_late_speech(self):
        s=self.panel.speech_controls;s.answer_ready('Test reply');request=s._request_id
        self.assertFalse(s.speaking);s._handle_event(dict(type='speaking',request_id=request));self.assertTrue(s.speaking)
        self.center.toggle_mute();self.assertFalse(s.enabled.get());self.assertFalse(s.speaking)
        s._handle_event(dict(type='speaking',request_id=request));self.assertFalse(s.speaking)
        self.center.toggle_mute();self.assertTrue(s.enabled.get())
        self.center.stop_button.configure(state='normal');self.center.stop_button.invoke();self.voice.stop.assert_called()
    def test_project_and_source_panels_use_actual_records(self):
        nodes=[dict(id='project:p',type='project',project='p',title='Fixture project'),dict(id='chat:c',type='chat',project='p',title='Fixture chat')]
        self.center._update_projects(nodes);text=self.center.projects_text.get('1.0','end')
        self.assertIn('Fixture project',text);self.assertIn('1 memory records',text);self.assertNotIn('78%',text)
        source=dict(citation_id='S1',passage_id='fixture',source_version_id='revision',title='Fixture original',text='Exact fixture source',project_name='Fixture')
        self.panel.sources=[source];self.center._update_sources()
        self.assertIn('Fixture original',self.center.source_text.get('1.0','end'))
        with patch.object(self.panel,'open_source') as opened:
            script=self.center.source_text.tag_bind('source_0','<Button-1>',None);self.assertTrue(script)
            callback=re.search(r'\[([^\s]+)',script).group(1)
            self.root.tk.call(callback,*(['0']*len(self.root._subst_format)))
            opened.assert_called_once_with(source)
        self.panel.open_source(source);self.assertIn('Exact fixture source',self.app.info.get('1.0','end'));self.assertTrue(self.app.sources_expanded)
    def test_connector_menu_routes_retain_original_dialogs(self):
        with patch.object(self.center,'popup') as popup,patch('desktop_browser.open_browser') as browser,patch('desktop_google.open_google') as google:
            self.center.connections_menu();menu=popup.call_args.args[0]
            menu.invoke(1);browser.assert_called_once_with(self.panel)
            menu.invoke(2);google.assert_called_once_with(self.panel)
            menu.invoke(0);self.assertEqual(self.app.search_tabs.select(),str(self.app.graph_tab))
            self.center.calendar_menu();menu=popup.call_args.args[0];menu.invoke(0)
            self.assertEqual(self.panel.prompt.get(),'What is on my calendar today?');self.assertFalse(self.panel.busy)

    def test_core_state_tracks_playback_and_terminal_events(self):
        c=self.center.core;p=self.panel;s=p.speech_controls;m=p.microphone_controls
        with patch.object(c,'winfo_ismapped',return_value=True):
            c.tick();self.assertEqual(c.state,'READY')
            s.answer_ready('A fixture reply.');request=s._request_id;c.tick();self.assertEqual(c.state,'PREPARING VOICE')
            s._handle_event(dict(type='speaking',request_id=request));c.tick();self.assertEqual(c.state,'SPEAKING')
            s._handle_event(dict(type='done',request_id=request+1));c.tick();self.assertEqual(c.state,'SPEAKING')
            s._handle_event(dict(type='done',request_id=request));c.tick();self.assertEqual(c.state,'READY')
            for terminal in ('stopped','error'):
                s.answer_ready('Another reply.');request=s._request_id
                s._handle_event(dict(type='speaking',request_id=request));c.tick();self.assertEqual(c.state,'SPEAKING')
                s._handle_event(dict(type=terminal,request_id=request));c.tick();self.assertEqual(c.state,'READY')
            p.busy=True;c.tick();self.assertEqual(c.state,'THINKING');p.busy=False
            m._active=True;m._state='listening';c.tick();self.assertEqual(c.state,'LISTENING')
            m._state='transcribing';c.tick();self.assertEqual(c.state,'TRANSCRIBING');m._active=False
if __name__=='__main__':unittest.main()
