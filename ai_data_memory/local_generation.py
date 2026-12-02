"""Owned local llama.cpp serving. Call stream on a worker thread, never Tk."""
import atexit,hashlib,http.client,json,os,secrets,socket,subprocess,threading,time
from pathlib import Path
from .models import ROOT,confined_path
class GenerationUnavailable(RuntimeError):pass
class GenerationCancelled(GenerationUnavailable):pass
class GenerationPolicyBlocked(GenerationUnavailable):pass

POLICY_BLOCK_MESSAGE = ('Windows application-control policy blocked the bundled local model runtime. '
    'KVASIR has stopped retrying it. Memory search and connected clients remain available. '
    'A policy-compatible runtime is required to restore local answers.')

def _runtime_identity(info):
    payload=json.dumps({'server':info.get('server'),'sha256':info.get('sha256')},sort_keys=True)
    return hashlib.sha256(payload.encode()).hexdigest()

def _spawn_without_loader_dialog(*args,**kwargs):
    # Application-scoped error handling only: Windows still refuses blocked code.
    if os.name!='nt':return subprocess.Popen(*args,**kwargs)
    import ctypes
    from ctypes import wintypes
    kernel=ctypes.WinDLL('kernel32',use_last_error=True)
    kernel.GetThreadErrorMode.restype=wintypes.DWORD
    kernel.SetThreadErrorMode.argtypes=[wintypes.DWORD,ctypes.POINTER(wintypes.DWORD)]
    kernel.SetThreadErrorMode.restype=wintypes.BOOL
    previous=wintypes.DWORD()
    changed=kernel.SetThreadErrorMode(kernel.GetThreadErrorMode()|0x0001|0x0002,ctypes.byref(previous))
    try:return subprocess.Popen(*args,**kwargs)
    finally:
        if changed:kernel.SetThreadErrorMode(previous.value,None)

def _sha(path):
    with path.open('rb') as f:return hashlib.file_digest(f,'sha256').hexdigest()
