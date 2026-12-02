"""Local selected-voice playback with a cancellable, persistent inference worker."""
from __future__ import annotations
import html,json,os
from pathlib import Path
import queue,re,subprocess,threading,time,uuid,wave
from array import array
from math import sqrt
from .models import ROOT

def spoken_text(text: str) -> str:
    """Keep readable prose; source IDs, markup and executable code stay on screen."""
    text=html.unescape(str(text or ''))
    # Model-written reference appendices belong to the visual sources drawer.
    text=re.split(r'(?im)^\s*(?:#{1,6}\s*)?(?:\*\*)?(?:sources(?: behind (?:this|your|the) answer)?|references|source / original record)(?:\*\*)?\s*:?\s*$',text,maxsplit=1)[0]
    text=re.sub(re.escape(chr(96)*3)+r'[^\n]*\n?[\s\S]*?'+re.escape(chr(96)*3),' ',text)
    text=re.sub(r'~~~[^\n]*\n?[\s\S]*?~~~',' ',text)
    text=re.sub(r'!\[([^\]]*)\]\([^)]*\)',r'\1',text)
    text=re.sub(r'\[([^\]]+)\]\([^)]*\)',r'\1',text)
    text=re.sub(r'\[\s*S\d+(?:\s*[,;]\s*S?\d+)*\s*\]','',text,flags=re.I)
    text=re.sub(r'https?://\S+','',text)
    from .calendar_speech import calendar_speech
    text=calendar_speech(text)
    from .math_speech import math_speech
    text=math_speech(text)
    text=re.sub(r'(?m)^\s*(?:#{1,6}\s+|>\s*|[-*+]\s+)','',text)
    text=text.replace('**','').replace('__','').replace(chr(96),'')
    text=re.sub(r'[ \t]+',' ',text)
    text=re.sub(r'\n{3,}','\n\n',text).strip()
    if len(text)>12000:text=text[:12000].rsplit(' ',1)[0]+'. The remaining text is on screen.'
    return text

def _read_playback_shape(path):
    """Sample the rendered PCM at 50 Hz for the visualizer."""
    with wave.open(str(path), 'rb') as audio:
        rate = audio.getframerate()
        duration = audio.getnframes() / rate
        if audio.getsampwidth() != 2:
            return duration, (), 0.0
        channels = audio.getnchannels()
        block_frames = max(1, round(rate / 50))
        samples = array('h', audio.readframes(audio.getnframes()))
    # WAV samples are little-endian and this service plays audio on Windows.
    block_samples = block_frames * channels
    levels = []
    for offset in range(0, len(samples), block_samples):
        block = samples[offset:offset + block_samples:4]
        if not block:
            break
        rms = sqrt(sum(sample * sample for sample in block) / len(block))
        levels.append(min(1.0, max(0.0, (rms - 140) / 3800)))
    return duration, tuple(levels), block_frames / rate


