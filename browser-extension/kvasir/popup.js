/* Popup actions never run page instructions or automatically capture content. */
(function(root){
'use strict';
function pageURL(value){const u=new URL(value);if(!['http:','https:'].includes(u.protocol)||u.username||u.password)throw Error('This page cannot be captured. Open an ordinary HTTP or HTTPS page, then invoke the connector again.');u.hash='';return u.href;}
async function bounded(promise,milliseconds=10000){let timer;try{return await Promise.race([promise,new Promise((_,reject)=>{timer=setTimeout(()=>reject(Error('Page read timed out. Wait for the page to load, reopen the connector, and retry.')),milliseconds);})]);}finally{clearTimeout(timer);}}
function createController(api,render=()=>{},send=null,uuid=null){
 send=send||((message)=>api.runtime.sendMessage(message).then(value=>{if(!value||!value.ok)throw Object.assign(Error(value?.error||'KVASIR did not respond. Open its Browser panel and retry.'),{code:value?.error_code});return value;}));uuid=uuid||(()=>root.crypto.randomUUID());
 const state={tab:null,busy:false,saving:false,draft:null,frozen:null,ask:false,projects:[],connection:'Checking connection…',status:'Choose an action to preview this page.',warnings:[],saved:null,command:''};let generation=0;let connectionBusy=false;const show=()=>render(state);
 function renderConnection(result){
  state.stages=result.stages||{};state.components=result;state.connectionBusy=false;
  state.projects=result.projects||[];state.projectsLoaded=!!result.projects_loaded;
  state.connection=result.connected?(result.projects_loaded?'Connected; projects loaded.':'Connected; projects unavailable. Retry Reconnect without changing the code.'):(result.error||'Not paired. Copy a KV2 code from KVASIR Browser.');
  show();return state;
 }
 async function reconnect(){
  if(connectionBusy)return;connectionBusy=true;state.connectionBusy=true;state.connection='Checking connection stages...';show();
  try{return renderConnection(await send({type:'connect'}));}
  catch(error){state.connection=error.message;state.connectionBusy=false;show();}
  finally{connectionBusy=false;}
 }
 async function init(){
  try{const tabs=await api.tabs.query({active:true,currentWindow:true});state.tab=tabs[0]||null;if(!state.tab)throw Error('No active Chrome tab was found.');}catch(error){state.status=error.message;}
  show();await reconnect();return state;
 }
 async function pair(code){
  if(connectionBusy)return;connectionBusy=true;state.connectionBusy=true;state.connection='Pairing: checking each stage...';show();
  try{return renderConnection(await send({type:'pair',code}));}
  catch(error){state.connection=error.message;state.connectionBusy=false;show();}
  finally{connectionBusy=false;}
 }
 async function reset(){
  if(connectionBusy)return;connectionBusy=true;state.connectionBusy=true;show();
  try{const result=await send({type:'reset'});state.stages={};state.projects=[];state.connection=result.message||'Pairing reset. Saved memory and captures remain.';state.components={};}
  catch(error){state.connection='Reset did not complete: '+error.message;}
  finally{connectionBusy=false;state.connectionBusy=false;show();}
 }
 async function preview(mode='page',ask=false){
  if(state.saving)return;const token=++generation;state.busy=true;state.draft=null;state.frozen=null;state.saved=null;state.command='';state.ask=ask;state.warnings=[];state.status='Reading selected tab for preview…';show();
  try{
   if(!state.tab)throw Error('No active tab. Reopen the connector on the page you want to read.');
   const tab=await api.tabs.get(state.tab.id);const expected=pageURL(state.tab.url);
   if(pageURL(tab.url)!==expected)throw Error('The selected page changed. Reopen the connector to select it again.');
   const injected=await bounded(api.scripting.executeScript({target:{tabId:tab.id},files:['extractor.js'],world:'ISOLATED'}));const documentId=injected[0]?.documentId;
   const target=documentId?{tabId:tab.id,documentIds:[documentId]}:{tabId:tab.id};
   const results=await bounded(api.scripting.executeScript({target,world:'ISOLATED',func:(captureMode)=>globalThis.KVASIRExtract(captureMode),args:[mode]}));
   if(token!==generation)return;
   const result=results[0]?.result;const current=await api.tabs.get(tab.id);if(token!==generation)return;
   if(pageURL(current.url)!==expected||!result||pageURL(result.url)!==expected||documentId&&results[0].documentId!==documentId)throw Error('The page changed while reading. Reopen the connector and retry.');
   if(typeof result.text!=='string'||!result.text.trim())throw Error('No readable text was found. If this is a login page, sign in yourself; otherwise select text or wait for content to load.');
   if(result.text.length>200000)throw Error('The page reader exceeded its text limit. Select a smaller passage.');
   state.draft=JSON.parse(JSON.stringify({...result,mode,capture_id:uuid()}));state.warnings=Array.isArray(result.warnings)?result.warnings:[];state.status='Preview ready. Review the original text and project before saving.';
  }catch(error){if(token===generation)state.status=error.message+' If Chrome denied access, reopen the connector on the page and try again.';}
  finally{if(token===generation){state.busy=false;show();}}
 }
 function cancel(){
  if(state.saving){state.status='The save request was already sent. Cancellation cannot undo a saved capture. Wait for confirmation, or retry the same request if it times out.';show();return;}
  if(state.saved){state.draft=null;state.status='Preview closed. The saved capture remains in KVASIR.';show();return;}
  generation++;state.busy=false;state.draft=null;state.frozen=null;state.status='Preview cancelled. Nothing was sent to KVASIR.';state.warnings=[];show();
 }
 async function save(projectId,question){
  if(state.busy||state.saving||!state.draft)return;
  if(state.frozen&&state.frozen.project_id!==(projectId||null)){state.status='This save was already attempted for another project. Read the page again before changing its project.';show();return;}
  state.frozen=state.frozen||JSON.parse(JSON.stringify({...state.draft,project_id:projectId||null}));state.saving=true;state.status='Saving original text to local KVASIR…';show();
  try{const result=await send({type:'capture',payload:state.frozen});state.saved=result;state.warnings=result.warnings||state.warnings;state.status='Saved '+(result.captured_at||state.draft.captured_at)+'. Citation revision: '+(result.source?.source_version_id||'available in KVASIR')+'.';
   if(state.ask)state.command='/browser ask '+result.capture_id+' '+(String(question||'Summarize this page.').trim().slice(0,900));
  }catch(error){state.status=error.message+' The save may have completed. Retry this same preview to avoid duplicate imports.';}finally{state.saving=false;show();}
 }
 return {state,init,pair,reconnect,reset,preview,cancel,save};
}
root.KVASIRPopup={pageURL,createController};
function boot(){
 const ids=['code','pair','reconnect','resetPairing','components','stages','connection','title','url','project','read','selection','ask','preview','original','coverage','questionLabel','question','save','cancel','status','warnings','commandPanel','command','copy'];const el=Object.fromEntries(ids.map(id=>[id,document.getElementById(id)]));
 const controller=createController(root.chrome,state=>{
  el.connection.textContent=state.connection;
  const parts=state.components||{};el.components.textContent='KVASIR Browser Connector '+(parts.extension_version||chrome.runtime.getManifest().version)+' | App '+(parts.app_version||'not verified')+' | Protocol '+(parts.protocol_version||'not verified')+' | Instance '+(parts.instance_id||'not verified');
  const names={find_kvasir:'1. Find KVASIR',accept_code:'2. Accept code',save_credentials:'3. Save Chrome credentials',check_connection:'4. Check connection',load_projects:'5. Load projects'};
  el.stages.textContent=Object.entries(names).map(([key,name])=>{const item=(state.stages||{})[key]||{state:'pending'};return name+': '+item.state+(item.message?' - '+item.message:'')+(item.code?' ['+item.code+']':'');}).join('\n');
  el.reconnect.disabled=!!state.connectionBusy;el.resetPairing.disabled=!!state.connectionBusy;el.title.textContent=state.tab?.title||'Selected Chrome tab';el.url.textContent=state.tab?.url||'';const selected=state.frozen?.project_id||el.project.value;
  el.project.replaceChildren();const option=document.createElement('option');option.value='';option.textContent='Unassigned';el.project.append(option);
  for(const project of state.projects){const item=document.createElement('option');item.value=project.id;item.textContent=project.name;el.project.append(item);}
  el.project.value=selected||'';el.project.disabled=state.busy||state.saving||!!state.frozen;el.preview.hidden=!state.draft;el.original.value=state.draft?.text||'';el.coverage.textContent=state.draft?'Capture coverage: '+JSON.stringify(state.draft.coverage||{}):'';el.questionLabel.hidden=!state.ask;el.save.disabled=!state.draft||state.busy||state.saving||!!state.saved;el.save.textContent=state.saving?'Saving…':'Save to KVASIR';
  for(const id of ['read','selection','ask','pair'])el[id].disabled=state.busy||state.saving||!!state.connectionBusy;
  el.cancel.disabled=!state.busy&&(!state.draft||!!state.saved);el.status.textContent=state.status;el.warnings.textContent=state.warnings.map(value=>'• '+String(value)).join('\n');el.commandPanel.hidden=!state.command;el.command.value=state.command;
 });
 el.pair.addEventListener('click',()=>controller.pair(el.code.value));el.reconnect.addEventListener('click',()=>controller.reconnect());el.resetPairing.addEventListener('click',()=>{if(confirm('Reset only browser pairing? Saved memory and captures will remain.'))controller.reset();});el.read.addEventListener('click',()=>controller.preview('page'));el.selection.addEventListener('click',()=>controller.preview('selection'));el.ask.addEventListener('click',()=>controller.preview('page',true));el.save.addEventListener('click',()=>controller.save(el.project.value,el.question.value));el.cancel.addEventListener('click',()=>controller.cancel());
 el.copy.addEventListener('click',async()=>{try{await navigator.clipboard.writeText(el.command.value);el.status.textContent='Request copied. Paste it into KVASIR.';}catch(_){el.command.focus();el.command.select();el.status.textContent='Select and copy the request, then paste it into KVASIR.';}});controller.init();
}
if(typeof document!=='undefined')document.addEventListener('DOMContentLoaded',boot);
})(globalThis);
