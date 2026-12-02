const fs=require('node:fs'),path=require('node:path'),vm=require('node:vm'),test=require('node:test'),assert=require('node:assert/strict');
const source=fs.readFileSync(path.join(__dirname,'../browser-extension/kvasir/worker.js'),'utf8'),ID='a'.repeat(32);
function fixture(options={}){
 const storage={},requests=[];let pairCount=0,revoked=false;
 const info={connector_id:'kvasir.chrome',connector_name:'KVASIR Browser Connector',protocol_version:2,app_version:'1.2.1',instance_id:'instance-A'};
 const chrome={runtime:{id:ID,getURL:p=>'chrome-extension://'+ID+'/'+p,getManifest:()=>({version:'0.2.0'}),onMessage:{addListener(){}},onInstalled:{addListener(){}},onStartup:{addListener(){}}},storage:{local:{get:async keys=>Object.fromEntries(keys.filter(k=>k in storage).map(k=>[k,storage[k]])),set:async values=>{if(options.storageFail&&values.token)throw Error('quota');Object.assign(storage,values);},remove:async keys=>{keys.forEach(k=>delete storage[k]);}}},alarms:{onAlarm:{addListener(){}},get:async()=>({name:'existing'}),create:async()=>{}}};
 const fetch=async(url,request)=>{
  requests.push({url,request});assert.equal(request.method,'POST');assert.equal(request.credentials,'omit');
  const body=JSON.parse(request.body),route=new URL(url).pathname;let value,status=200;
  assert.equal(request.headers['X-KVASIR-Extension'],ID);
  if(options.offline)throw Error('network');
  if(route==='/v1/hello')value=options.oldProtocol?{...info,protocol_version:1}:info;
  else if(route==='/v1/pair'){pairCount++;value={...info,token:'saved-token',paired_at:'2026-12-01T00:00:00Z'};}
  else if(route==='/v1/status'){assert.equal(request.headers.Authorization,'Bearer saved-token');if(revoked||options.authFail){status=403;value={error:'Credentials revoked',error_code:'authentication_failed'};}else value={...info,paired:true};}
  else if(route==='/v1/projects'){if(options.projectsFail){status=400;value={error:'Database unavailable',error_code:'projects_failed'};}else value={...info,projects:[{id:'p',name:'Project'}]};}
  else if(route==='/v1/unpair'){revoked=true;value={...info,reset:true};}
  else if(route==='/v1/contact')value={test_id:null};
  else throw Error('Unexpected '+route);
  return{ok:status===200,status,json:async()=>value};
 };
 const context=vm.createContext({chrome,fetch,AbortSignal,URL,Date,console});
 vm.runInContext(source,context);
 return{run:message=>vm.runInContext('handle',context)(message),storage,requests,pairCount:()=>pairCount};
}
test('pairing exposes all five successful stages and uses POST for metadata',async()=>{const f=fixture();const r=await f.run({type:'pair',code:'KV2-instance-code'});assert.equal(r.connected,true);assert.equal(r.projects_loaded,true);for(const s of Object.values(r.stages))assert.equal(s.state,'passed');assert.equal(f.storage.token,'saved-token');assert.equal(f.pairCount(),1);});
test('project failure cannot turn accepted pairing into unpaired state',async()=>{const f=fixture({projectsFail:true});const r=await f.run({type:'pair',code:'KV2-code'});assert.equal(r.paired,true);assert.equal(r.connected,true);assert.equal(r.projects_loaded,false);assert.equal(r.stages.load_projects.code,'projects_failed');assert.equal(r.stages.check_connection.state,'passed');});
test('Chrome credential storage failure is separate from code acceptance',async()=>{const f=fixture({storageFail:true});const r=await f.run({type:'pair',code:'KV2-code'});assert.equal(r.stages.accept_code.state,'passed');assert.equal(r.stages.save_credentials.code,'client_credentials_failed');assert.equal(r.connected,false);assert.equal(f.pairCount(),1);});
test('reconnect uses credentials without consuming a new code',async()=>{const f=fixture();await f.run({type:'pair',code:'KV2-code'});const r=await f.run({type:'reconnect'});assert.equal(f.pairCount(),1);assert.equal(r.connected,true);assert.equal(r.stages.accept_code.state,'saved');});
test('repeated clicks share a single pending handshake',async()=>{const f=fixture();const [a,b]=await Promise.all([f.run({type:'pair',code:'KV2-code'}),f.run({type:'pair',code:'KV2-code'})]);assert.equal(f.pairCount(),1);assert.equal(a.connected,true);assert.equal(b.connected,true);});
test('reset clears only browser credentials and revokes native pairing',async()=>{const f=fixture();await f.run({type:'pair',code:'KV2-code'});f.storage.unrelated='keep';const r=await f.run({type:'reset'});assert.equal(r.remote_reset,true);assert.equal(r.memory_preserved,true);assert.equal(f.storage.token,undefined);assert.equal(f.storage.unrelated,'keep');});
test('missing bridge is reported at discovery',async()=>{const f=fixture({offline:true});const r=await f.run({type:'connect'});assert.equal(r.stages.find_kvasir.code,'bridge_unavailable');assert.equal(r.paired,false);});
test('incompatible protocol is identified before accepting a code',async()=>{const f=fixture({oldProtocol:true});const r=await f.run({type:'pair',code:'KV2-code'});assert.equal(r.stages.find_kvasir.code,'protocol_mismatch');assert.equal(f.pairCount(),0);});
test('revoked credentials fail the connection stage without replacing the code',async()=>{const f=fixture({authFail:true});const r=await f.run({type:'pair',code:'KV2-code'});assert.equal(r.stages.accept_code.state,'passed');assert.equal(r.stages.save_credentials.state,'passed');assert.equal(r.stages.check_connection.code,'authentication_failed');assert.equal(f.pairCount(),1);});
