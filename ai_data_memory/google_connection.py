"""Read-only Google desktop OAuth and bounded, on-demand source retrieval."""
import base64,ctypes,hashlib,json,os,secrets,threading,time,urllib.parse,urllib.request,urllib.error,webbrowser
from ctypes import wintypes
from http.server import BaseHTTPRequestHandler,HTTPServer
from datetime import datetime,timedelta,timezone
from html.parser import HTMLParser
from .models import ROOT,confined_path,utc_now
HOME=ROOT/'data/google'
SCOPES=('https://www.googleapis.com/auth/gmail.readonly','https://www.googleapis.com/auth/calendar.events.readonly')
_LOCK=threading.Lock()
class GoogleError(RuntimeError):pass
class Cancelled(GoogleError):pass
def check(cancel):
    if cancel is not None and cancel.is_set():raise Cancelled('Google request stopped.')
def write_json(path,value):
    path=confined_path(path);path.parent.mkdir(parents=True,exist_ok=True)
    stage=path.with_name(path.name+'.'+secrets.token_hex(8)+'.tmp')
    try:
        with stage.open('x',encoding='utf-8') as f:json.dump(value,f,ensure_ascii=False,indent=2);f.flush();os.fsync(f.fileno())
        os.replace(stage,path)
    finally:
        if stage.exists():stage.unlink()
class Blob(ctypes.Structure):
    _fields_=[('cbData',wintypes.DWORD),('pbData',ctypes.POINTER(ctypes.c_ubyte))]
def protect(raw,decrypt=False):
    if os.name!='nt':raise GoogleError('Google credential storage requires Windows DPAPI.')
    buf=ctypes.create_string_buffer(raw);src=Blob(len(raw),ctypes.cast(buf,ctypes.POINTER(ctypes.c_ubyte)));dest=Blob()
    crypt=ctypes.WinDLL('crypt32',use_last_error=True);kernel=ctypes.WinDLL('kernel32',use_last_error=True)
    kernel.LocalFree.argtypes=[ctypes.c_void_p];kernel.LocalFree.restype=ctypes.c_void_p
    fn=crypt.CryptUnprotectData if decrypt else crypt.CryptProtectData
    fn.argtypes=[ctypes.POINTER(Blob),ctypes.c_void_p,ctypes.c_void_p,ctypes.c_void_p,ctypes.c_void_p,wintypes.DWORD,ctypes.POINTER(Blob)]
    fn.restype=wintypes.BOOL
    if not fn(ctypes.byref(src),None,None,None,None,1,ctypes.byref(dest)):raise GoogleError('Windows could not protect or unlock Google credentials.')
    try:return ctypes.string_at(dest.pbData,dest.cbData)
    finally:kernel.LocalFree(ctypes.cast(dest.pbData,ctypes.c_void_p))
def secure_save(name,value):
    path=confined_path(HOME/name);path.parent.mkdir(parents=True,exist_ok=True)
    stage=path.with_name(path.name+'.'+secrets.token_hex(8)+'.tmp')
    try:
        with stage.open('xb') as f:f.write(protect(json.dumps(value).encode()));f.flush();os.fsync(f.fileno())
        os.replace(stage,path)
    finally:
        if stage.exists():stage.unlink()
def secure_read(name):
    path=confined_path(HOME/name)
    if not path.exists():raise GoogleError('Google is not connected. Open Google in the conversation toolbar.')
    return json.loads(protect(path.read_bytes(),True))
def configure(path):
    if not _LOCK.acquire(blocking=False):raise GoogleError('A Google operation is already running.')
    try:
        raw=json.loads(__import__('pathlib').Path(path).read_text(encoding='utf-8-sig'))
        app=raw.get('installed',{})
        if not isinstance(app.get('client_id'),str) or not app['client_id'].endswith('.apps.googleusercontent.com'):raise GoogleError('Choose a Google Desktop app OAuth client JSON file.')
        if any(k in app and not isinstance(app[k],str) for k in ('client_id','client_secret')):raise GoogleError('Invalid desktop OAuth configuration.')
        # A different OAuth client requires a new sign-in. Preserve encrypted
        # prior settings only in the installation's backup directory.
        existing=confined_path(HOME/'client.dpapi')
        selected={k:app[k] for k in ('client_id','client_secret') if k in app}
        if existing.exists() and secure_read('client.dpapi')==selected:return status()
        folder=confined_path(ROOT/'backups'/('google-settings-'+secrets.token_hex(8)))
        for name in ('client.dpapi','token.dpapi','status.json'):
            current=confined_path(HOME/name)
            if current.exists():
                folder.mkdir(parents=True,exist_ok=True);current.replace(folder/name)
        # Endpoint URLs from supplied JSON never control network destinations.
        secure_save('client.dpapi',selected)
        return status()
    finally:_LOCK.release()
