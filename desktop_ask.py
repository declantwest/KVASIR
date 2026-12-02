"""Responsive local conversation panel; original evidence stays in the reader."""
import queue,threading,tkinter as tk
from tkinter import ttk
from desktop_widgets import RoundedFrame,PillButton,SURFACE
from desktop_math import TranscriptMath
BG='#111b20';FG='#f0e9dc';MUTED='#a2b3b6'
def browser_turn_metadata(value,scope):
    from uuid import UUID
    result={}
    state=value.get('browser_context') if isinstance(value,dict) else None
    if isinstance(state,dict) and type(state.get('version')) is int and state['version']==1 and state.get('project_id')==scope.get('project_id'):
        ids=state.get('capture_ids')
        if isinstance(ids,list) and len(ids)<=20:
            try:
                normalized=[str(UUID(item)) for item in ids if isinstance(item,str)]
                if len(normalized)==len(ids) and normalized==ids:result['browser_context']=dict(version=1,capture_ids=list(ids),project_id=scope.get('project_id'))
            except (ValueError,TypeError,AttributeError):pass
    warnings=value.get('warnings') if isinstance(value,dict) else None
    if isinstance(warnings,list):result['warnings']=[str(item)[:2000] for item in warnings[:50]]
    return result

def scope_snapshot(host):
    return dict(project_id=host.selected_project_id(),category=host.mode.get(),date_from=host.date_from.get().strip(),date_to=host.date_to.get().strip())
