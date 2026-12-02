"""Small native Tk surfaces and keyboard-accessible rounded controls."""
import tkinter as tk
from tkinter import font as tkfont
BG='#0d1015';SURFACE='#191e25';EDGE='#47515e';TEXT='#f1f4f8';MUTED='#aab4c1';ACCENT='#b68aff'
def rounded(canvas,x1,y1,x2,y2,r,**kw):
    r=max(0,min(r,(x2-x1)/2,(y2-y1)/2))
    points=[x1+r,y1,x2-r,y1,x2,y1,x2,y1+r,x2,y2-r,x2,y2,x2-r,y2,x1+r,y2,x1,y2,x1,y2-r,x1,y1+r,x1,y1]
    return canvas.create_polygon(points,smooth=True,splinesteps=24,**kw)
class RoundedFrame(tk.Canvas):
    def __init__(self,parent,*,fill=SURFACE,background=BG,padding=14,radius=6,stretch=False,height=180):
        super().__init__(parent,bg=background,highlightthickness=0,bd=0,height=height)
        self.fill=fill;self.padding=padding;self.radius=radius;self.stretch=stretch;self.body=tk.Frame(self,bg=fill,bd=0)
        self._window=self.create_window(padding,padding,window=self.body,anchor='nw');self._geometry=None
        self.bind('<Configure>',self._layout);self.body.bind('<Configure>',self._content_changed)
    def _content_changed(self,event=None):
        if not self.stretch:
            height=self.body.winfo_reqheight()+2*self.padding
            if self.winfo_reqheight()!=height:self.configure(height=height)
    def _layout(self,event=None):
        w=self.winfo_width();h=self.winfo_height();p=self.padding
        if (w,h)==self._geometry:return
        self._geometry=(w,h);self.delete('surface');rounded(self,0,0,w,h,self.radius,fill=self.fill,outline=getattr(self,'border',''),width=1,tags='surface');self.tag_lower('surface')
        self.coords(self._window,p,p)
        self.itemconfigure(self._window,width=max(1,w-2*p))
        if self.stretch:self.itemconfigure(self._window,height=max(1,h-2*p))
class PillButton(tk.Canvas):
    def __init__(self,parent,*,text,command=None,primary=False,state='normal',font=('Trebuchet MS',10),background=BG):
        self.label=text;self.command=command;self.primary=primary;self._state=state;self._hover=False;self._font=tkfont.Font(font=font)
        super().__init__(parent,bg=background,highlightthickness=0,bd=0,cursor='hand2',takefocus=state!='disabled')
        self.bind('<Configure>',self._paint);self.bind('<Enter>',lambda e:self._hovering(True));self.bind('<Leave>',lambda e:self._hovering(False));self.bind('<Button-1>',lambda e:self.invoke());self.bind('<Return>',lambda e:self.invoke());self.bind('<space>',lambda e:self.invoke());self.bind('<FocusIn>',self._paint);self.bind('<FocusOut>',self._paint);self._size()
    def _size(self):
        super().configure(width=self._font.measure(self.label)+30,height=self._font.metrics('linespace')+18);self._paint()
    def _hovering(self,value):self._hover=value;self._paint()
    def _paint(self,event=None):
        w=max(self.winfo_width(),self.winfo_reqwidth());h=max(self.winfo_height(),self.winfo_reqheight());enabled=self._state!='disabled'
        accent=getattr(self,'accent',ACCENT)
        fill=(accent if self._hover else accent) if self.primary and enabled else ('#394452' if self._hover and enabled else '#252c36')
        fg=('#0b1a23' if getattr(self,'dark_text',False) else '#ffffff') if self.primary and enabled else (TEXT if enabled else '#747d74');self.delete('all');rounded(self,1,1,w-1,h-1,10,fill=fill,outline=accent if getattr(self,'outline_accent',False) or str(self.tk.call('focus'))==str(self) else ('#788494' if self._hover else '#53616f'),width=1);self.create_text(w/2,h/2,text=self.label,font=self._font,fill=fg)
    def configure(self,cnf=None,**kw):
        if cnf:kw.update(cnf)
        if 'state' in kw:self._state=kw.pop('state');super().configure(takefocus=self._state!='disabled')
        if 'text' in kw:self.label=kw.pop('text')
        if 'command' in kw:self.command=kw.pop('command')
        if 'font' in kw:self._font.configure(**tkfont.Font(font=kw.pop('font')).actual())
        result=super().configure(**kw) if kw else None
        if hasattr(self,'_font'):self._size()
        return result
    config=configure
    def cget(self,key):return self._state if key=='state' else (self.label if key=='text' else super().cget(key))
    def invoke(self):
        if self._state!='disabled' and self.command:return self.command()
def apply_theme(style):
    # Cover native labels, menus and widgets without explicit font tuples too.
    for name in ('TkDefaultFont','TkTextFont','TkMenuFont','TkHeadingFont','TkCaptionFont','TkSmallCaptionFont','TkIconFont','TkTooltipFont'):
        tkfont.nametofont(name).configure(family='Trebuchet MS')
    style.configure('.',background=BG,foreground=TEXT,bordercolor=BG,lightcolor=BG,darkcolor=BG,font=('Trebuchet MS',10))
    style.configure('TButton',padding=(12,7),background='#252c36',borderwidth=0,relief='flat',focusthickness=0,bordercolor=BG,lightcolor=BG,darkcolor=BG)
    style.map('TButton',background=[('active','#394452')],foreground=[('disabled','#6d7890')])
    style.configure('TNotebook',background=BG,borderwidth=0,tabmargins=(0,0,0,8))
    style.configure('TNotebook.Tab',padding=(21,11),background=BG,borderwidth=0,relief='flat',bordercolor=BG,lightcolor=BG,darkcolor=BG,focuscolor=BG)
    style.map('TNotebook.Tab',background=[('selected','#322543'),('active','#252c36')],foreground=[('selected',ACCENT),('!selected',MUTED)],bordercolor=[('selected',BG),('!selected',BG)],lightcolor=[('selected',BG),('!selected',BG)])
    style.configure('TCombobox',fieldbackground='#252c36',background='#252c36',foreground=TEXT,borderwidth=0,arrowcolor=MUTED,padding=5)
    style.map('TCombobox',fieldbackground=[('readonly','#252c36')],foreground=[('readonly',TEXT)])
    style.configure('Vertical.TScrollbar',background='#424e44',troughcolor=SURFACE,bordercolor=SURFACE,lightcolor=SURFACE,darkcolor=SURFACE,arrowcolor='#9aa493',relief='flat',borderwidth=0,arrowsize=10)
    style.map('Vertical.TScrollbar',background=[('active','#667264'),('!active','#424e44')],lightcolor=[('!active',SURFACE)],darkcolor=[('!active',SURFACE)])