def status():
    path=confined_path(HOME/'status.json')
    value=json.loads(path.read_text(encoding='utf-8')) if path.exists() else {}
    return dict(value,configured=(HOME/'client.dpapi').exists(),authorized=(HOME/'token.dpapi').exists())
def request_json(url,data=None,token=None):
    parsed=urllib.parse.urlsplit(url)
    if parsed.scheme!='https' or parsed.hostname not in ('oauth2.googleapis.com','gmail.googleapis.com','www.googleapis.com'):raise GoogleError('Unapproved Google API endpoint.')
    headers={'Accept':'application/json'}
    if token:headers['Authorization']='Bearer '+token
    if data is not None:
        data=urllib.parse.urlencode(data).encode();headers['Content-Type']='application/x-www-form-urlencoded'
    req=urllib.request.Request(url,data=data,headers=headers)
    # Never forward bearer credentials through HTTP redirects.
    class NoRedirect(urllib.request.HTTPRedirectHandler):
        def redirect_request(self,*args,**kwargs):return None
    try:
        with urllib.request.build_opener(NoRedirect).open(req,timeout=25) as response:
            raw=response.read(12_000_001)
            if len(raw)>12_000_000:raise GoogleError('Google response exceeded the local size limit.')
            return json.loads(raw)
    except urllib.error.HTTPError as exc:
        raise GoogleError('Google API returned HTTP '+str(exc.code)+'. Check API access or reconnect if authorization expired.') from None
    except (urllib.error.URLError,TimeoutError):
        raise GoogleError('Google could not be reached. No fresh report can be claimed.') from None
def save_token(token,previous=None):
    value=dict(previous or {});value.update(token)
    returned=set(str(value.get('scope','')).split())
    if returned and returned!=set(SCOPES):raise GoogleError('Approve exactly the Gmail and Calendar read permissions; unexpected or missing scopes were refused.')
    value['expires_at']=time.time()+int(token.get('expires_in',3600))-90
    secure_save('token.dpapi',value)
    return value
def authorize(cancel=None):
    if not _LOCK.acquire(blocking=False):raise GoogleError('A Google operation is already running.')
    try:
        app=secure_read('client.dpapi');state=secrets.token_urlsafe(32);verifier=secrets.token_urlsafe(64)
        challenge=base64.urlsafe_b64encode(hashlib.sha256(verifier.encode()).digest()).decode().rstrip('=')
        received={}
        class Callback(BaseHTTPRequestHandler):
            def log_message(self,*args):pass
            def do_GET(self):
                url=urllib.parse.urlsplit(self.path);args=urllib.parse.parse_qs(url.query)
                if url.path!='/oauth/callback' or not secrets.compare_digest(args.get('state',[''])[0],state):
                    self.send_error(400);return
                received.update({k:v[0] for k,v in args.items()})
                self.send_response(200);self.send_header('Content-Type','text/plain; charset=utf-8');self.send_header('Cache-Control','no-store');self.end_headers()
                self.wfile.write(b'Return to KVASIR to finish checking the Google connection. You may close this tab.')
        with HTTPServer(('127.0.0.1',0),Callback) as server:
            server.timeout=.5
            redirect='http://127.0.0.1:'+str(server.server_port)+'/oauth/callback'
            query=dict(client_id=app['client_id'],redirect_uri=redirect,response_type='code',scope=' '.join(SCOPES),state=state,code_challenge=challenge,code_challenge_method='S256',access_type='offline',prompt='consent select_account',include_granted_scopes='false')
            if not webbrowser.open('https://accounts.google.com/o/oauth2/v2/auth?'+urllib.parse.urlencode(query)):raise GoogleError('Could not open the Google sign-in browser.')
            deadline=time.monotonic()+180
            while not received and time.monotonic()<deadline:check(cancel);server.handle_request()
        check(cancel)
        if not received.get('code'):raise GoogleError('Google sign-in was canceled, refused, or timed out.')
        token=request_json('https://oauth2.googleapis.com/token',dict(app,grant_type='authorization_code',code=received['code'],code_verifier=verifier,redirect_uri=redirect))
        value=save_token(token)
        profile=request_json('https://gmail.googleapis.com/gmail/v1/users/me/profile',token=value['access_token'])
        result=dict(account=profile['emailAddress'],connected_at=utc_now())
        write_json(HOME/'status.json',result)
        return result
    finally:_LOCK.release()
def access_token():
    value=secure_read('token.dpapi')
    if value.get('expires_at',0)>time.time():return value['access_token']
    if not value.get('refresh_token'):raise GoogleError('Google requires a new sign-in. Open Google and choose Sign in.')
    app=secure_read('client.dpapi')
    return save_token(request_json('https://oauth2.googleapis.com/token',dict(app,grant_type='refresh_token',refresh_token=value['refresh_token'])),value)['access_token']
