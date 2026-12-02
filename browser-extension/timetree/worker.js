const LOCAL = "http://127.0.0.1:43127";
let busy = false;
const pause = ms => new Promise(r=>setTimeout(r,ms));
const rootURL = value => {
  const u = new URL(value);
  const m = u.pathname.match(/^\/calendars\/([A-Za-z0-9_-]+)(?:\/|$)/);
  if(u.origin!=="https://timetreeapp.com" || !m) throw Error("Open a TimeTree shared calendar first.");
  return u.origin+"/calendars/"+m[1];
};
async function api(path,config,body) {
  const res = await fetch(LOCAL+path,{method:body?"POST":"GET",headers:{"Content-Type":"application/json","Authorization":"Bearer "+config.token,"X-KVASIR-Extension":chrome.runtime.id},body:body?JSON.stringify(body):undefined,cache:"no-store",signal:AbortSignal.timeout(10000)});
  const data = await res.json();
  if(!res.ok) throw Error(data.error || "KVASIR bridge rejected this browser.");
  return data;
}
async function read(tabId,url,mode) {
  await chrome.tabs.update(tabId,{url});
  let last = null;
  for(let i=0;i<40;i++){
    await pause(350);
    const tab = await chrome.tabs.get(tabId);
    if(tab.url?.startsWith("https://timetreeapp.com/") && rootURL(tab.url) !== rootURL(url)) throw Error("TimeTree redirected to another calendar. Reopen the paired calendar and retry.");
    if(tab.status!=="complete" || tab.url!==url) continue;
    try{
      const value = await chrome.tabs.sendMessage(tabId,{type:"capture",mode});
      if(value?.ready) {
        const key=JSON.stringify(value);
        if(last===key && i>=4) return value;
        last=key;
      }
    }catch(e){last=null;}
  }
  throw Error("TimeTree page could not be read reliably. Sign in, use English for this reader, and retry.");
}
async function execute(job,config) {
  if(job.calendar_url!==config.calendar_url || rootURL(job.calendar_url)!==job.calendar_url) throw Error("Calendar pairing mismatch.");
  if(!Array.isArray(job.days) || job.days.length<1 || job.days.length>14 || job.days.some(d=>!/^\d{4}-\d{2}-\d{2}$/.test(d))) throw Error("Invalid report dates.");
  const tabs = await chrome.tabs.query({url:"https://timetreeapp.com/calendars/*"});
  if(!tabs.some(t=>rootURL(t.url)===config.calendar_url)) throw Error("Keep the paired TimeTree calendar open in Chrome.");
  // The reader uses its own tab, preserving the user's open calendar.
  const reader = await chrome.tabs.create({url:config.calendar_url,active:false});
  const events=[], warnings=[], days=[], seen=new Set();
  try {
    for(const day of job.days){
      const value=await read(reader.id,config.calendar_url+"/daily/"+day,"day");
      if(value.day!==day) throw Error("TimeTree returned the wrong day.");
      days.push(day);
      if(!value.links.length && !value.empty_confirmed) warnings.push("No event links rendered for "+day+"; an empty calendar day was not independently confirmed.");
      const live=await api("/api/status",config);if(live.active_job!==job.id)throw Error("KVASIR stopped this report.");
      for(const link of value.links){
        const u = new URL(link.url);
        if(rootURL(u.href)!==config.calendar_url || !/\/events\/[A-Za-z0-9_-]+$/.test(u.pathname)) throw Error("Unexpected event link.");
        // A date URL preserves recurring occurrences when returning later.
        if(!u.searchParams.has("date")) u.searchParams.set("date",day);
        const key=day+"|"+u.href;
        if(seen.has(key)) continue;
        seen.add(key);
        if(events.length>=Math.min(job.max_events,80)){warnings.push("Event limit reached; additional events were omitted.");continue;}
        events.push({day,url:u.href,title:link.label.split("\n").at(-1),text:link.label,detail:false});
      }
    }
    // Gather only event details for links actually observed on day pages.
    for(const event of events) {
      try {
        const value=await read(reader.id,event.url,"event");
        const dateText=value.dates.split("\n")[0];
        const start=new Date(dateText);
        const parsed=[start.getFullYear(),String(start.getMonth()+1).padStart(2,"0"),String(start.getDate()).padStart(2,"0")].join("-");
        if(value.title!==event.title || parsed!==event.day) throw Error("Event details did not match the observed day listing.");
        event.title=value.title;
        event.text="Calendar date: "+event.day+"\nDay listing: "+event.text+"\nEvent details:\n"+value.text;
        event.detail=true;
      }catch(e){warnings.push("Details unavailable for "+event.title+"; using the day's visible listing.");}
      // Keep a short authenticated request active during long browser jobs.
      const live=await api("/api/status",config);if(live.active_job!==job.id)throw Error("KVASIR stopped this report.");
    }
    return {id:job.id,days,events,warnings:[...new Set(warnings)].slice(0,30)};
  } finally { await chrome.tabs.remove(reader.id).catch(()=>{}); }
}
async function poll() {
  if(busy) return;
  busy=true;
  try {
    const config=await chrome.storage.local.get(["token","calendar_url"]);
    if(!config.token) return;
    const {job}=await api("/api/job",config);
    if(!job) return;
    let result;
    try { result=await execute(job,config); }
    catch(e){ result={id:job.id,error:String(e.message).slice(0,400)}; }
    await api("/api/result",config,result);
    await chrome.storage.local.set({last_result:result.error || "Calendar snapshot sent to KVASIR."});
  }catch(e){ /* A closed KVASIR app is a normal idle state. */ }
  finally {busy=false;}
}
chrome.runtime.onMessage.addListener((msg,sender,reply)=>{
  if(sender.id!==chrome.runtime.id) return;
  if(msg?.type==="heartbeat" && sender.tab?.url?.startsWith("https://timetreeapp.com/")) {poll();reply({ok:true});}
  if(msg?.type==="poll" && !sender.tab) {poll();reply({ok:true});}
});
chrome.alarms.onAlarm.addListener(alarm=>{if(alarm.name==="kvasir")poll();});
chrome.runtime.onInstalled.addListener(()=>chrome.alarms.create("kvasir",{periodInMinutes:0.5}));
chrome.runtime.onStartup.addListener(()=>chrome.alarms.create("kvasir",{periodInMinutes:0.5}));