class VoiceService:
    """Nonblocking API; every event carries its request_id; init loads no model."""
    def __init__(self,root=ROOT):
        self.root=Path(root).resolve();self.events=queue.Queue();self.request_id=0
        self._lock=threading.RLock();self._io_lock=threading.Lock();self._process=None
        self._rendering=False;self._closed=False;self._cancel=threading.Event()
        self._session=uuid.uuid4().hex;self._cache=self.root/'cache'/'voice'/self._session;self._log=None
    def available(self):
        return all(p.is_file() for p in (self.root/'runtime/voice-preview/Scripts/python.exe',self.root/'runtime/voice-preview/voice_worker.py',self.root/'models/voice-preview/kokoro/kokoro-v1.0.onnx',self.root/'models/voice-preview/kokoro/voices-v1.0.bin'))
    @property
    def worker_pid(self):
        with self._lock:return self._process.pid if self._process and self._process.poll() is None else None
    def _event(self,kind,request_id,text,**extra):self.events.put(dict(type=kind,request_id=request_id,text=text,**extra))
    @staticmethod
    def _silence():
        try:
            import winsound
            winsound.PlaySound(None,0)
        except (ImportError,RuntimeError):pass
    @staticmethod
    def _reap(process):
        try:process.wait(timeout=2)
        except subprocess.TimeoutExpired:
            try:process.kill();process.wait(timeout=2)
            except (OSError,subprocess.TimeoutExpired):pass
        for pipe in (process.stdin,process.stdout):
            try:
                if pipe:pipe.close()
            except (OSError,ValueError):pass
    def stop(self):
        with self._lock:
            previous=self.request_id;self.request_id+=1;self._cancel.set()
            process=self._process if self._rendering else None
            if process is not None:
                self._process=None;self._rendering=False
                try:process.terminate()
                except OSError:pass
                threading.Thread(target=self._reap,args=(process,),daemon=True).start()
            self._silence()
        self._event('stopped',previous,'Speech stopped');return self.request_id
    def speak(self,text):
        text=spoken_text(text)
        with self._lock:
            if self._closed:raise RuntimeError('Speech service is closed')
            self.stop();request_id=self.request_id;cancel=self._cancel=threading.Event()
        if not text:self._event('done',request_id,'No readable text to speak');return request_id
        self._event('status',request_id,'Preparing speech…')
        threading.Thread(target=self._run,args=(request_id,text,cancel),daemon=True).start();return request_id
    def _current(self,request_id,cancel):return not self._closed and not cancel.is_set() and request_id==self.request_id
    def _get_process(self,request_id,cancel):
        with self._lock:
            if not self._current(request_id,cancel):return None
            if self._process is not None and self._process.poll() is None:return self._process
            if self._process is not None:
                self._reap(self._process);self._process=None
            if not self.available():raise RuntimeError('Selected local voice files are missing. Typed chat remains available.')
            self._cache.mkdir(parents=True,exist_ok=True);logs=self.root/'logs';logs.mkdir(exist_ok=True)
            if self._log is None:self._log=(logs/'local-voice.log').open('a',encoding='utf-8')
            env=dict(os.environ,PYTHONDONTWRITEBYTECODE='1',PYTHONUTF8='1',HF_HUB_OFFLINE='1',TRANSFORMERS_OFFLINE='1',ONNX_PROVIDER='CPUExecutionProvider')
            self._process=subprocess.Popen([str(self.root/'runtime/voice-preview/Scripts/python.exe'),'-B',str(self.root/'runtime/voice-preview/voice_worker.py')],cwd=str(self.root),env=env,stdin=subprocess.PIPE,stdout=subprocess.PIPE,stderr=self._log,text=True,encoding='utf-8',bufsize=1,creationflags=getattr(subprocess,'CREATE_NO_WINDOW',0))
            return self._process
    def _expire(self,process,request_id,cancel):
        with self._lock:
            if self._current(request_id,cancel) and self._rendering and self._process is process:
                try:process.terminate()
                except OSError:pass
    def _run(self,request_id,text,cancel):
        path=self._cache/(str(request_id)+'.wav');timer=None;process=None
        try:
            with self._io_lock:
                process=self._get_process(request_id,cancel)
                if process is None:return
                with self._lock:
                    if not self._current(request_id,cancel):return
                    self._rendering=True
                    process.stdin.write(json.dumps(dict(id=request_id,text=text,output=str(path)))+'\n');process.stdin.flush()
                timer=threading.Timer(180,self._expire,args=(process,request_id,cancel));timer.daemon=True;timer.start();response=None
                for line in process.stdout:
                    if not self._current(request_id,cancel):return
                    try:packet=json.loads(line)
                    except ValueError:continue
                    if packet.get('id')!=request_id:continue
                    if packet.get('type')=='status':self._event('status',request_id,str(packet.get('text','Preparing speech…')))
                    else:response=packet;break
                with self._lock:
                    if self._process is process:self._rendering=False
                timer.cancel()
                if not self._current(request_id,cancel):return
                if not response:raise RuntimeError('Local speech worker stopped or timed out.')
                if response.get('type')!='rendered':raise RuntimeError(str(response.get('text','Could not render speech')))
                if Path(response.get('output','')).resolve()!=path.resolve():raise RuntimeError('Local speech worker returned an unexpected audio path')
                duration, levels, level_interval = _read_playback_shape(path)
                with self._lock:
                    if not self._current(request_id,cancel):return
                    import winsound
                    winsound.PlaySound(str(path),winsound.SND_FILENAME|winsound.SND_ASYNC|winsound.SND_NODEFAULT)
                    self._event('speaking', request_id, 'Speaking', duration_seconds=duration,
                                worker_pid=process.pid, levels=levels,
                                level_interval=level_interval, playback_started=time.perf_counter())
                if not cancel.wait(duration):
                    with self._lock:
                        if self._current(request_id,cancel):self._silence();self._event('done',request_id,'Ready')
        except Exception as exc:
            if self._current(request_id,cancel):self._event('error',request_id,'Speech unavailable: '+str(exc))
        finally:
            if timer is not None:timer.cancel()
            with self._lock:
                if self._process is process:self._rendering=False
            try:path.unlink(missing_ok=True)
            except OSError:pass
    def close(self):
        with self._lock:
            if self._closed:return
            self.stop();self._closed=True;process,self._process=self._process,None
            if process is not None:
                try:process.terminate()
                except OSError:pass
        if process is not None:self._reap(process)
        with self._lock:
            if self._log is not None:self._log.close();self._log=None
        if self._cache.parent==self.root/'cache'/'voice':
            for path in self._cache.glob('*.wav'):
                try:path.unlink()
                except OSError:pass
            try:self._cache.rmdir()
            except OSError:pass
