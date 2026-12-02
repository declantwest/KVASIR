"""Wrapping source-result cards for KVASIR."""
import tkinter as tk
from tkinter import ttk
from desktop_search import excerpt, highlight_spans, display_date
from desktop_widgets import RoundedFrame,SURFACE
from ai_data_memory.relevance import display_title

class SearchResults(tk.Frame):
    def __init__(self,master,on_select,**kwargs):
        super().__init__(master,bg='#111b20',**kwargs)
        self.on_select=on_select
        self.nodes=[]
        self.ranges=[]
        self.selected_index=None
        self.card=RoundedFrame(self,fill=SURFACE,padding=4,radius=6,stretch=True)
        self.card.pack(fill='both',expand=True)
        self.text=tk.Text(self.card.body,bg=SURFACE,fg='#e3e8e5',wrap='word',relief='flat',font=('Trebuchet MS',11),padx=20,pady=16,highlightthickness=0,bd=0,cursor='arrow',spacing1=3,spacing3=4,takefocus=True,exportselection=False)
        scrollbar=ttk.Scrollbar(self.card.body,command=self.text.yview)
        scrollbar.pack(side='right',fill='y')
        self.text.configure(yscrollcommand=scrollbar.set)
        self.text.pack(side='left',fill='both',expand=True)
        self.text.tag_configure('title',foreground='#f0e9dc',font=('Trebuchet MS',13,'bold'),spacing1=5,spacing3=7)
        self.text.tag_configure('meta',foreground='#9dafb4',font=('Trebuchet MS',10))
        self.text.tag_configure('match',background='#6a4c2e',foreground='#fff1ce')
        self.text.tag_configure('selected',background='#2b4750')
        self.text.tag_configure('divider',foreground='#3c555d',font=('Trebuchet MS',8),spacing1=10,spacing3=14)
        self.text.tag_configure('eyebrow',foreground='#73c8bc',font=('Trebuchet MS',9,'bold'),spacing1=5,spacing3=5)
        self.text.tag_configure('hover',background='#223740')
        self.text.bind('<Motion>',self._hover)
        self.text.bind('<Leave>',lambda e:self.text.tag_remove('hover','1.0','end'))
        self.text.bind('<Button-1>',self._click)
        self.text.bind('<Up>',lambda e:self._step(-1))
        self.text.bind('<Down>',lambda e:self._step(1))
        self.text.bind('<Return>',self._activate)
        self.text.bind('<space>',self._activate)
        self.text.configure(state='disabled')

    def configure(self,cnf=None,**kwargs):
        font=kwargs.pop('font',None)
        if font is not None and hasattr(self,'text'):
            self.text.configure(font=font)
            family,size=font[:2]
            self.text.tag_configure('title',font=(family,size+1,'bold'))
            self.text.tag_configure('meta',font=(family,max(9,size-1)))
        return super().configure(cnf,**kwargs)

    def set_message(self,message):
        self.nodes=[]
        self.ranges=[]
        self.selected_index=None
        self.text.configure(state='normal')
        self.text.delete('1.0','end')
        self.text.insert('end',message,'meta')
        self.text.configure(state='disabled')

    def set_results(self,nodes,query=''):
        old_id=self.nodes[self.selected_index]['id'] if self.selected_index is not None and self.selected_index<len(self.nodes) else None
        self.nodes=list(nodes)
        self.ranges=[]
        self.selected_index=None
        self.text.configure(state='normal')
        self.text.delete('1.0','end')
        for i,node in enumerate(self.nodes):
            result=node.get('search_result',{})
            start=self.text.index('end-1c')
            kind={'chat':'CONVERSATION','knowledge':'SAVED KNOWLEDGE','project':'PROJECT'}.get(node.get('type'),'MEMORY')
            self.text.insert('end',f'{i+1:02d}  /  {kind}\n','eyebrow')
            self.text.insert('end',display_title(result if result else node)+'\n','title')
            project=result.get('project_name') or node.get('project_name') or 'Unassigned project'
            date=result.get('created_at') or result.get('source_updated_at') or node.get('created_at') or node.get('updated') or ''
            self.text.insert('end',' · '.join([project,display_date(date),result.get('role') or node.get('type','memory')])+'\n','meta')
            snippet=result.get('excerpt') or excerpt(result.get('text') or node.get('text',''),query,max_chars=280)
            snippet_start=self.text.index('end-1c')
            self.text.insert('end',snippet+'\n')
            for begin,finish in highlight_spans(snippet,query):
                self.text.tag_add('match',f'{snippet_start}+{begin}c',f'{snippet_start}+{finish}c')
            basis=result.get('retrieval_method') or result.get('match_basis')
            reason=result.get('relevance_reason') or ('Matched by '+str(basis).replace('_',' ') if basis else '')
            if reason:self.text.insert('end',reason+'\n','meta')
            if result.get('duplicate_count'):self.text.insert('end',str(result['duplicate_count'])+' repeated copies grouped\n','meta')
            end=self.text.index('end-1c')
            self.ranges.append((start,end))
            self.text.insert('end','________________________________________\n','divider')
            if node.get('id')==old_id:self.selected_index=i
        self.text.configure(state='disabled')
        self.text.yview_moveto(0)
        if self.selected_index is not None:self._mark_selected()

    def _hover(self,event):
        self.text.tag_remove('hover','1.0','end')
        position=self.text.index(f'@{event.x},{event.y}')
        for start,end in self.ranges:
            if self.text.compare(position,'>=',start) and self.text.compare(position,'<',end):
                self.text.tag_add('hover',start,end)
                self.text.tag_lower('hover')
                self.text.configure(cursor='hand2')
                return
        self.text.configure(cursor='arrow')

    def _mark_selected(self):
        self.text.tag_remove('selected','1.0','end')
        if self.selected_index is not None:
            start,end=self.ranges[self.selected_index]
            self.text.tag_add('selected',start,end)
            self.text.tag_lower('selected')
            self.text.see(start)

    def _select(self,index):
        if not 0<=index<len(self.nodes):return
        self.selected_index=index
        self._mark_selected()
        self.on_select(self.nodes[index])

    def _click(self,event):
        self.text.focus_set()
        position=self.text.index(f'@{event.x},{event.y}')
        for i,(start,end) in enumerate(self.ranges):
            if self.text.compare(position,'>=',start) and self.text.compare(position,'<',end):
                self._select(i)
                break
        return 'break'

    def _step(self,delta):
        if self.nodes:self._select(0 if self.selected_index is None else max(0,min(len(self.nodes)-1,self.selected_index+delta)))
        return 'break'

    def _activate(self,event=None):
        if self.nodes:self._select(self.selected_index if self.selected_index is not None else 0)
        return 'break'
