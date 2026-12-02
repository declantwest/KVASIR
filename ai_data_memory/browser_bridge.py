"""Authenticated loopback broker for the TimeTree-only Chrome reader."""
import argparse,json,re,secrets,threading,time
from datetime import date,timedelta
from http.server import BaseHTTPRequestHandler,ThreadingHTTPServer
from urllib.parse import urlsplit
from .models import ROOT,confined_path,utc_now
from .google_connection import protect,write_json
HOME=ROOT/'data/browser-bridge'
PORT=43127
class BridgeError(RuntimeError):pass
def calendar_url(value):
    u=urlsplit(str(value))
    if u.scheme!='https' or u.netloc!='timetreeapp.com' or not re.fullmatch(r'/calendars/[A-Za-z0-9_-]+/?',u.path) or u.query or u.fragment:raise BridgeError('Choose one TimeTree shared-calendar URL.')
    return 'https://timetreeapp.com'+u.path.rstrip('/')
def event_url(value,calendar):
    u=urlsplit(str(value))
    if u.scheme!='https' or u.netloc!='timetreeapp.com' or not u.path.startswith(urlsplit(calendar).path+'/events/') or not re.fullmatch(r'[A-Za-z0-9_-]+',u.path.rsplit('/',1)[-1]):raise BridgeError('Event URL crossed the paired calendar boundary.')
    if len(str(value))>1000:raise BridgeError('Event URL is too long.')
    return str(value)
def extension_id(value):
    if not isinstance(value,str) or not re.fullmatch('[a-p]{32}',value):raise BridgeError('Invalid Chrome extension identity.')
    return value
