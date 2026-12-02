"""Explicit text-only provider calls. No credentials or hidden reasoning are persisted."""
import json
import os
import re
from urllib.request import Request, build_opener, HTTPRedirectHandler, ProxyHandler
from urllib.error import HTTPError, URLError

PROVIDERS = {'openai': 'OPENAI_API_KEY', 'anthropic': 'ANTHROPIC_API_KEY', 'google': 'GEMINI_API_KEY'}

class ProviderError(RuntimeError):
    pass

class _NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        raise ProviderError('Provider redirect refused; check the configured provider.')

def availability(connection):
    """Configuration readiness only, never an authentication or model availability claim."""
    provider=connection.get('provider','')
    transport=connection.get('transport','')
    if transport in ('mcp','external_client','manual'):
        return {'status':'external_client','can_execute':False,'detail':'Use a memory-enabled client or copy a handoff.'}
    if provider=='ollama' and transport=='local':
        return {'status':'not_probed','can_execute':True,'detail':'Requires an already installed model in local Ollama.'}
    env=PROVIDERS.get(provider)
    ready=bool(env and os.environ.get(env))
    return {'status':'credentials_present_not_tested' if ready else 'credentials_missing',
            'can_execute':ready and transport=='api','credential_environment':env}

def request_spec(connection,prompt,*,max_output_tokens=1024):
    """Build a bounded request for documented official endpoints; no arbitrary URL routing."""
    provider=connection.get('provider','');transport=connection.get('transport','')
    model=connection.get('model_id','')
    if not isinstance(prompt,str) or not prompt.strip() or len(prompt)>100000:
        raise ValueError('Prompt must contain 1 to 100000 characters.')
    if not isinstance(model,str) or not re.fullmatch(r'[A-Za-z0-9_.:/-]{1,200}',model):
        raise ValueError('Enter a valid provider model identifier.')
    if type(max_output_tokens) is not int or not 128<=max_output_tokens<=8192:
        raise ValueError('Output token limit must be 128 to 8192.')
    headers={'Content-Type':'application/json','Accept':'application/json'}
    if provider=='ollama' and transport=='local':
        return 'http://127.0.0.1:11434/api/chat',headers,{
            'model':model,'messages':[{'role':'user','content':prompt}],
            'stream':False,'options':{'num_predict':max_output_tokens}},False
    if transport!='api' or provider not in PROVIDERS:
        raise ValueError('This connection uses an external client or unsupported execution transport.')
    credential=os.environ.get(PROVIDERS[provider],'').strip()
    if not credential:raise ProviderError('Set '+PROVIDERS[provider]+' in the KVASIR process environment first.')
    if any(c in credential for c in '\r\n'):raise ProviderError('Invalid credential format.')
    if provider=='openai':
        headers['Authorization']='Bearer '+credential
        return 'https://api.openai.com/v1/responses',headers,{
            'model':model,'input':prompt,'max_output_tokens':max_output_tokens,'store':False},True
    if provider=='anthropic':
        headers.update({'Authorization':'Bearer '+credential,'anthropic-version':'2026-10-21'})
        return 'https://api.anthropic.com/v1/messages',headers,{
            'model':model,'max_tokens':max_output_tokens,'messages':[{'role':'user','content':prompt}]},True
    if not re.fullmatch(r'[A-Za-z0-9_.-]{1,200}',model):
        raise ValueError('Gemini model identifier must be the model name without a path.')
    headers['x-goog-api-key']=credential
    return 'https://generativelanguage.googleapis.com/v1beta/models/'+model+':generateContent',headers,{
        'contents':[{'role':'user','parts':[{'text':prompt}]}],
        'generationConfig':{'maxOutputTokens':max_output_tokens}},True

def _text_response(provider,data):
    if not isinstance(data,dict):raise ProviderError('Provider returned an invalid response.')
    if data.get('error'):raise ProviderError('Provider reported an error; check model access and account limits.')
    if provider=='openai':
        text='\n'.join(p.get('text','') for o in data.get('output',[]) if o.get('type')=='message'
                       for p in o.get('content',[]) if p.get('type')=='output_text')
        status=data.get('status','completed');usage=data.get('usage',{})
    elif provider=='anthropic':
        text='\n'.join(p.get('text','') for p in data.get('content',[]) if p.get('type')=='text')
        status=data.get('stop_reason','completed');usage=data.get('usage',{})
    elif provider=='google':
        candidates=data.get('candidates',[])
        first=candidates[0] if candidates else {}
        text='\n'.join(p.get('text','') for p in first.get('content',{}).get('parts',[]) if not p.get('thought'))
        status=first.get('finishReason','blocked');usage=data.get('usageMetadata',{})
    else:
        text=data.get('message',{}).get('content','')
        status=data.get('done_reason','completed');usage={k:data[k] for k in ('prompt_eval_count','eval_count') if k in data}
    if not isinstance(text,str) or not text.strip():
        raise ProviderError('No visible answer returned; the request may be blocked, incomplete, or require more output tokens.')
    return {'text':text,'status':status,'usage':usage}

def generate(connection,prompt,*,allow_remote=False,max_output_tokens=1024,timeout=60):
    """Run only on an explicit call. Remote transmission must be enabled for this invocation."""
    provider=connection.get('provider','')
    if connection.get('transport')=='api' and allow_remote is not True:
        raise ProviderError('Review the handoff and explicitly enable remote execution before sending project context.')
    if not isinstance(timeout,(int,float)) or isinstance(timeout,bool) or not 1<=timeout<=180:
        raise ValueError('Timeout must be 1 to 180 seconds.')
    url,headers,payload,remote=request_spec(connection,prompt,max_output_tokens=max_output_tokens)
    # Never follow redirects with credentials. Local calls bypass environment proxies.
    opener=build_opener(_NoRedirect()) if remote else build_opener(ProxyHandler({}),_NoRedirect())
    req=Request(url,data=json.dumps(payload,ensure_ascii=False).encode('utf-8'),headers=headers,method='POST')
    try:
        with opener.open(req,timeout=timeout) as response:
            raw=response.read(4*1024*1024+1)
        if len(raw)>4*1024*1024:raise ProviderError('Provider response exceeded the local size limit.')
        result=_text_response(provider,json.loads(raw))
    except HTTPError as exc:
        raise ProviderError('Provider HTTP '+str(exc.code)+'; check model access, credentials and usage limits.') from None
    except (URLError,TimeoutError,OSError):
        raise ProviderError('Provider connection failed or timed out. The request may have reached the provider; it was not retried.') from None
    except (ValueError,KeyError,TypeError,AttributeError):
        raise ProviderError('Provider returned malformed response data.') from None
    return {**result,'provider':provider,'model_id':connection['model_id'],'remote':remote,
            'authority':'assistant_statement','verification':'unverified'}
