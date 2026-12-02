"""Compact answer-source list inside the original-record panel."""
import tkinter as tk
from tkinter import ttk
from desktop_search import excerpt,display_date
from ai_data_memory.relevance import display_title,readable_text
def browser_page_link(source):
    from urllib.parse import urlsplit
    value=source.get('original_url') or source.get('source_uri') or ''
    try:
        parsed=urlsplit(value)
        if parsed.scheme not in ('http','https') or not parsed.hostname or parsed.username is not None or parsed.password is not None or any(ord(c)<32 for c in value):return None
    except (ValueError,TypeError):return None
    return value

def load_browser_source(source,database_path=None):
    from ai_data_memory.browser_capture import get_capture
    if source.get('source_kind')!='browser' or not source.get('capture_id'):raise ValueError('Saved browser capture identity is unavailable')
    original=get_capture(source['capture_id'],database_path)['source']
    for key in ('capture_id','source_id','source_version_id','chat_id','passage_id'):
        if not source.get(key) or original.get(key)!=source[key]:raise ValueError('Browser citation does not match its exact saved revision')
    return dict(original,citation_id=source.get('citation_id') or original.get('citation_id'))

def browser_card_parts(source,excerpt_chars=None):
    from urllib.parse import urlsplit
    url=source.get('original_url') or source.get('source_uri') or ''
    try:website=urlsplit(url).hostname or 'Unknown website'
    except ValueError:website='Unknown website'
    cov=source.get('coverage') or {};text=source.get('text') or ''
    captured=cov.get('captured_characters',cov.get('captured_chars',len(text)));available=cov.get('available_characters',cov.get('available_chars','unknown'))
    parts=[((source.get('title') or 'Saved browser page')+'\n','title'),('BROWSER CAPTURE · external evidence, unverified\n','heading'),('Website: '+website+'\nCaptured: '+str(source.get('captured_at') or 'unknown')+'\nProject: '+str(source.get('project_name') or source.get('project_id') or 'Unassigned')+'\nMode: '+str(source.get('mode') or 'page')+'\nRevision: '+str(source.get('source_version_id') or 'unavailable')+'\nPassage: '+str(source.get('passage_id') or 'unavailable')+'\n','meta'),('Coverage: '+str(captured)+' captured characters; '+str(available)+' available; '+('partial' if cov.get('partial') or cov.get('unreadable') else 'visible capture; complete site coverage unverified')+'\n','meta')]
    if source.get('original_unavailable'):parts.append(('Exact saved original unavailable. Showing cached text only.\n','meta'))
    warnings=list(source.get('warnings') or [])
    if cov.get('failed_sections'):warnings.append('Unread sections: '+str(cov['failed_sections']))
    if cov.get('excluded_frames'):warnings.append('Excluded frames: '+str(cov['excluded_frames']))
    for warning in dict.fromkeys(str(w) for w in warnings):parts.append(('Warning: '+warning+'\n','meta'))
    parts.append(('Original captured text (not model-generated):\n','heading'))
    body=text if excerpt_chars is None else text[:excerpt_chars]+('…' if len(text)>excerpt_chars else '')
    parts.append((body+'\n',''));parts.append(('Open original website: '+url+'\n','browser_link' if browser_page_link(source) else 'meta'))
    return parts

