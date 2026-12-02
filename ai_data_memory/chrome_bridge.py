"""Deliberate Chrome page capture through an authenticated loopback broker."""
import json, os, re, secrets, threading, time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from .database import DEFAULT_DATABASE
from .google_connection import protect, write_json
from .models import ROOT, confined_path, utc_now
PORT=43128
HOME=ROOT/'data/chrome-bridge'
MAX_BODY=1000000
from .browser_pairing import PairingLifecycle,PairingError as BridgeError


def extension_id(value):
    if not isinstance(value,str) or not re.fullmatch(r'[a-p]{32}',value):
        raise BridgeError('Invalid Chrome extension identity.')
    return value

class Broker(PairingLifecycle):
    def __init__(self,port=PORT,persist=True,database_path=None):
        self.lock=threading.RLock(); self.capture_lock=threading.Lock()
        self.port=port; self.persist=persist
        self.database_path=confined_path(DEFAULT_DATABASE if database_path is None else database_path)
        self.server=None; self.pairing=None; self.pair_code=None; self.attempts=[]
        self.last_seen=None; self.last_seen_clock=None; self.last_success=None; self.last_error=None; self.probe=None
        self.initialize_pairing_lifecycle()
        if persist:
            path=confined_path(HOME/'pairing.dpapi')
            if path.exists():
                try:
                    self.pairing=json.loads(protect(path.read_bytes(),True))
                    if self.pairing.get('paired') is False:
                        self.pairing=None
                    else:extension_id(self.pairing['extension_id'])
                    if self.pairing is not None and (not isinstance(self.pairing['token'],str) or len(self.pairing['token'])<40): raise ValueError()
                except Exception:
                    self.pairing=None
                    self.last_error='Saved Chrome pairing could not be unlocked. Generate a new pairing code and pair the connector again; saved evidence is preserved.'
            path=confined_path(HOME/'capture-status.json')
            if path.exists():
                try: self.last_success=json.loads(path.read_text(encoding='utf-8')).get('last_successful_capture')
                except (OSError,ValueError): self.last_error='Saved capture status could not be read; original sources remain in memory.'
    def save_pairing(self):
        if not self.persist: return
        path=confined_path(HOME/'pairing.dpapi'); path.parent.mkdir(parents=True,exist_ok=True)
        stage=confined_path(HOME/('pairing-'+secrets.token_hex(8)+'.tmp'))
        try:
            with stage.open('xb') as stream:
                stream.write(protect(json.dumps(self.pairing or {'paired':False}).encode())); stream.flush(); os.fsync(stream.fileno())
            stage.replace(path)
        finally: stage.unlink(missing_ok=True)
    def authenticated(self,headers):
        with self.lock:
            if not self.pairing: return False
            identity=self.pairing['extension_id']
            return (headers.get('Origin')=='chrome-extension://'+identity and
                secrets.compare_digest(headers.get('X-KVASIR-Extension',''),identity) and
                secrets.compare_digest(headers.get('Authorization',''),'Bearer '+self.pairing['token']))
    def status(self):
        with self.lock:
            age=None if self.last_seen_clock is None else max(0,time.monotonic()-self.last_seen_clock)
            responding=bool(self.pairing and age is not None and age<=75)
            recovery=[]
            if not self.pairing: recovery.append('Load KVASIR Browser Connector, generate a code here, and pair it in the extension popup.')
            elif not responding: recovery.append('Open Chrome, enable KVASIR Browser Connector in Extensions, and open its popup. Re-pair if its pairing was removed.')
            return dict(running=self.server is not None,port=self.port,paired=bool(self.pairing),extension_responding=responding,
                extension_id=self.pairing['extension_id'] if self.pairing else None,paired_at=self.pairing['paired_at'] if self.pairing else None,
                last_browser_contact=self.last_seen,contact_age_seconds=round(age,1) if age is not None else None,
                last_successful_capture=self.last_success,last_error=self.last_error,recovery=recovery,
                test_pending=bool(self.probe and not self.probe['event'].is_set()),**self.diagnostic_fields())
    def contact(self,body=None):
        body=body or {}
        with self.lock:
            self.note_client(body)
            self.last_seen=utc_now(); self.last_seen_clock=time.monotonic()
            if self.probe and not self.probe['event'].is_set() and body.get('test_id')==self.probe['id']:
                self.probe['event'].set(); self.last_error=None
            return dict(ok=True,test_id=self.probe['id'] if self.probe and not self.probe['event'].is_set() else None)
    def test_connection(self,timeout=35):
        if not isinstance(timeout,(int,float)) or not 0<timeout<=60: raise ValueError('Connection test timeout must be between zero and 60 seconds.')
        with self.lock:
            if not self.pairing: return dict(ok=False,error='not_paired',**self.status())
            if self.probe and not self.probe['event'].is_set(): raise BridgeError('A connection test is already running.')
            probe=dict(id=secrets.token_urlsafe(24),event=threading.Event(),closed=False); self.probe=probe
        started=time.monotonic(); ok=probe['event'].wait(timeout) and not probe['closed']
        with self.lock:
            if self.probe is probe: self.probe=None
            if not ok: self.last_error='Chrome test timed out or bridge closed. Open Chrome, enable the connector, open its popup, and retry.'
            return dict(ok=ok,error=None if ok else 'timeout',response_seconds=round(time.monotonic()-started,3),**self.status())
    def projects(self):
        from .database import Database
        from .browser_tasks import projects
        return projects(self.database_path)
    def capture(self,body):
        if not self.capture_lock.acquire(blocking=False): raise BridgeError('A browser capture is being saved. Wait and retry.')
        try:
            from .browser_capture import save_capture
            result=save_capture(body,self.database_path)
            if not isinstance(result,dict): raise BridgeError('Browser capture storage returned an invalid result.')
            with self.lock:
                self.last_success=dict(captured_at=result.get('captured_at') or utc_now(),url=body.get('url'),title=body.get('title'),source_version_id=result.get('source',{}).get('source_version_id',result.get('source_version_id')))
                self.last_error=None
                if self.persist:
                    try: write_json(HOME/'capture-status.json',dict(last_successful_capture=self.last_success))
                    except OSError: self.last_error='Capture saved, but its connection status file could not be updated.'
            return result
        except Exception as exc:
            with self.lock: self.last_error=str(exc)[:400]
            raise
        finally: self.capture_lock.release()
    def start(self):
        with self.lock:
            if self.server is not None: return self
            broker=self
            class Handler(BaseHTTPRequestHandler):
                def log_message(self,*args): pass
                def allowed(self):
                    return (self.client_address[0]=='127.0.0.1' and self.headers.get('Host')=='127.0.0.1:'+str(broker.port)
                        and bool(re.fullmatch(r'chrome-extension://[a-p]{32}',self.headers.get('Origin',''))))
                def reply(self,status,value):
                    broker.record_request(self.command,self.path,self.headers,status,value.get('error_code') if isinstance(value,dict) else None)
                    raw=json.dumps(value,ensure_ascii=False).encode('utf-8'); self.send_response(status)
                    if self.allowed():
                        self.send_header('Access-Control-Allow-Origin',self.headers['Origin']); self.send_header('Vary','Origin')
                    self.send_header('Content-Type','application/json; charset=utf-8'); self.send_header('Cache-Control','no-store')
                    self.send_header('X-Content-Type-Options','nosniff'); self.send_header('Content-Length',str(len(raw))); self.end_headers(); self.wfile.write(raw)
                def do_OPTIONS(self):
                    if not self.allowed(): self.reply(403,dict(error='Unauthorized browser origin.')); return
                    self.send_response(204); self.send_header('Access-Control-Allow-Origin',self.headers['Origin']); self.send_header('Vary','Origin')
                    self.send_header('Access-Control-Allow-Methods','GET, POST, OPTIONS')
                    self.send_header('Access-Control-Allow-Headers','Content-Type, Authorization, X-KVASIR-Extension'); self.send_header('Access-Control-Max-Age','60'); self.end_headers()
                def do_GET(self):
                    if not self.allowed() or not broker.authenticated(self.headers): self.reply(403,dict(error='Status request rejected. Reload the general connector; pairing may already be saved.',error_code='origin_missing' if not self.headers.get('Origin') else 'authentication_failed')); return
                    broker.contact()
                    try:
                        if self.path=='/v1/status': self.reply(200,broker.status())
                        elif self.path=='/v1/projects': self.reply(200,dict(projects=broker.projects()))
                        else: self.reply(404,dict(error='Unknown bridge route.'))
                    except Exception: self.reply(500,dict(error='KVASIR could not read the requested local information.'))
                def do_POST(self):
                    if not self.allowed() or (self.path not in ('/v1/pair','/v1/hello') and not broker.authenticated(self.headers)):
                        self.reply(403,dict(error='Browser request rejected. Reconnect the general connector; saved credentials may already exist.',error_code='origin_missing' if not self.headers.get('Origin') else 'authentication_failed')); return
                    try:
                        if self.headers.get('Transfer-Encoding'): raise BridgeError('Chunked requests are not supported.')
                        if self.headers.get('Content-Type','').split(';')[0].strip()!='application/json': raise BridgeError('JSON content required.')
                        size=int(self.headers.get('Content-Length','0'))
                        if not 0<size<=MAX_BODY: raise BridgeError('Browser request exceeded the capture limit.')
                        self.connection.settimeout(10); raw=self.rfile.read(size)
                        if len(raw)!=size: raise BridgeError('Incomplete browser request.')
                        body=json.loads(raw)
                        if not isinstance(body,dict): raise BridgeError('A JSON object is required.')
                        if self.path=='/v1/hello':
                            broker.validate_client(body); result=broker.hello()
                        elif self.path=='/v1/pair':
                            broker.validate_client(body);result=broker.pair(body,self.headers['Origin'])
                        elif self.path=='/v1/status':
                            broker.validate_client(body);broker.contact(body);result=broker.status()
                        elif self.path=='/v1/projects':
                            broker.validate_client(body);broker.contact(body)
                            try:
                                result=dict(projects=broker.projects(),**broker.hello());broker.client_info['projects']='loaded'
                            except Exception:
                                broker.client_info['projects']='failed'
                                raise BridgeError('Connected, but KVASIR could not load projects. Retry Reconnect; do not replace your pairing code.','projects_failed') from None
                        elif self.path=='/v1/unpair':
                            broker.validate_client(body);result=broker.reset_pairing()
                        elif self.path=='/v1/contact': result=broker.contact(body)
                        elif self.path=='/v1/capture': broker.contact(); result=broker.capture(body)
                        else: self.reply(404,dict(error='Unknown bridge route.')); return
                        self.reply(200,result)
                    except (ValueError,BridgeError,TimeoutError) as exc: self.reply(400,dict(error=str(exc)[:400],error_code=getattr(exc,'code','invalid_request')))
                    except Exception: self.reply(500,dict(error='KVASIR could not complete this operation. Check Browser and retry.',error_code='server_failed'))
            try: self.server=ThreadingHTTPServer(('127.0.0.1',self.port),Handler)
            except OSError: raise BridgeError('Chrome bridge port is in use. Use the running KVASIR instance or close the previous instance.') from None
            self.server.daemon_threads=True; self.port=self.server.server_port
            threading.Thread(target=self.server.serve_forever,daemon=True,name='KVASIR Chrome bridge').start(); return self
    def close(self):
        with self.lock:
            server,self.server=self.server,None
            if self.probe: self.probe['closed']=True; self.probe['event'].set()
        if server: server.shutdown(); server.server_close()
_singleton=None
_single_lock=threading.Lock()
def get_chrome_bridge(database_path=None):
    global _singleton
    with _single_lock:
        if _singleton is None: _singleton=Broker(database_path=database_path).start()
        elif database_path is not None and confined_path(_singleton.database_path)!=confined_path(database_path): raise BridgeError('Chrome connector already belongs to another database session.')
        elif _singleton.server is None: _singleton.start()
        return _singleton
