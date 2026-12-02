const status=document.getElementById("status");
const calendarInput=document.getElementById("calendar");
function calendarRoot(value){
  let u;
  try{u=new URL(value);}catch(e){throw Error("Paste the full TimeTree calendar address from Chrome's address bar.");}
  const match=u.pathname.match(/^\/calendars\/([A-Za-z0-9_-]+)(?:\/|$)/);
  if(u.origin!=="https://timetreeapp.com" || !match)throw Error("Use a shared calendar address beginning https://timetreeapp.com/calendars/.");
  return u.origin+"/calendars/"+match[1];
}
async function findCalendars(){
  // Search all windows in this Chrome profile, not the popup's last-focused window.
  const tabs=await chrome.tabs.query({url:"https://timetreeapp.com/calendars/*"});
  const roots=[];
  for(const tab of tabs){
    try{const root=calendarRoot(tab.url);if(!roots.includes(root))roots.push(root);}catch(e){}
  }
  return roots;
}
async function show(){
  const cfg=await chrome.storage.local.get(["token","calendar_url","last_result"]);
  status.textContent=cfg.token?"Paired calendar:\n"+cfg.calendar_url+"\n"+(cfg.last_result||"Ready for a KVASIR report request."):"Not paired.";
  return cfg;
}
async function initialize(){
  try{
    const cfg=await show();
    if(cfg.calendar_url){calendarInput.value=cfg.calendar_url;return;}
    const roots=await findCalendars();
    if(roots.length===1)calendarInput.value=roots[0];
    else status.textContent+="\n"+(roots.length>1?"Multiple calendars found. Paste the address of the one you want to pair.":"Calendar tab not detected. Paste its full address below. Keep it open in the same Chrome profile as this extension.");
  }catch(e){status.textContent="Paste your TimeTree calendar address below, then pair. "+e.message;}
}
document.getElementById("pair").addEventListener("click",async()=>{
  try{
    let address=calendarInput.value.trim();
    if(!address){
      const roots=await findCalendars();
      if(roots.length!==1)throw Error("Paste your TimeTree calendar address into the Calendar URL box, then click Pair calendar.");
      address=roots[0];
    }
    const calendar_url=calendarRoot(address);
    const code=document.getElementById("code").value.trim();
    if(!code)throw Error("Generate a fresh code in KVASIR → Browser, then paste it into Five-minute pairing code.");
    if(!confirm("Pair this calendar with local KVASIR?\n"+calendar_url+"\nReports may include events added by other members."))return;
    const res=await fetch("http://127.0.0.1:43127/api/pair",{method:"POST",headers:{"Content-Type":"application/json"},body:JSON.stringify({code,extension_id:chrome.runtime.id,calendar_url}),signal:AbortSignal.timeout(10000)});
    const data=await res.json();if(!res.ok)throw Error(data.error||"Pairing failed.");
    await chrome.storage.local.set(data);document.getElementById("code").value="";calendarInput.value=calendar_url;
    await show();chrome.runtime.sendMessage({type:"poll"});
  }catch(e){status.textContent=e.message;}
});
document.getElementById("check").addEventListener("click",async()=>{
  try{
    const config=await chrome.storage.local.get(["token","calendar_url"]);
    const res=await fetch("http://127.0.0.1:43127/api/status",{headers:{"Authorization":"Bearer "+config.token,"X-KVASIR-Extension":chrome.runtime.id},signal:AbortSignal.timeout(5000)});
    if(!res.ok)throw Error("Open KVASIR's Browser panel and pair this extension.");
    const value=await res.json();status.textContent="Connected to local KVASIR.\n"+value.calendar_url;
    chrome.runtime.sendMessage({type:"poll"});
  }catch(e){status.textContent=e.message;}
});
initialize();