class AnswerSources(tk.Frame):
    def __init__(self,parent,on_open,background='#203039'):
        super().__init__(parent,bg=background)
        self.sources=[];self._on_open=on_open;self._tags=[];self._selected=None
        self.heading=tk.StringVar(master=self,value='Latest answer sources')
        tk.Label(self,textvariable=self.heading,bg=background,fg='#eda967',anchor='w',font=('Trebuchet MS',10,'bold')).pack(fill='x',pady=(0,3))
        body=tk.Frame(self,bg=background);body.pack(fill='x')
        scroll=ttk.Scrollbar(body);scroll.pack(side='right',fill='y')
        self.text=tk.Text(body,height=5,wrap='word',bg='#19272e',fg='#e3ecec',relief='flat',bd=0,highlightthickness=0,state='disabled',font=('Trebuchet MS',9),padx=7,pady=5,spacing3=3,yscrollcommand=scroll.set,takefocus=True)
        self.text.pack(side='left',fill='x',expand=True);scroll.configure(command=self.text.yview)
        self.text.tag_configure('title',foreground='#eda967',font=('Trebuchet MS',9,'bold'))
        self.text.tag_configure('meta',foreground='#a9bdc3')
        self.text.tag_configure('selected_source',background='#304c56')
        self.text.bind('<Return>',lambda e:self._keyboard_open())
        self.text.bind('<Down>',lambda e:self._step(1));self.text.bind('<Up>',lambda e:self._step(-1))
    @staticmethod
    def _key(source):
        if not source:return None
        return (source.get('passage_id'),source.get('source_version_id'),source.get('capture_id')) if source.get('source_kind')=='browser' else (source.get('passage_id'),source.get('source_version_id'))
    def set_sources(self,sources,question=''):
        previous=self._selected;self.sources=list(sources or [])
        self.heading.set('Latest answer sources · '+str(len(self.sources)))
        self.text.configure(state='normal');self.text.delete('1.0','end')
        for tag in self._tags:self.text.tag_delete(tag)
        self._tags=[]
        for index,source in enumerate(self.sources):
            tag='answer_source_'+str(index);self._tags.append(tag)
            self.text.insert('end','['+str(source.get('citation_id') or index+1)+'] '+display_title(source)+'\n',('title',tag))
            if source.get('source_kind')=='browser':
                for value,style in browser_card_parts(source,excerpt_chars=150)[1:]:
                    self.text.insert('end',value,(style,tag) if style else tag)
                self.text.insert('end','\n',tag)
            else:
                speaker={'user':'You','assistant':'Assistant'}.get(source.get('role'),'Source')
                details=[str(source.get('project_name') or 'Unassigned'),display_date(source.get('created_at') or source.get('source_updated_at')),speaker]
                if source.get('source_kind')=='web':
                    from urllib.parse import urlsplit
                    details=[urlsplit(source.get('source_uri','')).hostname or 'Internet','Retrieved '+display_date(source.get('created_at')),'External page · unverified']
                if source.get('partial_source'):details.append('Page excerpt' if source.get('source_kind')=='web' else 'Partial capture')
                if source.get('duplicate_count'):details.append(str(source['duplicate_count'])+' copies grouped')
                self.text.insert('end',' · '.join(details)+'\n',('meta',tag))
                self.text.insert('end',excerpt(readable_text(source.get('text','')),question,max_chars=150)+'\n\n',tag)
            self.text.tag_bind(tag,'<Button-1>',lambda e,index=index:self.activate(index))
            self.text.tag_bind(tag,'<Enter>',lambda e:self.text.configure(cursor='hand2'))
            self.text.tag_bind(tag,'<Leave>',lambda e:self.text.configure(cursor='arrow'))
        self.text.configure(state='disabled');self.select_source(previous)
        if self._selected is None:self.text.yview_moveto(0)
    def select_source(self,source):
        self._selected=None;self.text.tag_remove('selected_source','1.0','end')
        key=self._key(source)
        if key is None:return
        for index,item in enumerate(self.sources):
            if self._key(item)!=key:continue
            ranges=self.text.tag_ranges(self._tags[index])
            if ranges:self.text.tag_add('selected_source',ranges[0],ranges[-1]);self.text.see(ranges[0])
            self._selected=item;return
    def activate(self,index):
        if not 0<=index<len(self.sources):return 'break'
        source=self.sources[index];self.select_source(source);self._on_open(source);return 'break'
    def _keyboard_open(self):
        index=next((i for i,s in enumerate(self.sources) if self._key(s)==self._key(self._selected)),0)
        return self.activate(index)
    def _step(self,delta):
        if not self.sources:return 'break'
        index=next((i for i,s in enumerate(self.sources) if self._key(s)==self._key(self._selected)),-1)
        self.select_source(self.sources[max(0,min(len(self.sources)-1,index+delta))]);return 'break'
