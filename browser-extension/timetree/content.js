/* Fixed, read-only DOM extraction; no page scripts, cookies or input values. */
(() => {
  const visible = e => !!e && (e.getClientRects().length > 0);
  const calendar = () => location.pathname.match(/^\/calendars\/([A-Za-z0-9_-]+)/)?.[1];
  function capture(mode) {
    const id = calendar();
    if (!id) return {ready:false, error:"Sign in and open the paired TimeTree calendar."};
    if (mode === "day") {
      const day = location.pathname.match(/\/daily\/(\d{4}-\d{2}-\d{2})$/)?.[1];
      const heading = [...document.querySelectorAll("h2")].find(visible);
      if (!day || !heading) return {ready:false};
      const expected=new Date(day+"T12:00:00").toLocaleDateString("en-US",{month:"long",day:"numeric"});
      if(heading.innerText.trim()!==expected) return {ready:false};
      const links = [...document.querySelectorAll('a[href*="/events/"]')].filter(visible).map(a=>{
        const url = new URL(a.href);
        if (url.origin !== "https://timetreeapp.com" || !url.pathname.startsWith("/calendars/"+id+"/events/")) return null;
        const label = a.innerText.trim();
        return label ? {url:url.href,label:label.slice(0,1500),day} : null;
      }).filter(Boolean);
      return {ready:true,day,heading:heading.innerText,links,empty_confirmed:/no events|nothing scheduled/i.test(heading.parentElement.parentElement.innerText)};
    }
    if (mode === "event") {
      const heading = [...document.querySelectorAll("h1")].find(visible);
      const panel = heading?.closest('[role="presentation"]');
      const dates = panel?.querySelector("h2");
      if (!heading || !panel || !dates || !visible(panel)) return {ready:false};
      // Read only event information, excluding the comment composer and
      // editable controls. innerText never includes input field values.
      const clone = panel.cloneNode(true);
      clone.querySelectorAll('input,textarea,[contenteditable],script,style').forEach(e=>e.remove());
      return {ready:true,title:heading.innerText.slice(0,500),text:panel.innerText.slice(0,6000),dates:dates.innerText};
    }
    return {ready:false};
  }
  chrome.runtime.onMessage.addListener((msg,sender,reply)=>{
    if (sender.id !== chrome.runtime.id || msg?.type !== "capture") return;
    reply(capture(msg.mode));
  });
  // A heartbeat wakes the worker while TimeTree is open; it does not read
  // page contents and cannot request arbitrary URLs or scripts.
  setInterval(()=>chrome.runtime.sendMessage({type:"heartbeat"}).catch(()=>{}),2500);
})();
