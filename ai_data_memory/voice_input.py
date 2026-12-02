"""Offline microphone transcription adapter; audio stays in the owned worker's RAM."""
from pathlib import Path
import json, os, queue, subprocess, threading
from .models import ROOT

class VoiceInput:
    def __init__(self, events=None, root=ROOT, max_seconds=60):
        self.events = events if events is not None else queue.Queue()
        self.root = Path(root).resolve()
        self.max_seconds = max(1, min(float(max_seconds), 60))
        self._lock = threading.RLock()
        self._token = 0
        self._process = None
        self._closed = False
        self._active = False
        self._state = 'ready'
        self._finish_requested = False
    @property
    def active(self):
        with self._lock: return self._active
    @property
    def state(self):
        with self._lock: return self._state
    def _emit(self, token, event):
        with self._lock:
            if self._closed or token != self._token: return
            if self._finish_requested and event.get('type')=='input_status' and event.get('state') in ('loading','listening'): return
            event = dict(event, token=token)
            if event.get('type') == 'input_status':
                self._state = event.get('state', self._state)
                if self._state == 'ready': self._active = False
            self.events.put(event)
    def start(self):
        with self._lock:
            if self._closed: raise RuntimeError('Voice input is closed')
            if self._active: return self._token
            self._token += 1
            token = self._token
            self._active = True
            self._finish_requested = False
            self._emit(token, {'type':'input_status','state':'loading','text':'Preparing local microphone…'})
            threading.Thread(target=self._run, args=(token,), daemon=True).start()
            return token
    def _send(self, process, command):
        try:
            process.stdin.write(json.dumps({'command':command})+'\n')
            process.stdin.flush()
        except (OSError, ValueError, AttributeError): pass
    def finish(self):
        with self._lock:
            if not self._active or self._closed: return
            self._finish_requested = True
            if self._process is not None: self._send(self._process, 'finish')
            self._emit(self._token, {'type':'input_status','state':'transcribing','text':'Transcribing locally…'})
    def _run(self, token):
        process = None
        try:
            python = self.root/'runtime/voice-preview/Scripts/python.exe'
            worker = self.root/'ai_data_memory/voice_input_worker.py'
            model = self.root/'models/voice-input/vosk-model-small-en-us-0.15'
            if not python.is_file(): raise RuntimeError('Local voice runtime is missing')
            if not (model/'am/final.mdl').is_file(): raise RuntimeError('Local English speech model is missing')
            env = dict(os.environ, PYTHONDONTWRITEBYTECODE='1', PYTHONUTF8='1', TEMP=str(self.root/'cache/tmp'), TMP=str(self.root/'cache/tmp'))
            process = subprocess.Popen([str(python),'-B',str(worker),'--model',str(model),'--max-seconds',str(self.max_seconds)], cwd=str(self.root), env=env, stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, text=True, encoding='utf-8', creationflags=getattr(subprocess,'CREATE_NO_WINDOW',0))
            with self._lock:
                if self._closed or token != self._token:
                    process.terminate()
                    return
                self._process = process
                if self._finish_requested: self._send(process, 'finish')
            for line in process.stdout:
                try: event = json.loads(line)
                except (ValueError, TypeError): continue
                if isinstance(event, dict): self._emit(token, event)
            process.wait(timeout=5)
            with self._lock:
                unfinished = token == self._token and self._active and not self._closed
            if unfinished: raise RuntimeError('Microphone worker stopped unexpectedly; typed chat remains available')
        except Exception as exc:
            self._emit(token, {'type':'input_error','text':'Microphone unavailable: '+str(exc)})
            self._emit(token, {'type':'input_status','state':'ready','text':'Ready · typed chat remains available'})
        finally:
            if process is not None:
                try:
                    if process.poll() is None: process.terminate()
                    process.wait(timeout=2)
                except (OSError, subprocess.TimeoutExpired):
                    try: process.kill()
                    except OSError: pass
                for pipe in (process.stdin, process.stdout):
                    try: pipe.close()
                    except (OSError, AttributeError): pass
            with self._lock:
                if self._process is process: self._process = None
    def cancel(self):
        with self._lock:
            token = self._token
            process = self._process
            self._process = None
            self._active = False
            self._state = 'ready'
            if not self._closed: self.events.put({'type':'input_status','state':'ready','text':'Recording cancelled','token':token})
            self._token += 1
            if process is not None:
                try: process.terminate()
                except OSError: pass
    def close(self):
        with self._lock:
            if self._closed: return
            self.cancel()
            self._closed = True
