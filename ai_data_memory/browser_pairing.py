"""Pairing lifecycle and safe diagnostics for the general Chrome connector."""
import hashlib,json,re,secrets,time
from collections import deque
from datetime import datetime,timedelta,timezone
from .models import ROOT,utc_now
CONNECTOR_ID='kvasir.chrome'
CONNECTOR_NAME='KVASIR Browser Connector'
PROTOCOL_VERSION=2
MIN_EXTENSION_VERSION='0.2.0'
class PairingError(RuntimeError):
    def __init__(self,message,code='bridge_error'):
        super().__init__(message);self.code=code
def release_version():
    try:return json.loads((ROOT/'version.json').read_text(encoding='utf-8'))['version']
    except (OSError,ValueError,KeyError):return 'unknown'
class PairingLifecycle:
    def initialize_pairing_lifecycle(self):
        self.instance_id=secrets.token_hex(8);self.app_version=release_version();self.code_state='not_issued'
        self.code_expires_at=None;self.used_codes=deque(maxlen=20);self.replaced_codes=deque(maxlen=20)
        self.request_history=deque(maxlen=100);self.client_info={};self.extension_credentials_saved=False
        if self.persist:
            from .chrome_bridge import HOME
            path=HOME/'request-diagnostics.json'
            try:
                if path.is_file() and path.stat().st_size<200000:
                    entries=json.loads(path.read_text(encoding='utf-8')).get('requests',[])
                    allowed={'at','method','path','status','error_code','origin_present','origin_kind','extension_header_matches_origin','instance_id','protocol_version','app_version'}
                    self.request_history.extend({k:v for k,v in row.items() if k in allowed} for row in entries[-100:] if isinstance(row,dict))
            except (OSError,ValueError,TypeError,AttributeError):pass
    def hello(self):
        return dict(connector_id=CONNECTOR_ID,connector_name=CONNECTOR_NAME,
                    protocol_version=PROTOCOL_VERSION,app_version=self.app_version,
                    minimum_extension_version=MIN_EXTENSION_VERSION,instance_id=self.instance_id,
                    code_format='KV2')
    def validate_client(self,body):
        if body.get('connector_id')!=CONNECTOR_ID:
            raise PairingError('Use KVASIR Browser Connector, not the retired calendar reader. Reload the general connector.','wrong_connector')
        if type(body.get('protocol_version')) is not int or body['protocol_version']!=PROTOCOL_VERSION:
            raise PairingError('App and extension protocols differ. Reload KVASIR Browser Connector and restart KVASIR.','protocol_mismatch')
        version=body.get('extension_version')
        if not isinstance(version,str) or not re.fullmatch(r'\d+\.\d+\.\d+',version) or tuple(map(int,version.split('.')))<(0,2,0):
            raise PairingError('The installed extension is older than 0.2.0 or did not report its version. Reload KVASIR Browser Connector in Chrome.','extension_version_mismatch')
        instance=body.get('instance_id')
        if instance is not None and instance!=self.instance_id:
            raise PairingError('KVASIR restarted or another app instance answered. Reconnect, then copy the code from this instance.','wrong_instance')
    def code(self,replace=False):
        with self.lock:
            if self.pair_code and time.monotonic()<self.pair_code[1] and not replace:
                return self.pair_code[0]
            if self.pair_code and replace:self.replaced_codes.append(hashlib.sha256(self.pair_code[0].encode()).hexdigest())
            value='KV2-'+self.instance_id[:8]+'-'+secrets.token_urlsafe(18)
            self.pair_code=(value,time.monotonic()+300);self.code_state='active'
            self.code_expires_at=(datetime.now(timezone.utc)+timedelta(seconds=300)).isoformat()
            return value
    def pairing_code_status(self):
        with self.lock:
            seconds=int(max(0,self.pair_code[1]-time.monotonic())+0.999) if self.pair_code else 0
            state=self.code_state
            if self.pair_code and not seconds:state='expired'
            return dict(state=state,remaining_seconds=seconds,expires_at=self.code_expires_at)
    def validate_code(self,value):
        if not isinstance(value,str) or not value.strip():raise PairingError('Paste the code shown in KVASIR Browser.','code_missing')
        value=value.strip()
        if not value.startswith('KV2-'):raise PairingError('This is not a general browser code. Use a KV2 code from the current KVASIR Browser panel.','wrong_connector')
        pieces=value.split('-')
        if len(pieces)<3:raise PairingError('The code is incomplete. Copy the entire code.','code_incorrect')
        if pieces[1]!=self.instance_id[:8]:raise PairingError('The code belongs to a different or restarted KVASIR instance. Copy a code from this instance.','wrong_instance')
        digest=hashlib.sha256(value.encode()).hexdigest()
        if digest in self.used_codes:raise PairingError('This code was already accepted. Try Reconnect; if credentials were not saved, explicitly replace the code.','code_used')
        if digest in self.replaced_codes:raise PairingError('This code was explicitly replaced. Copy the currently displayed code.','code_replaced')
        if not self.pair_code:raise PairingError('No code is active in this app instance. Generate a code in KVASIR Browser.','code_not_issued')
        if not secrets.compare_digest(value,self.pair_code[0]):raise PairingError('The code does not match. Copy the complete displayed code.','code_incorrect')
        if time.monotonic()>self.pair_code[1]:raise PairingError('The code expired. Generate a new code in KVASIR Browser.','code_expired')
        return value,digest
    def pair(self,body,origin):
        with self.lock:
            now=time.monotonic();self.attempts=[stamp for stamp in self.attempts if now-stamp<60]
            if len(self.attempts)>=10:raise PairingError('Too many failed attempts. Wait one minute before trying again.','rate_limited')
            identity=body.get('extension_id')
            if not isinstance(identity,str) or not re.fullmatch(r'[a-p]{32}',identity):raise PairingError('Invalid extension identity.','extension_identity')
            if origin!='chrome-extension://'+identity:raise PairingError('The extension identity does not match the request origin.','origin_mismatch')
            try:value,digest=self.validate_code(body.get('code'))
            except PairingError:self.attempts.append(now);raise
            old=self.pairing
            self.pairing=dict(extension_id=identity,token=secrets.token_urlsafe(40),paired_at=utc_now())
            try:self.save_pairing()
            except Exception:
                self.pairing=old
                raise PairingError('KVASIR could not save its pairing credentials. The code is still valid; retry after checking local storage.','server_credentials_failed') from None
            self.used_codes.append(digest);self.pair_code=None;self.code_state='used'
            self.last_error=None;self.last_seen=utc_now();self.last_seen_clock=time.monotonic()
            self.extension_credentials_saved=False;self.attempts=[]
            return dict(token=self.pairing['token'],paired_at=self.pairing['paired_at'],**self.hello())
    def reset_pairing(self):
        with self.lock:
            if self.capture_lock.locked():raise PairingError('Wait for the current capture to finish before resetting pairing.','capture_busy')
            old=self.pairing;self.pairing=None
            try:self.save_pairing()
            except Exception:
                self.pairing=old
                raise PairingError('Pairing could not be reset on disk. Existing pairing is preserved.','reset_failed') from None
            self.pair_code=None;self.code_state='not_issued';self.code_expires_at=None
            self.last_seen=None;self.last_seen_clock=None;self.extension_credentials_saved=False;self.client_info={}
            if self.probe:self.probe['closed']=True;self.probe['event'].set()
            return dict(reset=True,memory_preserved=True,**self.hello())
    def note_client(self,body):
        version=body.get('extension_version')
        if isinstance(version,str) and re.fullmatch(r'\d+\.\d+\.\d+',version):self.client_info['extension_version']=version
        if body.get('credentials_saved') is True:self.extension_credentials_saved=True
    def diagnostic_fields(self):
        return dict(**self.hello(),pairing_code=self.pairing_code_status(),
                    extension_version=self.client_info.get('extension_version'),
                    connection_stages=dict(find_kvasir='ready' if self.server else 'unavailable',
                        accept_code='saved' if self.pairing else 'not_paired',
                        save_credentials='verified' if self.extension_credentials_saved else 'not_verified',
                        check_connection='fresh' if self.last_seen_clock is not None and time.monotonic()-self.last_seen_clock<=75 else 'not_verified',
                        load_projects=self.client_info.get('projects','not_verified')),
                    request_diagnostics=list(self.request_history))
    def record_request(self,method,path,headers,status,error_code=None):
        from .google_connection import write_json
        origin=headers.get('Origin','')
        item=dict(at=utc_now(),instance_id=self.instance_id,protocol_version=PROTOCOL_VERSION,app_version=self.app_version,method=method,path=path if path in ('/v1/hello','/v1/pair','/v1/contact','/v1/status','/v1/projects','/v1/capture','/v1/unpair') else '/unknown',
            status=status,error_code=error_code,origin_present=bool(origin),
            origin_kind='extension' if re.fullmatch(r'chrome-extension://[a-p]{32}',origin) else 'absent' if not origin else 'other',
            extension_header_matches_origin=origin=='chrome-extension://'+headers.get('X-KVASIR-Extension',''))
        with self.lock:
            self.request_history.append(item)
            if self.persist:
                from .chrome_bridge import HOME
                try:write_json(HOME/'request-diagnostics.json',dict(requests=list(self.request_history)))
                except OSError:pass