class AskPanel(tk.Frame):
    def __init__(self,parent,host,engine_factory=None,*,speech_backend=None,input_backend=None):
        super().__init__(parent,bg=BG);self.host=host;self.engine_factory=engine_factory;self._engine=None;self._engine_lock=threading.Lock();self.events=queue.Queue();self.history=[];self.token=0;self.cancel_event=threading.Event();self._closed=False;self.busy=False;self.sources=[];self.answer='';self.question='';self._scope=scope_snapshot(host);self._traces=[];self._welcome=True;self._voice_input_active=False
        header=tk.Frame(self,bg=BG);header.pack(fill='x',padx=16,pady=(18,10))
        tk.Label(header,text='Conversation',bg=BG,fg='#eda967',font=('Bahnschrift',18),anchor='w').pack(side='left')
        self.model_status=tk.StringVar(value='Ready')
        self.composer=RoundedFrame(self,fill='#263941',padding=12,radius=6)
        self.composer.pack(fill='x',padx=12,pady=(0,8))
        self.prompt=tk.StringVar()
        self.entry=tk.Text(self.composer.body,wrap='word',height=1,width=1,pady=5,undo=True,bg='#263941',fg=FG,insertbackground='#eda967',relief='flat',bd=0,highlightthickness=0,font=('Trebuchet MS',12))
        self.entry.pack(side='left',fill='x',expand=True,ipady=7,padx=(4,12));self.entry.bind('<Return>',self.submit)
        self.entry.bind('<Shift-Return>',self._draft_newline)
        self.entry.bind('<<Modified>>',self._draft_changed)
        self.entry.bind('<Configure>',lambda e:self._schedule_draft_resize())
        self._resize_pending=None
        self.on_composer_lines=None
        self.placeholder=tk.Label(self.composer.body,text='Ask the archive…',bg='#263941',fg='#a2b3b6',font=('Trebuchet MS',12),cursor='xterm')
        self.placeholder.bind('<Button-1>',lambda e:self.entry.focus_set())
        def update_placeholder(*_):
            if self.prompt.get() or str(self.tk.call('focus'))==str(self.entry):self.placeholder.place_forget()
            else:self.placeholder.place(in_=self.entry,x=1,rely=.5,anchor='w')
        self.entry.bind('<FocusIn>',update_placeholder);self.entry.bind('<FocusOut>',lambda e:self.after_idle(update_placeholder))
        self._traces.append((self.prompt,self.prompt.trace_add('write',update_placeholder)))
        self._traces.append((self.prompt,self.prompt.trace_add('write',self._draft_from_var)))
        self.after_idle(update_placeholder)
        self.ask_button=PillButton(self.composer.body,text='Ask',command=self.submit,primary=True,background='#263941');self.ask_button.pack(side='right')
        tools=tk.Frame(self,bg=BG);tools.pack(fill='x',padx=14,pady=(0,10))
        self.stop_button=PillButton(tools,text='Stop',command=self.stop,state='disabled');self.stop_button.pack(side='left',padx=(0,8))
        PillButton(tools,text='New chat',command=self.new_conversation).pack(side='left')
        PillButton(tools,text='Resume last',command=self.resume_saved).pack(side='left',padx=6)
        PillButton(tools,text='Save note',command=self.save_answer_note).pack(side='left',padx=6)
        PillButton(tools,text='Project tools',command=self.open_project_tools).pack(side='left',padx=6)
        connections=tk.Frame(self,bg=BG);connections.pack(fill='x',padx=14,pady=(0,6))
        PillButton(connections,text='Browser',command=self._open_browser_connection).pack(side='left')
        from desktop_google import open_google
        PillButton(connections,text='Google',command=lambda:open_google(self)).pack(side='left',padx=6)
        self.unload_button=PillButton(tools,text='Unload model',command=self.unload);self.unload_button.pack(side='right')
        from ai_data_memory.web_lookup import enabled_by_default
        self.web_enabled=tk.BooleanVar(master=self,value=enabled_by_default())
        tk.Checkbutton(self,text='Look online when local information is incomplete',variable=self.web_enabled,bg=BG,fg=MUTED,selectcolor='#263941',activebackground=BG,activeforeground=FG,anchor='w').pack(fill='x',padx=16,pady=(0,6))
        from desktop_voice import SpeechControls
        from desktop_voice_input import MicrophoneControls
        self.speech_controls=SpeechControls(self,backend=speech_backend)
        self.speech_controls.pack(fill='x',padx=16,pady=(0,8))
        self.microphone_controls=MicrophoneControls(self.speech_controls.microphone_parent,self._voice_transcript,before_recording=self.speech_controls.before_recording,on_active=self._voice_active_changed,backend=input_backend)
        self.microphone_controls.pack(fill='x')
        status=tk.Label(self,textvariable=self.model_status,bg=BG,fg='#a2b3b6',anchor='w',justify='left',wraplength=420,font=('Trebuchet MS',10));status.pack(fill='x',padx=18,pady=(0,10));status.bind('<Configure>',lambda e:status.configure(wraplength=max(100,e.width-8)))
        self.transcript_card=RoundedFrame(self,fill=SURFACE,padding=10,radius=6,stretch=True)
        self.transcript_card.pack(fill='both',expand=True,padx=12,pady=(0,8));scroll=ttk.Scrollbar(self.transcript_card.body);scroll.pack(side='right',fill='y')
        self.transcript=tk.Text(self.transcript_card.body,bg=SURFACE,fg=FG,insertbackground=FG,wrap='word',relief='flat',bd=0,highlightthickness=0,state='disabled',font=('Trebuchet MS',12),padx=12,pady=10,spacing1=3,spacing3=9,yscrollcommand=scroll.set,height=6)
        self.transcript.pack(fill='both',expand=True);scroll.configure(command=self.transcript.yview)
        self.math_renderer=TranscriptMath(self.transcript)
        self.transcript.tag_configure('user',foreground='#73c8bc',font=('Trebuchet MS',10,'bold'),spacing1=18,spacing3=4)
        self.transcript.tag_configure('assistant',foreground='#eda967',font=('Trebuchet MS',11,'bold'),spacing1=16,spacing3=6)
        self.transcript.tag_configure('meta',foreground='#a2b3b6',font=('Trebuchet MS',10),spacing3=8)
        self.transcript.tag_configure('strong',font=('Trebuchet MS',12,'bold'));self.transcript.tag_configure('syntax',elide=True)
        self.transcript.tag_configure('source_meta',foreground='#a2b3b6',font=('Trebuchet MS',9),lmargin1=10,lmargin2=10,spacing3=3)
        self.transcript.tag_configure('source_preview',foreground='#d3dfdf',font=('Trebuchet MS',10),lmargin1=10,lmargin2=10,spacing3=12)
        self._append('What would you like to work on?\n','meta')
        for var in (host.project,host.mode,host.date_from,host.date_to):self._traces.append((var,var.trace_add('write',self.scope_changed)))
        self._conversation_id=None;self._saved_turns=[]
        self._poll_id=self.after(40,self._poll)
        self._preload_cancel = threading.Event()
        if self.engine_factory is None:
            self.bind('<Map>', self._preload_on_open, add='+')

    def _browser_database_path(self):
        from ai_data_memory.models import ROOT
        engine=self.__dict__.get('_engine')
        return getattr(engine,'database_path',None) or ROOT/'data/memory.sqlite'

    def _open_browser_connection(self):
        from desktop_browser import open_browser
        return open_browser(self,database_path=self._browser_database_path(),on_capture=self._use_browser_capture)

    def _use_browser_capture(self,record):
        if self._closed or self.busy:
            self.model_status.set('Finish or stop the current reply before opening a saved page.');return
        from ai_data_memory.browser_capture import get_capture
        identity=record.get('capture_id') if isinstance(record,dict) else None
        saved=get_capture(identity,self._browser_database_path())
        project_id=self._scope.get('project_id')
        if project_id is not None and saved.get('project_id')!=project_id:
            self.model_status.set('Select this saved page’s project or All projects before opening it.');return
        self.prompt.set('/browser details '+saved['capture_id']);self.submit()

    def _draft_newline(self,event):
        self.entry.insert('insert','\n')
        return 'break'

    def _draft_from_var(self,*_):
        value=self.prompt.get()
        if value!=self.entry.get('1.0','end-1c'):
            self.entry.delete('1.0','end')
            self.entry.insert('1.0',value)
            self.entry.edit_reset()
            self.entry.edit_modified(False)
        self._schedule_draft_resize()

    def _draft_changed(self,event):
        if not self.entry.edit_modified():return
        self.entry.edit_modified(False)
        self.prompt.set(self.entry.get('1.0','end-1c'))

    def _schedule_draft_resize(self):
        if self._resize_pending is None:
            self._resize_pending=self.after_idle(self._resize_draft)

    def _resize_draft(self):
        self._resize_pending=None
        if self._closed or self.entry.winfo_width()<2:return
        count=self.entry.count('1.0','end-1c','displaylines')
        lines=min(5,1+(count[0] if count else 0))
        if int(self.entry.cget('height'))!=lines:
            self.entry.configure(height=lines)
            if self.on_composer_lines:self.on_composer_lines(lines)
        self.entry.see('insert')

    def _preload_on_open(self, event):
        if event.widget is not self or self._closed or self._engine is not None:
            return
        from ai_data_memory.answering import AnswerEngine
        from ai_data_memory.local_generation import GenerationManager, GenerationUnavailable

        # Create the shared manager before starting workers. File verification
        # and process startup run off the Tk thread.
        manager = GenerationManager()
        if not manager.status()['installed']:
            manager.close()
            return
        self._engine = AnswerEngine(manager=manager)

        def preload():
            try:
                manager.ensure_ready(self._preload_cancel)
            except GenerationUnavailable as exc:
                self.events.put((self.token,{'type':'model_unavailable','text':str(exc)}))
                return

        threading.Thread(target=preload, name='KVASIR model preload', daemon=True).start()

    def _transcript_changed(self, **options):
        refresh = getattr(self, 'transcript_view', None)
        if refresh is not None:
            refresh.refresh(**options)

    def _append(self,text,tag=None):
        self.transcript.configure(state='normal')
        if tag:self.transcript.insert('end',text,tag)
        else:self.transcript.insert('end',text)
        self.transcript.configure(state='disabled');self.transcript.see('end')
        self._transcript_changed(follow=True)
    def _refresh_actions(self):
        active=self.__dict__.get('_voice_input_active',False)
        self.ask_button.configure(state='disabled' if self.busy or active else 'normal')
        self.stop_button.configure(state='normal' if self.busy or active else 'disabled')
        self.unload_button.configure(state='disabled' if self.busy or active else 'normal')
    def _busy(self,value):
        self.busy=bool(value)
        speech=self.__dict__.get('speech_controls');microphone=self.__dict__.get('microphone_controls')
        if not self.busy:
            for timer in self.__dict__.pop('_request_timers', ()):
                self.after_cancel(timer)
        if speech is not None:speech.set_busy(self.busy)
        if microphone is not None:microphone.set_busy(self.busy)
        self._refresh_actions()
    def _voice_active_changed(self,active):
        if self._closed:return
        self._voice_input_active=bool(active)
        speech=self.__dict__.get('speech_controls')
        if not active and speech is not None:speech.suspend(False)
        self._refresh_actions()
    def _voice_transcript(self,text):
        if self._closed or self.busy:return
        text=str(text or '').strip()
        if not text:return
        draft=self.entry.get('1.0','end-1c').rstrip()
        self.prompt.set((draft+' ' if draft else '')+text)
        self.entry.focus_set();self.entry.mark_set('insert','end-1c');self.entry.see('insert')
        self.model_status.set('Transcript added; shorten to 1,000 characters before sending' if len(self.prompt.get())>1000 else 'Transcript added; review your words, then press Ask')
    def _stop_audio(self,clear_answer=False):
        microphone=self.__dict__.get('microphone_controls');speech=self.__dict__.get('speech_controls')
        if microphone is not None and microphone.active:microphone.cancel()
        if speech is not None:
            if clear_answer:speech.reset()
            else:speech.stop()
    def _invalidate(self):self.cancel_event.set();self.token+=1;self._busy(False)
    def scope_changed(self,*_):
        current=scope_snapshot(self.host)
        if current==self._scope:return
        self._scope=current;self.new_conversation();self.model_status.set('Filters changed · started a new conversation')
    def submit(self,event=None):
        if self._closed or self.busy or self.__dict__.get('_voice_input_active',False):return 'break'
        question=self.entry.get('1.0','end-1c').strip()
        if not question:return 'break'
        if len(question)>1000:self.model_status.set('Please keep your question to 1,000 characters.');return 'break'
        scope=scope_snapshot(self.host)
        if scope!=self._scope:self._scope=scope;self.new_conversation()
        if self.__dict__.get('_welcome',False):
            self.transcript.configure(state='normal');self.transcript.delete('1.0','end');self.transcript.configure(state='disabled');self._welcome=False
        self._stop_audio(clear_answer=True)
        self.question=question;self.prompt.set('');self.answer='';self.sources=[];self.token+=1;token=self.token;self.cancel_event=cancel=threading.Event();history=[dict(item) for item in self.history[-6:]]
        self.activation_trace=[]
        self.activity_events=[];self._record_activity('request','Request received · '+question[:150])
        self._append('\nYou\n','user');self._append(question+'\n');self._append('KVASIR\n','assistant');self.answer_start=self.transcript.index('end-1c');self._busy(True);self.model_status.set('Checking your request…')
        self._request_timers = (
            self.after(5000, lambda: self._announce_progress(token)),
            self.after(480000, lambda: self._request_timed_out(token)),
        )
        from ai_data_memory.conversation_context import validated_context_state
        known=[str(t.get('question','')) for t in self.__dict__.get('_saved_turns',[]) if isinstance(t,dict)]
        known.extend(i.get('content','') for i in self.history if isinstance(i,dict) and i.get('role')=='user')
        latest=next((i for i in reversed(self.history) if isinstance(i,dict) and i.get('role')=='assistant'),None)
        working_state=validated_context_state(latest.get('context_state') if latest else None,scope,user_requests=known)
        threading.Thread(target=self._work,args=(token,question,history,scope,cancel,self.web_enabled.get() if 'web_enabled' in self.__dict__ else False,working_state),daemon=True).start();return 'break'
    def _announce_progress(self, token):
        speech = self.__dict__.get('speech_controls')
        if token == self.token and self.busy and not self.answer and speech is not None:
            speech.speak_progress(self.model_status.get())

    def _request_timed_out(self, token):
        if self._closed or token != self.token or not self.busy:
            return
        self.cancel_event.set()
        self.token += 1
        self._handle({'type': 'error', 'text': 'The request timed out.'})

    def _work(self,token,question,history,scope,cancel,allow_web=False,working_state=None):
        try:
            while not self._engine_lock.acquire(timeout=.1):
                if cancel.is_set() or self._closed:return
            try:
                if cancel.is_set() or self._closed:return
                if self._engine is None:
                    if self.engine_factory is None:
                        from ai_data_memory.answering import AnswerEngine
                        self._engine=AnswerEngine()
                    else:self._engine=self.engine_factory()
                if hasattr(self._engine,'web_enabled'):self._engine.web_enabled=allow_web
                context_options={'working_state':working_state} if working_state is not None else {}
                for item in self._engine.stream(question,history=history,cancel_event=cancel,**scope,**context_options):
                    if cancel.is_set() or self._closed:break
                    self.events.put((token,item))
            finally:self._engine_lock.release()
        except Exception as exc:self.events.put((token,{'type':'error','text':str(exc)}))
        finally:self.events.put((token,{'type':'worker_finished'}))
    def _poll(self):
        if self._closed:return
        for _ in range(100):
            try:token,event=self.events.get_nowait()
            except queue.Empty:break
            if token!=self.token:continue
            self._handle(event)
        self._poll_id=self.after(40,self._poll)
    def _record_activity(self,stage,text,source_ids=()):
        from datetime import datetime, timezone
        rows=self.__dict__.setdefault('activity_events',[])
        item=dict(stage=stage,text=str(text)[:400],source_ids=list(source_ids)[:30],
                  observed_at=datetime.now(timezone.utc).isoformat())
        if rows and rows[-1]['stage']==stage and rows[-1]['text']==item['text']:return
        rows.append(item)
        self.activity_events=rows[-30:]

    def _handle(self,event):
        kind=event.get('type')
        if kind=='activity':
            if 'activation_trace' in event:self.activation_trace=list(event.get('activation_trace') or [])[:6]
            self._record_activity(event.get('stage','memory'),event.get('text',''),event.get('source_ids',()))
            return
        if kind=='status':self._record_activity('progress',event.get('text','Working locally…'))
        elif kind=='sources' and event.get('sources'):
            self._record_activity('recalled',str(len(event['sources']))+' supporting sources recalled',
                                  [x.get('passage_id') for x in event['sources'] if x.get('passage_id')])
        elif kind=='done':
            self._record_activity('stopped' if event.get('cancelled') else 'error' if event.get('error') else 'ready',
                                  'Stopped' if event.get('cancelled') else 'Reply interrupted' if event.get('error') else 'Reply ready · source links available')
        if kind=='model_unavailable':
            self.model_status.set(event.get('text','Local model unavailable; memory search remains available.'))
            self._record_activity('unavailable',event.get('text','Local model unavailable.'))
        elif kind=='status':self.model_status.set(event.get('text','Working locally…'))
        elif kind=='sources':self.sources=list(event.get('sources') or [])
        elif kind=='delta':
            text=event.get('text','');self.answer+=text;self._append(text)
        elif kind=='done':
            final=event.get('answer',self.answer) or self.answer
            if not event.get('cancelled') and not final.strip():
                final = 'I couldn’t finish that reply. Try Ask again.'
                event = dict(event, error=event.get('error') or 'Empty response')
            if final!=self.answer:
                self.transcript.configure(state='normal');self.transcript.delete(self.answer_start,'end-1c');self.transcript.insert('end',final);self.transcript.configure(state='disabled')
            self.answer=final;self.sources=list(event.get('sources',self.sources) or []);answer_end=self.transcript.index('end-1c');self._append('\n')
            self._format_answer(self.answer_start,answer_end)
            for source in self.sources:self._add_source(source);self._link_inline(source,self.answer_start,answer_end)
            self._publish_sources(self.sources)
            if isinstance(self.transcript,tk.Text):self.math_renderer.render(self.answer_start,answer_end)
            from ai_data_memory.citations import citation_warnings
            notices=[str(w) for w in event.get('warnings',[]) if not str(w).startswith('Generated answer; citations locate') and 'no source citations' not in str(w) and 'unrecognized citations' not in str(w)]
            if self.sources:notices.extend(citation_warnings(final,self.sources))
            if notices:self._append('\n'+'\n'.join(notices)+'\n','meta')
            cancelled=event.get('cancelled',False);error=event.get('error')
            if cancelled:self._append('Stopped.\n','meta')
            elif error and event.get('route') == 'timetree_report':
                self.history.append({'role': 'user', 'content': self.question})
                self.history = self.history[-6:]
            elif not error:
                from ai_data_memory.conversation_context import validated_context_state
                known=[str(t.get('question','')) for t in self.__dict__.get('_saved_turns',[])]+[self.question]
                state=validated_context_state(event.get('context_state'),self._scope,user_requests=known)
                assistant_entry={'role':'assistant','content':final}
                metadata=browser_turn_metadata(event,self._scope);assistant_entry.update(metadata)
                if state is not None:assistant_entry['context_state']=state
                self.history.extend([{'role':'user','content':self.question},assistant_entry]);self.history=self.history[-6:]
                if hasattr(self,'_saved_turns'):
                    turn=dict(question=self.question,answer=final,sources=self.sources)
                    turn.update(metadata)
                    if state is not None:turn['context_state']=state
                    self._saved_turns.append(turn)
                    try:
                        from ai_data_memory.conversations import save
                        self._conversation_id=save(self._scope,self._saved_turns,self._conversation_id)
                    except Exception as exc:self._append('Conversation could not be saved: '+str(exc)+'\n','meta')
            self.model_status.set('Local answer unavailable · search remains available' if error else ('Stopped' if cancelled else ('Answered with internet sources' if any(s.get('source_kind')=='web' for s in self.sources) else ('Answered locally' if self.sources or event.get('route')=='general' and not event.get('clarification') else 'No supporting sources'))));self._busy(False)
            if not error and not cancelled and any('no source citations' in w or 'unrecognized citations' in w for w in notices):self.model_status.set('Check sources · this answer has missing or invalid citations')
            if error and not cancelled:
                self.model_status.set('TimeTree report unavailable' if event.get('route') == 'timetree_report' else 'Reply interrupted · ready to retry')
            if event.get('status_text') and not error and not cancelled:self.model_status.set(str(event['status_text']))
            speech=self.__dict__.get('speech_controls')
            if speech is not None:
                speech.answer_ready(final, success=not cancelled and not error)
            if not error and not cancelled and not self.sources and event.get('route') in ('general','hybrid'):
                self.model_status.set('General reply' if event['route']=='general' else 'General explanation · requested local context unavailable')
            self.transcript.see(self.answer_start)
            self._transcript_changed(answer_start=self.answer_start)
        elif kind == 'error' or (kind == 'worker_finished' and self.busy):
            detail = event.get('text', '')
            reason = 'The request timed out.' if 'timed out' in detail.lower() else 'I couldn’t finish that reply.'
            recovery = reason + ' Try Ask again. If it keeps happening, reopen KVASIR.'
            partial = self.answer.rstrip()
            final = partial + '\n\n' + recovery if partial else recovery
            self._handle({'type': 'done', 'answer': final, 'error': detail or reason})
        elif kind=='model_unloaded':self._busy(False);self.model_status.set(event.get('text','Model unloaded · loads again when needed'))
    def _citation_tag(self,source):return 'cite_'+str(self.token)+'_'+str(source.get('citation_id','source'))
    def _bind_source(self,tag,source):
        self.transcript.tag_configure(tag,foreground='#eda967',underline=False);self.transcript.tag_bind(tag,'<Button-1>',lambda e,source=source:self.open_source(source));self.transcript.tag_bind(tag,'<Enter>',lambda e:e.widget.configure(cursor='hand2'));self.transcript.tag_bind(tag,'<Leave>',lambda e:e.widget.configure(cursor='xterm'))
    def _format_answer(self,start,end):
        if not isinstance(self.transcript,tk.Text):return
        count=tk.IntVar();position=start
        while True:
            position=self.transcript.search(r'\*\*[^*\n]+\*\*',position,stopindex=end,regexp=True,count=count)
            if not position:break
            finish=position+'+'+str(count.get())+'c'
            self.transcript.tag_add('strong',position+'+2c',finish+'-2c');self.transcript.tag_add('syntax',position,position+'+2c');self.transcript.tag_add('syntax',finish+'-2c',finish);position=finish
    def _add_source(self,source):
        # Only citation bindings belong in the transcript; previews live beside it.
        self._bind_source(self._citation_tag(source),source)
    def _publish_sources(self,sources):
        publish=getattr(self.__dict__.get('host'),'set_answer_sources',None)
        if callable(publish):publish(list(sources or []),question=self.question if sources else '')
    def _link_inline(self,source,start,end):
        from ai_data_memory.citations import citation_spans
        tag=self._citation_tag(source)
        text=self.transcript.get(start,end)
        for label,begin,finish in citation_spans(text):
            if label!=source.get('citation_id'):continue
            # Text index arithmetic follows characters, including non-BMP text.
            units=len
            self.transcript.tag_add(tag,start+'+'+str(units(text[:begin]))+'c',start+'+'+str(units(text[:finish]))+'c')
    def _show_citation_warnings(self,answer,sources):
        from ai_data_memory.citations import citation_warnings,citation_spans
        warnings=citation_warnings(answer,sources)
        for warning in warnings:self._append(warning+'\n','meta')
        return warnings
    def open_source(self,source):
        if source.get('source_kind')=='browser':
            try:
                from desktop_sources import load_browser_source
                source=load_browser_source(source,self._browser_database_path())
            except Exception:source=dict(source,original_unavailable=True)
        elif source.get('passage_id') and source.get('source_kind')!='web':
            from desktop_memory_dashboard import read_original_source
            import sqlite3
            try:
                original=read_original_source(source['passage_id'])
                original['citation_id']=source.get('citation_id')
                source=original
            except (OSError,ValueError,sqlite3.Error):
                source=dict(source,original_unavailable=True)
        reveal=getattr(self.host,'reveal_sources',None)
        if callable(reveal):reveal()
        self.host.detail_token+=1;self.host.show_passage(source);self.host.status.set('Original source unavailable · reading cached excerpt' if source.get('original_unavailable') else 'Reading original source')
    def stop(self):
        self._stop_audio()
        if not self.busy:return
        self._invalidate();self._append('\nStopped. Partial text is not added to follow-up history.\n','meta');self.model_status.set('Stopped · ready for another question')
    def new_conversation(self):
        self.activity_events=[]
        self._stop_audio(clear_answer=True)
        self._conversation_id=None;self._saved_turns=[]
        self._invalidate();self.history=[];self.sources=[];self.answer='';self._publish_sources([]);self.transcript.configure(state='normal');self.transcript.delete('1.0','end')
        if isinstance(self.transcript,tk.Text):self.math_renderer.clear()
        for tag in self.transcript.tag_names():
            if str(tag).startswith('cite_'):self.transcript.tag_delete(tag)
        self.transcript.configure(state='disabled');self.model_status.set('New conversation · current filters apply')
        self._transcript_changed()
    def resume_saved(self):
        if self.busy:return
        self._stop_audio()
        from ai_data_memory.conversations import latest
        try:
            saved=latest(self._scope)
            if not saved:self.model_status.set('No saved conversation for these filters');return
            self.new_conversation();self._welcome=False;self._conversation_id=saved['id'];self._saved_turns=saved['turns'];self.history=[]
            known_user_requests=[]
            from ai_data_memory.conversation_context import validated_context_state,working_context,make_context_state
            from ai_data_memory.conversation_routes import route_question
            for turn in self._saved_turns:
                self.token+=1;self.question=turn['question'];self.answer=turn['answer'];self.sources=turn.get('sources',[])
                self._append('You\n','user');self._append(self.question+'\n');self._append('KVASIR\n','assistant');start=self.transcript.index('end-1c');self._append(self.answer+'\n');end=self.transcript.index('end-1c')
                for source in self.sources:self._add_source(source);self._link_inline(source,start,end)
                self._format_answer(start,end)
                if isinstance(self.transcript,tk.Text):self.math_renderer.render(start,end)
                self._show_citation_warnings(self.answer,self.sources)
                for warning in browser_turn_metadata(turn,self._scope).get('warnings',[]):self._append(warning+'\n','meta')
                known_user_requests.append(self.question)
                state=validated_context_state(turn.get('context_state'),self._scope,user_requests=known_user_requests)
                if state is None:
                    previous=next((i.get('context_state') for i in reversed(self.history) if isinstance(i,dict) and i.get('role')=='assistant'),None)
                    prior=validated_context_state(previous,self._scope,user_requests=known_user_requests)
                    working=working_context(self.question,self.history,self._scope,prior_state=prior)
                    routing_history=[dict(role='user',content=working['prior_user'])] if working['followup'] and working['prior_user'] else []
                    route=route_question(self.question,routing_history,project_id=self._scope.get('project_id'),prior_route=working.get('prior_route'))
                    state=make_context_state(self.question,route,self._scope,working)
                assistant_entry=dict(role='assistant',content=self.answer)
                assistant_entry.update(browser_turn_metadata(turn,self._scope))
                if state is not None:assistant_entry['context_state']=state
                self.history.extend([dict(role='user',content=self.question),assistant_entry])
            self._publish_sources(self.sources)
            self.history=self.history[-6:];self.model_status.set('Saved conversation resumed')
            speech=self.__dict__.get('speech_controls')
            if speech is not None:
                speech.suspend(True);speech.answer_ready(self.answer);speech.suspend(False)
        except Exception as exc:self.model_status.set('Could not resume: '+str(exc))
    def save_answer_note(self):
        if self.busy or not self.answer.strip():return
        try:
            from ai_data_memory.conversations import save_note
            path=save_note(self._scope,self.question,self.answer,self.sources)
            self.model_status.set('Note saved and verified: '+str(path));self._append('Saved note: '+str(path)+'\n','meta')
        except Exception as exc:self.model_status.set('Could not save note: '+str(exc))
    def open_project_tools(self):
        from desktop_project_work import ProjectTools
        return ProjectTools(self)
    def unload(self):
        if self.busy:return
        self._preload_cancel.set()
        self._stop_audio()
        self._invalidate();token=self.token;self._busy(True);self.model_status.set('Releasing local model memory…')
        def work():
            try:
                with self._engine_lock:
                    if self._engine is not None:self._engine.unload()
                message='Model unloaded · loads again when needed'
            except Exception as exc:message='Could not unload model: '+str(exc)
            self.events.put((token,{'type':'model_unloaded','text':message}))
        threading.Thread(target=work,daemon=True).start()
    def change_text(self,size):
        self.transcript.configure(font=('Trebuchet MS',size));self.entry.configure(font=('Trebuchet MS',size))
        for tag in ('user','assistant'):self.transcript.tag_configure(tag,font=('Trebuchet MS',size,'bold'))
        self.math_renderer.refresh()
        self._transcript_changed()
    def close(self):
        if self._closed:return
        self._closed=True;self.cancel_event.set();self.token+=1;self.after_cancel(self._poll_id)
        for timer in self.__dict__.pop('_request_timers', ()):
            self.after_cancel(timer)
        pending=self.__dict__.get('_resize_pending')
        if pending is not None:
            self.after_cancel(pending)
            self._resize_pending=None
        self._preload_cancel.set()
        microphone=self.__dict__.get('microphone_controls');speech=self.__dict__.get('speech_controls')
        if microphone is not None:microphone.close()
        if speech is not None:speech.close()
        for var,trace in self._traces:var.trace_remove('write',trace)
        if self._engine is not None:threading.Thread(target=self._engine.close,daemon=True).start()
