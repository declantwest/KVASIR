/* Deliberate read-only extraction in Chrome's isolated extension world. */
(() => {
'use strict';
const LIMIT=200000,NODE_LIMIT=120000;
const SKIP=new Set(['SCRIPT','STYLE','NOSCRIPT','TEMPLATE','INPUT','TEXTAREA','SELECT','OPTION','BUTTON']);
const BLOCK=new Set(['ARTICLE','SECTION','MAIN','NAV','HEADER','FOOTER','ASIDE','DIV','P','ADDRESS','FIGCAPTION','BLOCKQUOTE','PRE','DL','DT','DD']);
const compact=value=>String(value||'').replace(/[\t\r\n ]+/g,' ').trim();
function pageURL(value,base,fragment=false){
 const parsed=new URL(value,base);
 if(!['https:','http:'].includes(parsed.protocol)||!parsed.hostname||parsed.username||parsed.password)throw Error('Unsupported page: choose an ordinary HTTP or HTTPS webpage without credentials in its URL.');
 if(!fragment)parsed.hash='';return parsed.href;
}
globalThis.KVASIRExtract=function extract(mode='page'){
 if(!['page','selection'].includes(mode))throw Error('Unsupported capture mode.');
 const url=pageURL(location.href),warnings=[],failed=[];
 const coverage={scope:mode==='selection'?'selected text':'visible rendered main document',partial:true,verified_empty:false,empty:false,readable:false,captured_characters:0,available_characters:0,failed_sections:failed,excluded_frames:0,unsupported_elements:0,document_state:document.readyState||'unknown',truncated:false};let text='';
 if(mode==='selection'){
  text=String(globalThis.getSelection?globalThis.getSelection():'');
  if(!text.trim())throw Error('No selected text. Highlight the text on the page, then open the connector again.');
  coverage.readable=true;warnings.push('Only the highlighted selection was captured; the rest of the page was not checked.');
 }else if(!document.body){
  failed.push('main document body');warnings.push('The main document could not be read. This is not a verified empty page.');
 }else{
  let nodes=0,nodeLimited=false,unsupportedLinks=0;
  const hidden=node=>{
   if(node.hidden||node.getAttribute?.('aria-hidden')==='true')return true;
   const style=globalThis.getComputedStyle?globalThis.getComputedStyle(node):null;
   return style&&(style.display==='none'||style.visibility==='hidden'||style.visibility==='collapse'||style.contentVisibility==='hidden');
  };
  const children=node=>Array.from(node.childNodes||[]);
  function render(node){
   if(++nodes>NODE_LIMIT){nodeLimited=true;return '';}
   if(node.nodeType===3)return String(node.nodeValue||'');
   if(node.nodeType!==1)return '';
   const tag=String(node.tagName||'').toUpperCase();
   if(SKIP.has(tag))return '';
   try{
    if(hidden(node))return '';
    if(tag==='IFRAME'||tag==='FRAME'){coverage.excluded_frames++;return '';}
    if(['CANVAS','EMBED','OBJECT','VIDEO','AUDIO'].includes(tag)){coverage.unsupported_elements++;return '';}
    if(tag==='IMG'){coverage.unsupported_elements++;const alt=compact(node.getAttribute?.('alt'));return alt?'[Image alternative text: '+alt+']':'';}
    if(tag==='BR')return '\n';
    const inside=children(node).map(render).join('');
    if(tag==='A'){
     const label=compact(inside),href=node.getAttribute?.('href');if(!href)return label;
     try{const destination=pageURL(href,url,true);return(label||destination)+' ('+destination+')';}catch(_){unsupportedLinks++;return label;}
    }
    if(/^H[1-6]$/.test(tag))return '\n\n'+'#'.repeat(Number(tag[1]))+' '+compact(inside)+'\n\n';
    if(tag==='LI'){
     let prefix='- ';
     if(String(node.parentElement?.tagName).toUpperCase()==='OL'){
      const items=Array.from(node.parentElement.children||[]).filter(item=>String(item.tagName).toUpperCase()==='LI');
      const start=Number(node.parentElement.getAttribute?.('start'))||1;prefix=String(start+items.indexOf(node))+'. ';
     }
     return '\n'+prefix+inside.trim()+'\n';
    }
    if(tag==='TH'||tag==='TD')return compact(inside)+' | ';
    if(tag==='TR')return '\n| '+inside.replace(/ \| $/,'')+' |\n';
    if(tag==='TABLE')return '\n\n'+inside.trim()+'\n\n';
    if(tag==='UL'||tag==='OL'||BLOCK.has(tag))return '\n'+inside.trim()+'\n';
    return inside;
   }catch(_){if(failed.length<10&&!failed.includes(tag||'unknown element'))failed.push(tag||'unknown element');return '';}
  }
  text=render(document.body).replace(/[\t ]+\n/g,'\n').replace(/\n[\t ]+/g,'\n').replace(/\n{3,}/g,'\n\n').trim();
  coverage.readable=!failed.includes('BODY');coverage.nodes_checked=Math.min(nodes,NODE_LIMIT);
  if(nodeLimited){coverage.truncated=true;warnings.push('Extraction reached its page complexity limit; later page sections were not checked.');}
  if(unsupportedLinks)warnings.push(String(unsupportedLinks)+' non-HTTP links were omitted.');
  if(coverage.excluded_frames)warnings.push(String(coverage.excluded_frames)+' embedded frames were not read.');
  if(coverage.unsupported_elements)warnings.push(String(coverage.unsupported_elements)+' media or image elements were not read as text; available image alternative text may be included.');
  if(document.readyState!=='complete')warnings.push('The page was still loading; some content may be missing.');
  try{
   if(document.querySelector('input[type="password"]'))warnings.push('A sign-in form is visible. This may be a login page; protected content has not been verified.');
   if(document.querySelector('[aria-busy="true"], [data-loading="true"]'))warnings.push('The page reports content still loading; capture again after it finishes.');
  }catch(_){failed.push('page readiness checks');}
  warnings.push('Only currently rendered visible text in the main document was checked. Collapsed, unloaded, and inaccessible content may be missing.');
  if(failed.length)warnings.push('Some sections could not be read: '+failed.join(', ')+'.');
 }
 coverage.available_characters=text.length;
 if(text.length>LIMIT){text=text.slice(0,LIMIT);coverage.truncated=true;warnings.push('Capture was truncated at '+LIMIT+' characters; remaining text was not saved.');}
 if(String(document.title||'').length>1000)warnings.push('Page title was truncated at 1000 characters.');
 coverage.captured_characters=text.length;coverage.empty=text.length===0;coverage.unreadable=!coverage.readable;
 if(!text.length&&document.body)warnings.push('No readable text was captured. This does not verify that the page or account contains no information.');
 return{url,title:String(document.title||'').slice(0,1000),text,mode,captured_at:new Date().toISOString(),warnings,coverage};
};
})();
