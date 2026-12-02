const fs=require("node:fs"), vm=require("node:vm"), test=require("node:test"), assert=require("node:assert/strict"), path=require("node:path");
const folder=path.join(__dirname,"../browser-extension/timetree");
const ID="a".repeat(32), cal="https://timetreeapp.com/calendars/fixture";
function content({heading="November 9",links=[]}={}){
  let listener;
  const doc={querySelectorAll(selector){
    if(selector==="h2")return [{innerText:heading,getClientRects:()=>[{}],parentElement:{parentElement:{innerText:heading}}}];
    if(selector==='a[href*="/events/"]')return links.map(x=>({href:x.url,innerText:x.text,getClientRects:()=>[{}]}));
    return [];
  }};
  const ctx=vm.createContext({document:doc,location:new URL(cal+"/daily/2026-11-09"),URL,Date,setInterval:()=>0,chrome:{runtime:{id:ID,onMessage:{addListener:fn=>listener=fn},sendMessage:async()=>{}}}});
  vm.runInContext(fs.readFileSync(path.join(folder,"content.js"),"utf8"),ctx);
  return (msg,sender=ID)=>{let result;listener(msg,{id:sender},x=>result=x);return result;};
}
test("reader returns only visible event links in the current calendar",()=>{
  const read=content({links:[{url:cal+"/events/e1",text:"2:30 PM\nLecture"},{url:"https://evil.test/events/x",text:"not allowed"},{url:"https://timetreeapp.com/calendars/other/events/e1",text:"different calendar"}]});
  const value=read({type:"capture",mode:"day"});
  assert.equal(value.links.length,1);assert.equal(value.links[0].day,"2026-11-09");
});
test("wrong day heading does not produce a misleading empty day",()=>{
  assert.equal(content({heading:"November 10"})({type:"capture",mode:"day"}).ready,false);
});
test("external messages and arbitrary commands are ignored",()=>{
  const read=content();
  assert.equal(read({type:"capture",mode:"day"},"b".repeat(32)),undefined);
  assert.equal(read({type:"eval",code:"document.cookie"}),undefined);
});
function worker({evilLink=false}={}){
  let current=cal;const actions=[];
  const job={id:"job1",calendar_url:cal,days:["2026-11-09"],max_events:80};
  const chrome={runtime:{id:ID,onMessage:{addListener(){}},onInstalled:{addListener(){}},onStartup:{addListener(){}}},alarms:{onAlarm:{addListener(){}},create:async()=>{}},storage:{local:{get:async()=>({token:"fixture",calendar_url:cal}),set:async()=>{}}},tabs:{
    query:async()=>[{id:1,url:cal}],
    create:async value=>{actions.push(["create",value]);return{id:2,url:value.url};},
    update:async(id,value)=>{current=value.url;actions.push(["navigate",current]);},
    get:async()=>({url:current,status:"complete"}),
    remove:async id=>actions.push(["remove",id]),
    sendMessage:async(id,msg)=>{
      if(msg.mode==="day")return{ready:true,day:"2026-11-09",links:[{url:evilLink?"https://evil.test/events/e1":cal+"/events/e1",label:"2:30 PM\n3:30 PM\nLecture",day:"2026-11-09"}]};
      return{ready:true,title:"Lecture",dates:"Mon, Nov 9 2026\n2:30PM\nMon, Nov 9 2026\n3:30PM",text:"Event details\nLecture\n2:30 PM 3:30 PM"};
    }
  }};
  const ctx=vm.createContext({chrome,URL,Date,JSON,Error,Set,Promise,AbortSignal,setTimeout:fn=>{fn();return 0;},fetch:async(url,opts)=>{assert.ok(url.startsWith("http://127.0.0.1:43127/"));return{ok:true,json:async()=>({active_job:"job1"})};}});
  vm.runInContext(fs.readFileSync(path.join(folder,"worker.js"),"utf8"),ctx);
  return {ctx,actions,job};
}
test("worker follows rendered calendar links using a separate tab",async()=>{
  const {ctx,actions,job}=worker();
  const result=await ctx.execute(job,{token:"fixture",calendar_url:cal});
  assert.equal(result.events.length,1);assert.equal(result.events[0].detail,true);
  assert.ok(result.events[0].url.includes("date=2026-11-09"));
  assert.equal(actions.at(-1)[0],"remove");
  assert.ok(actions.filter(a=>a[0]==="navigate").every(a=>a[1].startsWith(cal+"/")));
});
test("off-calendar event link is refused and the temporary reader closes",async()=>{
  const {ctx,actions,job}=worker({evilLink:true});
  await assert.rejects(ctx.execute(job,{token:"fixture",calendar_url:cal}));
  assert.equal(actions.at(-1)[0],"remove");
});
test("manifest and scripts do not request cookie, debugger or all-sites access",()=>{
  const manifest=JSON.parse(fs.readFileSync(path.join(folder,"manifest.json")));
  assert.deepEqual(manifest.permissions,["storage","alarms"]);
  assert.equal(manifest.content_scripts[0].world,"ISOLATED");
  assert.ok(!JSON.stringify(manifest).includes("<all_urls>"));
  for(const file of ["content.js","worker.js","popup.js"]){
    const text=fs.readFileSync(path.join(folder,file),"utf8");
    assert.ok(!text.includes("document.cookie"));
    assert.ok(!text.includes("chrome.debugger"));
    assert.ok(!text.includes("chrome.scripting"));
  }
});

