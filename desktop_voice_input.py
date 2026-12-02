"""Tk microphone controls; recognized words are reviewed before sending."""
import queue
import tkinter as tk
from desktop_widgets import BG, MUTED, PillButton
class MicrophoneControls(tk.Frame):
    def __init__(self,parent,on_transcript,*,before_recording=None,on_active=None,backend=None,backend_factory=None):
        super().__init__(parent,bg=BG)
        self._closed=False; self._busy=False; self._active=False; self._state='ready'
        self._token=None; self._error_latched=False; self._transcript_received=False
        self._on_transcript=on_transcript; self._before_recording=before_recording; self._on_active=on_active
        self._backend=backend; self._poll_id=None
        self.status=tk.StringVar(master=self,value='Ready · click Talk, then review your words before sending')
        row=tk.Frame(self,bg=BG); row.pack(fill='x')
        self.talk_button=PillButton(row,text='Talk to KVASIR',command=self.toggle,primary=True)
        self.talk_button.pack(side='left',padx=(0,8))
        self.cancel_button=PillButton(row,text='Cancel recording',command=self.cancel,state='disabled')
        self.cancel_button.pack(side='left')
        self.status_label=tk.Label(self,textvariable=self.status,bg=BG,fg=MUTED,anchor='w',justify='left',wraplength=440,font=('Trebuchet MS',9))
        self.status_label.pack(fill='x',pady=(4,6)); self.status_label.bind('<Configure>',self._wrap_status)
        if self._backend is None:
            try:
                if backend_factory is None:
                    from ai_data_memory.voice_input import VoiceInput
                    backend_factory=VoiceInput
                self._backend=backend_factory()
            except Exception as exc: self._error('Microphone unavailable: '+str(exc))
        self._refresh(); self._poll_id=self.after(50,self._poll)
        self.bind('<Destroy>',self._on_destroy,add='+')
    @property
    def backend(self): return self._backend
    @property
    def active(self): return self._active
    def _wrap_status(self,event):
        if not self._closed: self.status_label.configure(wraplength=max(80,event.width-4))
    def _notify_active(self,active):
        changed=self._active!=bool(active); self._active=bool(active)
        if changed and self._on_active is not None:
            try: self._on_active(self._active)
            except Exception: pass
    def _refresh(self):
        if self._closed: return
        text='Finish recording' if self._state=='listening' else ('Cancel recording' if self._active else 'Talk to KVASIR')
        enabled=self._backend is not None and not self._busy and self._state!='transcribing'
        self.talk_button.configure(text=text,state='normal' if enabled else 'disabled')
        self.cancel_button.configure(state='normal' if self._active else 'disabled')
    def _error(self,text):
        self._error_latched=True; self._token=None
        try:
            if self._backend is not None: self._backend.cancel()
        except Exception: pass
        self.status.set(text); self._state='ready'; self._notify_active(False); self._refresh()
    def set_busy(self,busy):
        if self._closed: return
        self._busy=bool(busy)
        if self._busy and self._active: self.cancel()
        self._refresh()
    def toggle(self):
        if self._closed or self._busy or self._backend is None: return
        if self._active:
            if self._state=='listening':
                self._state='transcribing'; self.status.set('Transcribing locally…'); self._refresh()
                try: self._backend.finish()
                except Exception as exc: self._error('Could not finish recording: '+str(exc))
            elif self._state=='loading': self.cancel()
            return
        self._error_latched=False; self._transcript_received=False; self._token=None; self._state='loading'
        self.status.set('Preparing local microphone…')
        try:
            if self._before_recording is not None: self._before_recording()
            self._notify_active(True); self._refresh(); self._token=self._backend.start()
        except Exception as exc: self._error('Microphone unavailable: '+str(exc))
    def cancel(self):
        if self._closed: return
        self._token=None; self._state='ready'
        try:
            if self._backend is not None: self._backend.cancel()
        except Exception as exc:
            self._error('Could not cancel recording: '+str(exc)); return
        self._notify_active(False)
        if not self._error_latched: self.status.set('Recording cancelled · ready')
        self._refresh()
    def _handle_event(self,event):
        if not isinstance(event,dict) or self._token is None or event.get('token')!=self._token: return
        kind=event.get('type')
        if kind=='input_error':
            self._error(str(event.get('text') or 'Microphone unavailable')); return
        if self._error_latched: return
        if kind=='input_status':
            self._state=str(event.get('state') or 'ready')
            if self._state=='ready':
                self._notify_active(False)
                self.status.set('Ready · review the words in the question box, then press Ask' if self._transcript_received else str(event.get('text') or 'Ready'))
            else: self.status.set(str(event.get('text') or self._state.capitalize()))
        elif kind=='transcript':
            text=str(event.get('text') or '').strip()
            if text:
                try: self._on_transcript(text)
                except Exception as exc:
                    self._error('Could not place transcript: '+str(exc)); return
                self._transcript_received=True
                self.status.set('Ready · review the words in the question box, then press Ask')
            else: self.status.set('No speech recognized · please try again')
            self._state='ready'; self._notify_active(False)
        self._refresh()
    def _poll(self):
        if self._closed: return
        events=getattr(self._backend,'events',None)
        if events is not None:
            for _ in range(100):
                try: event=events.get_nowait()
                except queue.Empty: break
                self._handle_event(event)
        if not self._closed: self._poll_id=self.after(50,self._poll)
    def _on_destroy(self,event):
        if event.widget is self: self.close()
    def close(self):
        if self._closed: return
        self._closed=True; self._token=None
        if self._poll_id is not None:
            try: self.after_cancel(self._poll_id)
            except tk.TclError: pass
            self._poll_id=None
        try:
            if self._backend is not None: self._backend.close()
        except Exception: pass
        self._notify_active(False)