class GenerationManager:
    def __init__(self,*,root=ROOT,startup_timeout=180,request_timeout=180):
        self.root=Path(root).resolve();self.startup_timeout=startup_timeout;self.request_timeout=request_timeout
        self._lock=threading.RLock();self._stream_lock=threading.Lock();self._closed=threading.Event();self._unload=threading.Event()
        self._startup_lock = threading.Lock()
        self._process=None;self._connection=None;self._port=None;self._key=None;self._model={};self._backend=None;self._state='stopped';self._error=None;self._verified=set();self.last_usage={}
        atexit.register(self.close)
    def status(self):
        with self._lock:
            running=self._process is not None and self._process.poll() is None
            state=self._state if running or self._state!='ready' else 'stopped'
            return {'status':'closed' if self._closed.is_set() else state,'running':running,'model':self._model.get('model_id'),'backend':self._backend,'error':self._error,'local_only':True,'installed':all((self.root/'models'/n).is_file() for n in ('generation-runtime.json','generation-model.json'))}
    def _cancel(self,event):
        if self._closed.is_set() or self._unload.is_set() or (event is not None and event.is_set()):raise GenerationCancelled('Generation stopped.')
    def _json(self,name):
        try:
            v=json.loads((self.root/'models'/name).read_text(encoding='utf-8-sig'))
            if not isinstance(v,dict):raise ValueError('Manifest must be an object')
            return v
        except (OSError,ValueError) as e:raise GenerationUnavailable('Local generation manifest is missing or invalid: '+name) from e
    def _path(self,value,base=None):
        if not isinstance(value,str) or not value:raise GenerationUnavailable('Local file path missing.')
        try:p=confined_path((base or self.root)/value,root=self.root)
        except ValueError as e:raise GenerationUnavailable('Generation files must remain inside KVASIR.') from e
        if not p.is_file():raise GenerationUnavailable('Local generation file missing: '+p.name)
        return p
    def _verify(self,path,expected,event):
        if not isinstance(expected,str) or len(expected)!=64 or any(c not in '0123456789abcdef' for c in expected.lower()):raise GenerationUnavailable('Invalid local file checksum.')
        st=path.stat();sig=(str(path),st.st_size,st.st_mtime_ns,expected.lower())
        digest=hashlib.sha256()
        with path.open('rb') as stream:
            for block in iter(lambda:stream.read(4194304),b''):
                self._cancel(event);digest.update(block)
        if digest.hexdigest()!=expected.lower():raise GenerationUnavailable('Checksum failed: '+path.name)
        self._cancel(event)
    def _config(self,event):
        runtime=self._json('generation-runtime.json');model=self._json('generation-model.json');path=self._path(model.get('relative_path'))
        if model.get('size_bytes') is not None and path.stat().st_size!=model['size_bytes']:raise GenerationUnavailable('Model size mismatch.')
        self._verify(path,model.get('sha256'),event);context=model.get('context_size',8192)
        if type(context) is not int or not 2048<=context<=32768:raise GenerationUnavailable('Invalid context size.')
        if not isinstance(runtime.get('backends'),dict):raise GenerationUnavailable('Runtime backends missing.')
        return runtime,{**model,'_path':path}
    def _block_path(self):return self.root/'cache'/'generation'/'runtime-policy-blocks.json'
    def _policy_blocks(self):
        try:
            value=json.loads(self._block_path().read_text(encoding='utf-8'))
            return value if isinstance(value,dict) else {}
        except (OSError,ValueError):return {}
    def _record_policy_block(self,info):
        from .models import utc_now
        records=self._policy_blocks();records[_runtime_identity(info)]={'observed_at':utc_now(),'reason':'Windows code-integrity refusal','server':info.get('server')}
        path=self._block_path();path.parent.mkdir(parents=True,exist_ok=True)
        temporary=path.with_name(path.name+'.'+secrets.token_hex(6)+'.tmp')
        try:
            temporary.write_text(json.dumps(records,indent=2),encoding='utf-8');os.replace(temporary,path)
        finally:
            if temporary.exists():temporary.unlink()
    def _runtime(self,info,event):
        if not isinstance(info,dict):raise GenerationUnavailable('Invalid backend.')
        if _runtime_identity(info) in self._policy_blocks():raise GenerationPolicyBlocked(POLICY_BLOCK_MESSAGE)
        server=self._path(info.get('server'));checks=info.get('sha256')
        if not isinstance(checks,dict) or not checks:raise GenerationUnavailable('Runtime checksums missing.')
        covered=False
        for name,expected in checks.items():
            p=self._path(name,server.parent);self._verify(p,expected,event);covered|=p==server
        if not covered:raise GenerationUnavailable('Server checksum missing.')
        return server
    def _health(self):
        c=http.client.HTTPConnection('127.0.0.1',self._port,timeout=1)
        try:
            c.request('GET','/health',headers={'Authorization':'Bearer '+self._key});r=c.getresponse();b=r.read(65537)
            return r.status==200 and len(b)<=65536 and json.loads(b).get('status')=='ok'
        finally:c.close()
    def ensure_ready(self,cancel_event=None):
        # The preload worker and answer worker share one model startup.
        while not self._startup_lock.acquire(timeout=.1):
            self._cancel(cancel_event)
        try:
            return self._ensure_ready(cancel_event)
        finally:
            self._startup_lock.release()

    def _ensure_ready(self,cancel_event):
        self._cancel(cancel_event)
        if self._process is not None and self._process.poll() is None and self._state=='ready':return self.status()
        self._state='loading';self._error=None
        try:
            runtime,model=self._config(cancel_event);preferred=model.get('backend',runtime.get('default_backend','cpu'));names=[preferred]+(['cpu'] if preferred!='cpu' else []);errors=[]
            for name in names:
                self._cancel(cancel_event)
                if name not in runtime['backends']:continue
                try:
                    server=self._runtime(runtime['backends'][name],cancel_event);self._start(server,name,model,cancel_event);return self.status()
                except GenerationCancelled:raise
                except GenerationPolicyBlocked:
                    self._record_policy_block(runtime['backends'][name]);raise
                except (OSError,ValueError,GenerationUnavailable) as e:errors.append(name+': '+str(e));self._stop()
            raise GenerationUnavailable('Local model could not start. '+'; '.join(errors))
        except GenerationCancelled:self._stop();self._state='stopped';raise
        except Exception as e:
            self._stop();self._state='unavailable';self._error=str(e)
            if isinstance(e,GenerationUnavailable):raise
            raise GenerationUnavailable(str(e)) from e
    def _start(self,server,backend,model,event):
        with socket.socket() as s:s.bind(('127.0.0.1',0));port=s.getsockname()[1]
        key=secrets.token_urlsafe(32);cache=self.root/'cache'/'generation';tmp=self.root/'cache'/'tmp';logs=self.root/'logs'
        for p in (cache,tmp,logs):p.mkdir(parents=True,exist_ok=True)
        env={k:v for k,v in os.environ.items() if not k.upper().startswith(('LLAMA_','GGML_')) and k.lower() not in ('http_proxy','https_proxy','all_proxy')}
        env.update(TEMP=str(tmp),TMP=str(tmp),HF_HOME=str(cache/'huggingface'),XDG_CACHE_HOME=str(cache),LLAMA_CACHE=str(cache),HF_HUB_OFFLINE='1',TRANSFORMERS_OFFLINE='1',PYTHONDONTWRITEBYTECODE='1')
        args=[str(server),'-m',str(model['_path']),'--host','127.0.0.1','--port',str(port),'--api-key',key,'--ctx-size',str(model.get('context_size',8192)),'--parallel','1','--threads',str(max(1,min(6,(os.cpu_count() or 2)-2))),'--offline','--no-webui','--cache-ram','0','--jinja','--chat-template-kwargs','{"enable_thinking":false}','--gpu-layers','99' if backend=='vulkan' else '0']
        with self._lock:
            self._cancel(event)
            with (logs/'local-generation.log').open('ab') as f:process=_spawn_without_loader_dialog(args,cwd=str(server.parent),env=env,stdin=subprocess.DEVNULL,stdout=f,stderr=f,creationflags=getattr(subprocess,'CREATE_NO_WINDOW',0),close_fds=True)
            self._process=process;self._port=port;self._key=key;self._backend=backend;self._model=model
        deadline=time.monotonic()+self.startup_timeout
        while time.monotonic()<deadline:
            self._cancel(event)
            code=process.poll()
            if code is not None:
                if code & 0xffffffff in (0xc0e90002,0xc0000428):raise GenerationPolicyBlocked(POLICY_BLOCK_MESSAGE)
                raise GenerationUnavailable('Server exited while loading (code '+hex(code & 0xffffffff)+'); see local-generation.log.')
            try:
                if self._health():
                    with self._lock:
                        self._cancel(event)
                        self._state = 'ready'
                    return
            except (OSError,ValueError,http.client.HTTPException):pass
            time.sleep(.1)
        raise GenerationUnavailable('Model loading timed out.')
    @staticmethod
    def _messages(messages):
        if not isinstance(messages,(tuple,list)) or not 1<=len(messages)<=40:raise ValueError('Provide 1 to 40 messages.')
        result=[]
        for m in messages:
            if not isinstance(m,dict) or m.get('role') not in ('system','user','assistant') or not isinstance(m.get('content'),str):raise ValueError('Invalid message role/content.')
            result.append({'role':m['role'],'content':m['content']})
        if sum(len(m['content']) for m in result)>40000:raise ValueError('Local prompt budget exceeded.')
        return result
    def stream(self,messages,cancel_event=None,max_tokens=512):
        import queue
        messages=self._messages(messages)
        if type(max_tokens) is not int or not 1<=max_tokens<=2048:raise ValueError('Invalid output limit.')
        if not self._stream_lock.acquire(blocking=False):raise GenerationUnavailable('Another local answer is running.')
        done=threading.Event();events=queue.Queue(maxsize=64);c=None;wire=[None];receiver=None;completed=False;request_started=False
        def emit(kind,value):
            while not done.is_set():
                try:events.put((kind,value),timeout=.05);return
                except queue.Full:pass
        try:
            self._cancel(cancel_event);self.ensure_ready(cancel_event)
            request_started=True
            c=http.client.HTTPConnection('127.0.0.1',self._port,timeout=self.request_timeout)
            key=self._key
            with self._lock:self._connection=c
            body=json.dumps({'model':'local','messages':messages,'stream':True,'max_tokens':max_tokens,'temperature':.2,'top_p':.9,'chat_template_kwargs':{'enable_thinking':False},'stream_options':{'include_usage':True}}).encode()
            def receive():
                response=None
                try:
                    c.request('POST','/v1/chat/completions',body,{'Content-Type':'application/json','Authorization':'Bearer '+key});wire[0]=c.sock;response=c.getresponse()
                    if response.status!=200:raise GenerationUnavailable('Local request failed (HTTP '+str(response.status)+').')
                    while not done.is_set():
                        line=response.readline(1048576)
                        if not line:raise GenerationUnavailable('Local stream ended before completion.')
                        if len(line)>=1048576:raise GenerationUnavailable('Oversized local stream event.')
                        if not line.startswith(b'data:'):continue
                        raw=line[5:].strip()
                        if raw==b'[DONE]':emit('done',None);return
                        try:packet=json.loads(raw)
                        except ValueError as exc:raise GenerationUnavailable('Malformed local stream event.') from exc
                        if not isinstance(packet,dict) or packet.get('error'):raise GenerationUnavailable('Local model reported a generation error.')
                        emit('packet',packet)
                except Exception as exc:emit('error',exc)
                finally:
                    if response is not None:response.close()
                    c.close()
            receiver=threading.Thread(target=receive,daemon=True,name='KVASIR local stream reader');receiver.start();deadline=time.monotonic()+self.request_timeout;self.last_usage={}
            while True:
                self._cancel(cancel_event)
                if time.monotonic()>=deadline:raise GenerationUnavailable('Local answer timed out.')
                try:kind,value=events.get(timeout=.05)
                except queue.Empty:continue
                if kind=='done':completed=True;break
                if kind=='error':
                    if isinstance(value,GenerationUnavailable):raise value
                    raise GenerationUnavailable('Local connection failed or timed out.') from value
                if isinstance(value.get('usage'),dict):self.last_usage=value['usage']
                for choice in value.get('choices',[]):
                    content=(choice.get('delta') or {}).get('content')
                    if isinstance(content,str) and content:yield content
        except GenerationCancelled:
            done.set();self._interrupt(c,wire[0])
            if request_started:self._stop();self._state='stopped'
            raise
        except GenerationUnavailable:
            done.set();self._interrupt(c,wire[0])
            if receiver is not None and receiver.is_alive():self._stop();self._state='stopped'
            raise
        finally:
            done.set();self._interrupt(c,wire[0])
            if request_started and not completed:
                self._stop();self._state='stopped'
            if receiver is not None:receiver.join(timeout=.1)
            with self._lock:self._connection=None
            self._stream_lock.release();self._unload.clear()
    @staticmethod
    def _interrupt(c,wire=None):
        sock=wire or getattr(c,'sock',None)
        if sock is not None:
            try:sock.shutdown(socket.SHUT_RDWR)
            except OSError:pass
    def _stop(self):
        with self._lock:p,self._process=self._process,None;self._interrupt(self._connection);self._port=None;self._key=None
        if p is not None and p.poll() is None:
            try:p.terminate();p.wait(timeout=3)
            except subprocess.TimeoutExpired:p.kill();p.wait(timeout=3)
            except OSError:pass
    def unload(self):
        self._unload.set();self._stop();self._state='stopped'
        if not self._stream_lock.locked():self._unload.clear()
    def close(self):self._closed.set();self.unload()