function popup({tabs=[],address="",code="fixture-code"}={}){
  const elements={};const calls=[];const queries=[];let stored={};
  for(const key of ["status","calendar","code","pair","check"])elements[key]={value:"",textContent:"",addEventListener:(type,fn)=>elements[key].click=fn};
  elements.calendar.value=address;elements.code.value=code;
  const ctx=vm.createContext({document:{getElementById:id=>elements[id]},URL,Error,AbortSignal,confirm:()=>true,
    chrome:{runtime:{id:ID,sendMessage:()=>{}},storage:{local:{get:async()=>stored,set:async value=>stored={...stored,...value}}},tabs:{query:async options=>{queries.push(options);return tabs;}}},
    fetch:async(url,options)=>{calls.push({url,options});const body=JSON.parse(options.body);return{ok:true,json:async()=>({token:"fixture-token",calendar_url:body.calendar_url})};}
  });
  vm.runInContext(fs.readFileSync(path.join(folder,"popup.js"),"utf8"),ctx);
  return{ctx,elements,calls,queries};
}
test("pairing discovers TimeTree across Chrome windows",async()=>{
  const p=popup({tabs:[{url:cal+"/daily/2026-11-09"}]});
  await p.ctx.initialize();assert.equal(p.elements.calendar.value,cal);
  assert.ok(p.queries.every(q=>!("lastFocusedWindow" in q)));
  await p.elements.pair.click();assert.equal(p.calls.length,1);
});
test("manual calendar URL pairs even when no tabs are detected",async()=>{
  const p=popup();await p.ctx.initialize();p.elements.calendar.value=cal;
  await p.elements.pair.click();
  assert.equal(p.calls.length,1);
  assert.equal(JSON.parse(p.calls[0].options.body).calendar_url,cal);
  assert.ok(p.elements.status.textContent.includes("Paired calendar"));
});
test("pairing refuses another website before sending the code",async()=>{
  const p=popup();await p.ctx.initialize();p.elements.calendar.value="https://evil.test/calendars/a";
  await p.elements.pair.click();assert.equal(p.calls.length,0);
  assert.ok(p.elements.status.textContent.includes("shared calendar address"));
});
test("multiple calendar tabs require an explicit calendar choice",async()=>{
  const p=popup({tabs:[{url:cal},{url:"https://timetreeapp.com/calendars/other"}]});
  await p.ctx.initialize();await p.elements.pair.click();
  assert.equal(p.calls.length,0);assert.ok(p.elements.status.textContent.includes("Calendar URL"));
});