class PlainHTML(HTMLParser):
    def __init__(self):super().__init__();self.parts=[];self.skip=0
    def handle_starttag(self,tag,attrs):
        if tag in ('script','style'):self.skip+=1
        if tag in ('p','br','div','li','tr'):self.parts.append('\n')
    def handle_endtag(self,tag):
        if tag in ('script','style'):self.skip=max(0,self.skip-1)
    def handle_data(self,data):
        if not self.skip:self.parts.append(data)
def plain(value):
    parser=PlainHTML();parser.feed(value or '');return ''.join(parser.parts).strip()
def body_text(payload):
    texts=[];html=[]
    def visit(part):
        if part.get('filename'):return
        data=part.get('body',{}).get('data')
        mime=part.get('mimeType','')
        if data and mime in ('text/plain','text/html'):
            decoded=base64.urlsafe_b64decode(data+'='*(-len(data)%4)).decode('utf-8',errors='replace')
            (texts if mime=='text/plain' else html).append(decoded)
        for child in part.get('parts',[]):visit(child)
    visit(payload)
    return ('\n'.join(texts) if texts else plain('\n'.join(html)))[:16000]
def fetch(start,end,mail_query='',calendar_id='primary',cancel=None):
    """Fresh bounded query; old cache is never silently substituted for API failure."""
    if not _LOCK.acquire(blocking=False):raise GoogleError('A Google operation is already running.')
    try:
        check(cancel);token=access_token();check(cancel)
        profile=request_json('https://gmail.googleapis.com/gmail/v1/users/me/profile',token=token)
        account=profile['emailAddress'];records=[];warnings=[]
        q='after:'+str(int((start-timedelta(days=30)).timestamp()))+' before:'+str(int(end.timestamp()))+' -in:spam -in:trash'
        if mail_query:q+=' '+mail_query
        page=request_json('https://gmail.googleapis.com/gmail/v1/users/me/messages?'+urllib.parse.urlencode({'q':q,'maxResults':100}),token=token)
        if page.get('nextPageToken'):warnings.append('Mail search exceeded 100 messages; this report covers the first 100 only. Narrow the topic or dates.')
        for item in page.get('messages',[]):
            check(cancel)
            msg=request_json('https://gmail.googleapis.com/gmail/v1/users/me/messages/'+urllib.parse.quote(item['id'],safe='')+'?format=full',token=token)
            payload=msg.get('payload',{});headers={h['name'].lower():h['value'] for h in payload.get('headers',[])}
            date=datetime.fromtimestamp(int(msg.get('internalDate',0))/1000,timezone.utc).isoformat()
            text='Subject: '+headers.get('subject','(no subject)')+'\nFrom: '+headers.get('from','')+'\nTo: '+headers.get('to','')+'\nSent: '+date+'\nLabels: '+', '.join(msg.get('labelIds',[]))+'\n\n'+body_text(payload)
            records.append(dict(kind='gmail',id=msg['id'],thread_id=msg.get('threadId'),title=headers.get('subject','(no subject)'),created_at=date,updated_at=None,url='https://mail.google.com/mail/u/'+urllib.parse.quote(account,safe='')+'/#all/'+msg['id'],text=text))
        params=dict(timeMin=start.isoformat(),timeMax=end.isoformat(),singleEvents='true',orderBy='startTime',maxResults=250)
        for page_number in range(2):
            check(cancel)
            page=request_json('https://www.googleapis.com/calendar/v3/calendars/'+urllib.parse.quote(calendar_id,safe='')+'/events?'+urllib.parse.urlencode(params),token=token)
            for event in page.get('items',[]):
                text=json.dumps({k:event.get(k) for k in ('summary','status','start','end','location','description','organizer','attendees','recurringEventId') if k in event},ensure_ascii=False)
                records.append(dict(kind='google-calendar',id=calendar_id+':'+event['id'],title=event.get('summary','(untitled event)'),created_at=event.get('created'),updated_at=event.get('updated'),url=event.get('htmlLink','https://calendar.google.com'),text=text))
            if not page.get('nextPageToken'):break
            params['pageToken']=page['nextPageToken']
        else:
            if page.get('nextPageToken'):warnings.append('Calendar search exceeded 500 events; coverage is partial.')
        result=dict(account=account,fetched_at=utc_now(),start=start.isoformat(),end=end.isoformat(),mail_start=(start-timedelta(days=30)).isoformat(),gmail_query=q,calendar_id=calendar_id,records=records,warnings=warnings,coverage='Mail text excerpts (maximum 16000 characters per message), no attachments; selected calendar window. Task completion is not inferred from read labels or past events.')
        # Mail and calendar both succeeded before publishing the new snapshot.
        check(cancel);key=datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%S%fZ')+'-'+secrets.token_hex(4)
        path=ROOT/'imports/google'/('snapshot-'+key+'.json');write_json(path,result)
        write_json(HOME/'status.json',dict(account=account,last_refresh=result['fetched_at'],snapshot=str(path)))
        return result
    finally:_LOCK.release()