class Broker:
    def __init__(self,port=PORT,persist=True):
        self.lock=threading.RLock();self.persist=persist;self.pairing=None;self.pair_code=None;self.job=None;self.last_seen=None;self.server=None;self.attempts=[]
        if persist:
            path=confined_path(HOME/'pairing.dpapi')
            if path.exists():
                try:self.pairing=json.loads(protect(path.read_bytes(),True))
                except Exception:raise BridgeError('Saved browser pairing could not be unlocked.')
        self.port=port
    def save_pairing(self):
        if not self.persist:return
        path=confined_path(HOME/'pairing.dpapi');path.parent.mkdir(parents=True,exist_ok=True)
        stage=confined_path(HOME/('pairing-'+secrets.token_hex(6)+'.tmp'))
        try:
            with stage.open('xb') as f:f.write(protect(json.dumps(self.pairing).encode()));f.flush();__import__('os').fsync(f.fileno())
            stage.replace(path)
        finally:
            if stage.exists():stage.unlink()
    def code(self):
        with self.lock:
            if self.job and not self.job['event'].is_set():raise BridgeError('Wait for the current calendar request to finish before pairing.')
            self.pair_code=(secrets.token_urlsafe(24),time.monotonic()+300)
            return self.pair_code[0]
    def pair(self,body,origin):
        with self.lock:
            now=time.monotonic();self.attempts=[t for t in self.attempts if now-t<60]
            if len(self.attempts)>=10:raise BridgeError('Too many pairing attempts; wait one minute.')
            self.attempts.append(now);identity=extension_id(body.get('extension_id'))
            if origin and origin!='chrome-extension://'+identity:raise BridgeError('Browser identity mismatch.')
            if not self.pair_code or now>self.pair_code[1] or not secrets.compare_digest(str(body.get('code','')),self.pair_code[0]):raise BridgeError('Pairing code is invalid or expired.')
            calendar=calendar_url(body.get('calendar_url'));previous=self.pairing
            self.pairing=dict(extension_id=identity,token=secrets.token_urlsafe(40),calendar_url=calendar,paired_at=utc_now())
            try:self.save_pairing()
            except Exception:self.pairing=previous;raise
            self.pair_code=None
            return dict(token=self.pairing['token'],calendar_url=calendar)
    def authenticated(self,headers):
        with self.lock:
            if not self.pairing:return False
            origin=headers.get('Origin','')
            return (not origin or origin=='chrome-extension://'+self.pairing['extension_id']) and secrets.compare_digest(headers.get('X-KVASIR-Extension',''),self.pairing['extension_id']) and secrets.compare_digest(headers.get('Authorization',''),'Bearer '+self.pairing['token'])
    def status(self):
        with self.lock:return dict(running=self.server is not None,port=self.port,paired=bool(self.pairing),calendar_url=self.pairing.get('calendar_url') if self.pairing else None,last_browser_contact=self.last_seen,active_job=self.job['id'] if self.job and not self.job['event'].is_set() else None)
    def lease(self):
        with self.lock:
            self.last_seen=utc_now()
            if not self.job or self.job['event'].is_set() or self.job['leased']:return None
            self.job['leased']=True
            return {k:self.job[k] for k in ('id','calendar_url','days','max_events')}
    def result(self,body):
        with self.lock:
            job=self.job
            if not job or job['event'].is_set() or body.get('id')!=job['id']:raise BridgeError('The calendar request is no longer active.')
            if body.get('error'):
                job['error']=str(body['error'])[:400];job['event'].set();return
            completed=body.get('days')
            if not isinstance(completed,list) or completed!=job['days']:raise BridgeError('Browser did not verify every requested day.')
            records=body.get('events')
            if not isinstance(records,list) or len(records)>job['max_events']:raise BridgeError('Calendar event limit exceeded.')
            clean=[];seen=set()
            for item in records:
                if not isinstance(item,dict) or item.get('day') not in job['days']:raise BridgeError('Unexpected event date.')
                url=event_url(item.get('url'),job['calendar_url']);key=(item['day'],url)
                if key in seen:continue
                seen.add(key)
                title=item.get('title');text=item.get('text')
                if not isinstance(title,str) or not isinstance(text,str) or not title.strip() or len(title)>500 or len(text)>6000:raise BridgeError('Invalid event text.')
                clean.append(dict(day=item['day'],url=url,title=title,text=text,detail=bool(item.get('detail'))))
            warnings=body.get('warnings',[])
            if not isinstance(warnings,list) or len(warnings)>30:raise BridgeError('Invalid coverage warnings.')
            job['result']=dict(calendar_url=job['calendar_url'],days=completed,events=clean,warnings=[str(w)[:400] for w in warnings],captured_at=utc_now(),source='TimeTree browser DOM',partial=True)
            job['event'].set()
    def capture(self,start,end,cancel=None,timeout=240):
        first=date.fromisoformat(start);last=date.fromisoformat(end)
        if not 1<=(last-first).days<=14:raise BridgeError('Browser reports support 1 to 14 days.')
        with self.lock:
            if not self.pairing:raise BridgeError('Pair your browser first using Browser in the conversation toolbar.')
            if self.job and not self.job['event'].is_set():raise BridgeError('A calendar capture is already running.')
            job=dict(id=secrets.token_urlsafe(24),calendar_url=self.pairing['calendar_url'],days=[(first+timedelta(days=i)).isoformat() for i in range((last-first).days)],max_events=80,leased=False,event=threading.Event())
            self.job=job
        deadline=time.monotonic()+timeout
        while not job['event'].wait(.1):
            if cancel is not None and cancel.is_set():
                job['event'].set();raise BridgeError('Browser request stopped.')
            if time.monotonic()>deadline:
                job['event'].set();raise BridgeError('Browser reader timed out. Keep Chrome and a signed-in TimeTree tab open, then retry.')
        if job.get('error'):raise BridgeError(job['error'])
        if not job.get('result'):raise BridgeError('No verified browser snapshot was returned.')
        snapshot=job['result']
        path=ROOT/'imports/timetree'/('snapshot-'+job['id']+'.json')
        if self.persist:write_json(path,snapshot)
        return snapshot
    def start(self):
        if self.server:return self
        broker=self
        class Handler(BaseHTTPRequestHandler):
            def log_message(self,*args):pass
            def reply(self,status,value):
                raw=json.dumps(value).encode();self.send_response(status)
                origin=self.headers.get('Origin','')
                if re.fullmatch(r'chrome-extension://[a-p]{32}',origin):
                    self.send_header('Access-Control-Allow-Origin',origin);self.send_header('Vary','Origin')
                self.send_header('Content-Type','application/json');self.send_header('Cache-Control','no-store')
                self.send_header('Content-Length',str(len(raw)));self.end_headers();self.wfile.write(raw)
            def allowed(self):
                if self.client_address[0]!='127.0.0.1' or self.headers.get('Host')!='127.0.0.1:'+str(broker.port):return False
                origin=self.headers.get('Origin','')
                return not origin or bool(re.fullmatch(r'chrome-extension://[a-p]{32}',origin))
            def do_OPTIONS(self):
                if not self.allowed():self.reply(403,{});return
                self.send_response(204);self.send_header('Access-Control-Allow-Origin',self.headers.get('Origin',''))
                self.send_header('Access-Control-Allow-Methods','GET, POST, OPTIONS')
                self.send_header('Access-Control-Allow-Headers','Content-Type, Authorization, X-KVASIR-Extension')
                self.end_headers()
            def do_GET(self):
                if not self.allowed() or not broker.authenticated(self.headers):self.reply(403,{'error':'Unauthorized browser'});return
                if self.path=='/api/job':self.reply(200,{'job':broker.lease()})
                elif self.path=='/api/status':self.reply(200,broker.status())
                else:self.reply(404,{})
            def do_POST(self):
                if not self.allowed():self.reply(403,{});return
                if self.path!='/api/pair' and not broker.authenticated(self.headers):self.reply(403,{});return
                try:
                    if self.headers.get('Content-Type','').split(';')[0]!='application/json':raise BridgeError('JSON required.')
                    size=int(self.headers.get('Content-Length','0'))
                    if not 0<size<=700000:raise BridgeError('Invalid payload size.')
                    self.connection.settimeout(10)
                    body=json.loads(self.rfile.read(size))
                    if not isinstance(body,dict):raise BridgeError('JSON object required.')
                    if self.path=='/api/pair':value=broker.pair(body,self.headers.get('Origin',''))
                    elif self.path=='/api/result':broker.result(body);value={'ok':True}
                    else:self.reply(404,{});return
                    self.reply(200,value)
                except (ValueError,BridgeError,TimeoutError) as exc:self.reply(400,{'error':str(exc)[:400]})
                except Exception:self.reply(500,{'error':'Local bridge could not process the request.'})
        try:self.server=ThreadingHTTPServer(('127.0.0.1',self.port),Handler)
        except OSError:raise BridgeError('The browser bridge port is in use. Use the existing KVASIR bridge process or close it before starting another.') from None
        self.server.daemon_threads=True;self.port=self.server.server_port
        threading.Thread(target=self.server.serve_forever,daemon=True,name='KVASIR loopback browser bridge').start()
        return self
    def close(self):
        if self.server:self.server.shutdown();self.server.server_close();self.server=None
_singleton=None
_single_lock=threading.Lock()
def get_bridge():
    global _singleton
    with _single_lock:
        if _singleton is None:_singleton=Broker().start()
        return _singleton
def main():
    parser=argparse.ArgumentParser();parser.add_argument('action',choices=['serve']);args=parser.parse_args()
    bridge=get_bridge()
    print('KVASIR TimeTree bridge listening on 127.0.0.1:'+str(bridge.port),flush=True)
    print('Pairing code (five minutes): '+bridge.code(),flush=True)
    try:
        while True:time.sleep(1)
    except KeyboardInterrupt:bridge.close()
if __name__=='__main__':main()
