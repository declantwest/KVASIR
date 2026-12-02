/* General Chrome transport. All bridge calls are POST; no page reads occur here. */
const KVASIR_LOCAL='http://127.0.0.1:43128';
const ALARM='kvasir-browser-contact';
const CONNECTOR='kvasir.chrome',PROTOCOL=2;
let connectionWork=null;
const client=()=>({connector_id:CONNECTOR,protocol_version:PROTOCOL,extension_version:chrome.runtime.getManifest().version});
function problem(message,code){const error=Error(message);error.code=code;return error;}
async function bridge(path,body={},token){
 const headers={'Content-Type':'application/json','X-KVASIR-Extension':chrome.runtime.id};
 if(token)headers.Authorization='Bearer '+token;
 let response;
 try{response=await fetch(KVASIR_LOCAL+path,{method:'POST',headers,body:JSON.stringify(body),cache:'no-store',credentials:'omit',mode:'cors',signal:AbortSignal.timeout(12000)});}
 catch(error){throw problem(error.name==='TimeoutError'?'KVASIR did not respond in time. Open the app and retry Reconnect.':'Cannot reach KVASIR. Open the app and its Browser panel, then retry Reconnect.',error.name==='TimeoutError'?'timeout':'bridge_unavailable');}
 let result;
 try{result=await response.json();}catch(_){throw problem('A different service answered on the KVASIR port. Close the conflicting instance and restart KVASIR.','wrong_service');}
 if(!response.ok)throw problem(result.error||'Bridge request failed.',result.error_code||(response.status===404?'protocol_mismatch':'server_failed'));
 return result;
}
async function discover(){
 const info=await bridge('/v1/hello',client());
 if(info.connector_id!==CONNECTOR||info.protocol_version!==PROTOCOL)throw problem('The app and extension do not use the same general-browser protocol. Restart KVASIR and reload the general connector.','protocol_mismatch');
 const current=chrome.runtime.getManifest().version;
 if(info.minimum_extension_version&&current.split('.').map(n=>Number(n)).reduce((v,n,i)=>v+n*Math.pow(1000,2-i),0)<info.minimum_extension_version.split('.').map(n=>Number(n)).reduce((v,n,i)=>v+n*Math.pow(1000,2-i),0))
  throw problem('Reload KVASIR Browser Connector: installed version '+current+' is older than '+info.minimum_extension_version+'.','extension_version_mismatch');
 return info;
}
async function config(){
 const value=await chrome.storage.local.get(['token','paired_at']);
 if(typeof value.token!=='string'||!value.token)throw problem('No browser credentials are saved. Copy a KV2 code from KVASIR Browser and choose Pair.','credentials_missing');
 return value;
}
async function heartbeat(){
 try{
  const {token}=await config();const result=await bridge('/v1/contact',{...client(),credentials_saved:true},token);
  if(result.test_id)await bridge('/v1/contact',{...client(),credentials_saved:true,test_id:result.test_id},token);
  await chrome.storage.local.set({last_contact:new Date().toISOString(),last_error:null});
 }catch(error){await chrome.storage.local.set({last_error:{code:error.code||'contact_failed',message:String(error.message).slice(0,400)}});}
}
async function connectNow(code){
 const stages=Object.fromEntries(['find_kvasir','accept_code','save_credentials','check_connection','load_projects'].map(key=>[key,{state:'pending'}]));
 const result={paired:false,connected:false,projects:[],projects_loaded:false,stages,extension_version:chrome.runtime.getManifest().version};
 let stage='find_kvasir';
 const pass=(key,details)=>{stages[key]={state:'passed',...details};};
 try{
  const hello=await discover();Object.assign(result,hello,{extension_version:chrome.runtime.getManifest().version});pass(stage,{message:'General KVASIR found.'});
  let credentials;
  if(code!==undefined){
   stage='accept_code';
   if(typeof code!=='string'||!code.trim()||code.length>200)throw problem('Paste the complete KV2 code from KVASIR Browser.','code_missing');
   credentials=await bridge('/v1/pair',{...client(),instance_id:hello.instance_id,extension_id:chrome.runtime.id,code:code.trim()});
   pass(stage,{message:'KVASIR accepted this code.'});result.paired=true;
   stage='save_credentials';
   try{
    await chrome.storage.local.set({token:credentials.token,paired_at:credentials.paired_at,last_error:null});
    const saved=await chrome.storage.local.get(['token']);
    if(saved.token!==credentials.token)throw Error('Credential read-back did not match.');
   }catch(_){throw problem('KVASIR accepted the code, but Chrome could not save its credentials. Check extension storage; then explicitly replace the used code.','client_credentials_failed');}
   pass(stage,{message:'Chrome saved and verified its credentials.'});
  }else{
   stage='save_credentials';credentials=await config();pass(stage,{message:'Saved Chrome credentials loaded.'});stages.accept_code={state:'saved',message:'Using saved pairing; no code was replaced.'};
  }
  stage='check_connection';
  const status=await bridge('/v1/status',{...client(),instance_id:hello.instance_id,credentials_saved:true},credentials.token);
  if(status.connector_id!==CONNECTOR||status.protocol_version!==PROTOCOL)throw problem('The connected app protocol changed. Retry Reconnect.','protocol_mismatch');
  result.paired=true;result.connected=true;pass(stage,{message:'Authenticated connection verified.'});
  await chrome.storage.local.set({last_contact:new Date().toISOString(),last_error:null});
  stage='load_projects';
  try{
   const projects=await bridge('/v1/projects',{...client(),instance_id:hello.instance_id},credentials.token);
   if(!Array.isArray(projects.projects))throw problem('KVASIR returned an invalid project list.','projects_failed');
   result.projects=projects.projects;result.projects_loaded=true;pass(stage,{message:String(result.projects.length)+' projects loaded.'});
  }catch(error){stages[stage]={state:'failed',code:error.code||'projects_failed',message:error.message};result.error_code=error.code||'projects_failed';result.error='Connected, but projects could not be loaded. Retry Reconnect; do not generate another pairing code.';}
 }catch(error){
  stages[stage]={state:'failed',code:error.code||'connection_failed',message:String(error.message).slice(0,500)};result.error_code=error.code||'connection_failed';result.error=error.message;
  if(stage==='check_connection'&&error.code==='authentication_failed')result.paired=false;
  await chrome.storage.local.set({last_error:{stage,code:result.error_code,message:result.error}});
 }
 await chrome.storage.local.set({connection_diagnostics:result});
 return result;
}
function connect(code){
 if(connectionWork)return connectionWork;
 connectionWork=connectNow(code).finally(()=>{connectionWork=null;});return connectionWork;
}
async function reset(){
 let remote=false;
 try{const hello=await discover();const {token}=await config();await bridge('/v1/unpair',{...client(),instance_id:hello.instance_id},token);remote=true;}
 catch(error){if(!['authentication_failed','credentials_missing'].includes(error.code))throw error;}
 await chrome.storage.local.remove(['token','paired_at','last_contact','last_error','connection_diagnostics']);
 return {reset:true,remote_reset:remote,memory_preserved:true,message:remote?'Pairing reset on both sides. Saved memory and captures were preserved.':'Chrome credentials cleared. If KVASIR still shows paired, reset pairing in its Browser panel.'};
}
async function handle(message){
 if(message.type==='hello')return await discover();
 if(message.type==='pair')return await connect(message.code);
 if(['connect','reconnect','status'].includes(message.type))return await connect();
 if(message.type==='reset')return await reset();
 if(message.type==='projects'){const hello=await discover();const {token}=await config();return await bridge('/v1/projects',{...client(),instance_id:hello.instance_id},token);}
 if(message.type==='capture'){
  if(!message.payload||typeof message.payload!=='object'||Array.isArray(message.payload))throw problem('No page capture was provided.','capture_missing');
  const {token}=await config();return await bridge('/v1/capture',message.payload,token);
 }
 if(message.type==='contact'){await heartbeat();return {contacted:true};}
 throw problem('Unsupported connector action. Reload the general connector.','unsupported_action');
}
chrome.runtime.onMessage.addListener((message,sender,reply)=>{
 if(sender.id!==chrome.runtime.id||sender.tab||sender.url!==chrome.runtime.getURL('popup.html'))return false;
 handle(message||{}).then(value=>reply({ok:true,...value})).catch(error=>reply({ok:false,error:String(error.message).slice(0,500),error_code:error.code||'connection_failed'}));return true;
});
chrome.alarms.onAlarm.addListener(alarm=>{if(alarm.name===ALARM)heartbeat();});
async function setup(){await chrome.alarms.create(ALARM,{periodInMinutes:.5});await heartbeat();}
chrome.runtime.onInstalled.addListener(setup);chrome.runtime.onStartup.addListener(setup);
chrome.alarms.get(ALARM).then(alarm=>{if(!alarm)setup();});
