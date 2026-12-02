"""Tk-owned local spoken-reply controls; no heavy model imports."""
import queue
import tkinter as tk
from desktop_widgets import BG, TEXT, MUTED, PillButton

class SpeechControls(tk.Frame):
    def __init__(self,parent,backend=None,*,backend_factory=None):
        super().__init__(parent,bg=BG)
        self._closed=False; self._busy=False; self._suspended=False
        self._answer=''; self._request_id=None; self._active=False; self.speaking=False; self._error_latched=False
        self._backend=backend; self._poll_id=None
        self._levels = ()
        self._level_interval = 0.0
        self._playback_started = 0.0
        self.enabled=tk.BooleanVar(master=self,value=True)
        self.status=tk.StringVar(master=self,value='British voice ready')
        self.microphone_parent=tk.Frame(self,bg=BG); self.microphone_parent.pack(fill='x')
        row=tk.Frame(self,bg=BG); row.pack(fill='x')
        self.speak_replies=tk.Checkbutton(row,text='Speak replies',variable=self.enabled,command=self._toggle_enabled,bg=BG,fg=TEXT,activebackground=BG,activeforeground=TEXT,selectcolor='#263941',highlightthickness=0,font=('Trebuchet MS',10),anchor='w')
        self.speak_replies.pack(side='left',padx=(0,10))
        self.replay_button=PillButton(row,text='Replay',command=self.replay,state='disabled'); self.replay_button.pack(side='left',padx=(0,8))
        self.stop_button=PillButton(row,text='Stop speaking',command=self.stop,state='disabled'); self.stop_button.pack(side='left')
        self.status_label=tk.Label(self,textvariable=self.status,bg=BG,fg=MUTED,anchor='w',justify='left',wraplength=440,font=('Trebuchet MS',9)); self.status_label.pack(fill='x',pady=(4,0))
        self.status_label.bind('<Configure>',self._wrap_status)
        if self._backend is None:
            try:
                if backend_factory is None:
                    from ai_data_memory.voice_service import VoiceService
                    backend_factory=VoiceService
                self._backend=backend_factory()
            except Exception as exc: self._set_error('Speech unavailable: '+str(exc))
        if self._backend is not None:
            try:
                if hasattr(self._backend,'available') and not self._backend.available(): self._set_error('Speech unavailable: local voice files are missing')
            except Exception as exc: self._set_error('Speech unavailable: '+str(exc))
        self._refresh_buttons(); self._poll_id=self.after(50,self._poll)
        self.bind('<Destroy>',self._on_destroy,add='+')
    @property
    def backend(self): return self._backend
    @property
    def answer(self): return self._answer
    def visual_level(self, now):
        if not self.speaking:
            return 0.0
        if not self._levels or not self._level_interval:
            return 0.55
        position = max(0.0, now - self._playback_started) / self._level_interval
        index = int(position)
        if index >= len(self._levels):
            return 0.0
        current = self._levels[index]
        following = self._levels[index + 1] if index + 1 < len(self._levels) else 0.0
        return current + (following - current) * (position - index)

    def _wrap_status(self,event):
        if not self._closed: self.status_label.configure(wraplength=max(80,event.width-4))
    def _refresh_buttons(self):
        if self._closed: return
        replayable=self._backend is not None and bool(self._answer.strip()) and not self._busy and not self._suspended
        self.replay_button.configure(state='normal' if replayable else 'disabled')
        self.stop_button.configure(state='normal' if self._active else 'disabled')
    def _set_error(self,text):
        self._error_latched=True; self._active=False; self.speaking=False; self.status.set(text); self._refresh_buttons()
    def _toggle_enabled(self):
        if not self.enabled.get():
            self.stop()
            if not self._error_latched: self.status.set('Spoken replies off · Replay is still available')
        elif not self._error_latched: self.status.set('British voice ready')
    def set_busy(self,busy):
        if self._closed: return
        self._busy=bool(busy); self._refresh_buttons()
    def suspend(self,suspended=True):
        if self._closed: return
        self._suspended=bool(suspended)
        if self._suspended: self.stop()
        self._refresh_buttons()
    def before_recording(self): self.suspend(True)
    def answer_ready(self,text,success=True):
        if self._closed: return
        self._busy=False
        if not success:
            self._refresh_buttons(); return
        self._answer=text if isinstance(text,str) else ''
        self._refresh_buttons()
        if self._answer.strip() and self.enabled.get() and not self._suspended: self._speak()
    def replay(self):
        if self._closed or self._busy or self._suspended or not self._answer.strip(): return
        self._speak()
    def speak_progress(self, text):
        if self._busy and self.enabled.get() and not self._active:
            self._speak(text)

    def _speak(self, text=None):
        if self._closed or self._suspended: return
        if self._backend is None:
            self._set_error('Speech unavailable · typed chat remains available'); return
        self._error_latched=False; self._request_id=None; self._active=True; self.speaking=False
        self.status.set('Preparing speech…'); self._refresh_buttons()
        try: self._request_id=self._backend.speak(self._answer if text is None else text)
        except Exception as exc: self._set_error('Speech unavailable: '+str(exc))
    def stop(self):
        if self._closed: return
        self._request_id=None; self._active=False; self.speaking=False
        try:
            if self._backend is not None: self._backend.stop()
        except Exception as exc:
            self._set_error('Could not stop speech: '+str(exc)); return
        if not self._error_latched: self.status.set('Speech stopped')
        self._refresh_buttons()
    def reset(self):
        if self._closed: return
        self.stop(); self._answer=''; self._refresh_buttons()
        if not self._error_latched: self.status.set('British voice ready')
    def _handle_event(self,event):
        if not isinstance(event,dict): return
        if self._request_id is None or event.get('request_id')!=self._request_id: return
        kind=event.get('type')
        if kind=='error':
            self._set_error(str(event.get('text') or 'Speech unavailable')); return
        if self._error_latched: return
        if kind in ('status','speaking'):
            self.speaking=kind=='speaking'
            if self.speaking:
                self._levels = event.get('levels') or ()
                self._level_interval = event.get('level_interval') or 0.0
                self._playback_started = event.get('playback_started') or 0.0
            self._active=True; self.status.set(str(event.get('text') or ('Speaking' if kind=='speaking' else 'Preparing speech…')))
        elif kind in ('done','stopped'):
            self.speaking=False
            self._active=False; self.status.set(str(event.get('text') or ('Speech stopped' if kind=='stopped' else 'British voice ready')))
        self._refresh_buttons()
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
        self._closed=True; self._request_id=None; self.speaking=False
        if self._poll_id is not None:
            try: self.after_cancel(self._poll_id)
            except tk.TclError: pass
            self._poll_id=None
        try:
            if self._backend is not None: self._backend.close()
        except Exception: pass
