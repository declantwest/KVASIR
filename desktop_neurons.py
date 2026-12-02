"""Biological memory tissue: real source cells, decorative dendrites, recorded links."""
import colorsys
import json
import hashlib
import math
import random
import time
import tkinter as tk
from tkinter import font as tkfont
from desktop_widgets import BG, TEXT, MUTED, rounded
from collections import defaultdict, OrderedDict
from PIL import Image, ImageDraw, ImageFilter, ImageTk


def topic_color(identity):
    hue=int.from_bytes(hashlib.sha256(str(identity).encode()).digest()[:3],'big')/16777216
    return '#%02x%02x%02x'%tuple(round(v*255) for v in colorsys.hsv_to_rgb(hue,.48,.96))

def _unit(identity,index):
    return hashlib.sha256((str(identity)+':'+str(index)).encode()).digest()[0]/255

def _visual_key(node):
    uri=node.get('source_uri') or node.get('project') or node['id']
    if node.get('derived_memory'):
        kind=str(node.get('kind') or node.get('title','').split(' · ',1)[0])
        return str(uri)+'|'+kind+'|'+str(node.get('authority',''))+'|'+str(node.get('text',''))
    return str(uri)+'|'+str(node.get('type',''))

def _rgb(color):return tuple(int(color[i:i+2],16) for i in (1,3,5))
def _mix(color,amount):
    c=_rgb(color);b=_rgb(BG)
    return '#%02x%02x%02x'%tuple(round(a*amount+z*(1-amount)) for a,z in zip(c,b))

def neuron_scene(nodes,edges,project_id=None,sources=(),limit=40):
    """Select only existing records. Anatomy is a rendering style, never new evidence."""
    if type(limit) is not int or limit<1:raise ValueError('limit must be positive')
    visible=[dict(n) for n in nodes if not project_id or n.get('project')==project_id]
    projects={n['project']:n for n in nodes if n.get('type')=='project'}
    active_uris={s.get('source_uri') for s in sources if s.get('source_uri')}
    visible.sort(key=lambda n:str(n.get('updated','')),reverse=True)
    visible.sort(key=lambda n:(n.get('source_uri') not in active_uris,n.get('type')!='project'))
    hubs=[];seen=set()
    for n in visible:
        if n.get('type')!=('chat' if project_id else 'project'):continue
        topic=n.get('source_uri') or n['id']
        if topic in seen:continue
        seen.add(topic);hubs.append(n)
        if len(hubs)>=min(8,limit):break
    if not hubs:hubs=visible[:min(8,limit)]
    hub_ids={n['id'] for n in hubs}
    chosen=hubs+[n for n in visible if n['id'] not in hub_ids][:max(0,limit-len(hubs))]
    centers=[(.18,.23),(.48,.17),(.80,.24),(.24,.62),(.59,.50),(.82,.76),(.12,.88),(.51,.88)]
    grouped=defaultdict(list)
    for i,n in enumerate(chosen):
        if n['id'] in hub_ids:group=next(j for j,h in enumerate(hubs) if h['id']==n['id'])
        elif not project_id:group=next((j for j,h in enumerate(hubs) if h.get('project')==n.get('project')),int(_unit(_visual_key(n),22)*len(hubs))%max(1,len(hubs)))
        else:group=next((j for j,h in enumerate(hubs) if n.get('source_uri') and h.get('source_uri')==n.get('source_uri')),int(_unit(_visual_key(n),22)*len(hubs))%max(1,len(hubs)))
        grouped[group].append(n)
    result=[]
    for group,members in grouped.items():
        cx,cy=centers[group%len(centers)]
        for n in members:
            hub=n['id'] in hub_ids;seed=_visual_key(n);angle=_unit(seed,0)*math.tau
            distance=0 if hub else .07+_unit(seed,1)*.105
            n.update(visual_key=seed,nx=max(.045,min(.955,cx+math.cos(angle)*distance)),ny=max(.04,min(.96,cy+math.sin(angle)*distance)),
                     color=topic_color(n.get('project')) if not project_id else topic_color(n.get('source_uri') or n['id']),
                     hub=hub,active=n.get('source_uri') in active_uris,
                     topic_title=projects.get(n.get('project'),{}).get('title','Unassigned') if not project_id else n.get('title','Topic'))
            result.append(n)
    ids={n['id'] for n in result}
    links=[dict(e) for e in edges if e.get('source') in ids and e.get('target') in ids]
    return dict(nodes=result,edges=links,topics=hubs,total=len(visible),shown=len(result))

def cell_morphology(identity,x,y,radius,detail=True):
    """Deterministic decorative arbor geometry attached to one actual source soma."""
    rng=random.Random(int.from_bytes(hashlib.sha256(str(identity).encode()).digest()[:8],'big'))
    branches=[];spines=[];tips=[]
    def branch(px,py,angle,length,width,depth):
        points=[(px,py)];a=angle
        for step in range(5):
            a+=rng.uniform(-.22,.22)
            px+=math.cos(a)*length/5;py+=math.sin(a)*length/5;points.append((px,py))
        branches.append((points,width))
        if depth<=1:
            for j in (2,4):
                sx,sy=points[j];sign=-1 if j==2 else 1
                spine_angle=a+sign*rng.uniform(.85,1.3);reach=rng.uniform(1.6,3.3)
                spines.append(((sx,sy),(sx+math.cos(spine_angle)*reach,sy+math.sin(spine_angle)*reach)))
        if depth:
            for delta in (-rng.uniform(.38,.70),rng.uniform(.32,.68)):
                branch(px,py,a+delta,length*rng.uniform(.52,.69),width*.63,depth-1)
        else:tips.append((px,py))
    arms=6 if detail else 4
    phase=rng.random()*math.tau
    for i in range(arms):
        angle=phase+i*math.tau/arms+rng.uniform(-.17,.17)
        branch(x+math.cos(angle)*radius*.55,y+math.sin(angle)*radius*.55,angle,
               radius*rng.uniform(2.3,3.2),max(.6,radius*.31),3 if detail else 1)
    soma=[]
    for i in range(18):
        angle=i*math.tau/18
        r=radius*rng.uniform(.75,1.22)
        soma.append((x+math.cos(angle)*r,y+math.sin(angle)*r*.82))
    return dict(branches=branches,spines=spines,tips=tips,soma=soma)

def _bezier(a,b,c,d,t):
    u=1-t
    return (u*u*u*a[0]+3*u*u*t*b[0]+3*u*t*t*c[0]+t*t*t*d[0],
            u*u*u*a[1]+3*u*u*t*b[1]+3*u*t*t*c[1]+t*t*t*d[1])

def render_neural_tissue(scene,size,viewport=None):
    """Supersampled static tissue. Only explicit scene edges become axons."""
    w,h=map(int,size);ss=2
    image=Image.new('RGBA',(w*ss,h*ss),BG)
    ink=Image.new('RGBA',image.size);glow=Image.new('RGBA',image.size)
    draw=ImageDraw.Draw(ink);light=ImageDraw.Draw(glow)
    def xy(points):return [(round(x*ss),round(y*ss)) for x,y in points]
    def line(points,color,width):draw.line(xy(points),fill=color,width=max(1,round(width*ss)),joint='curve')
    def ellipse(box,color):draw.ellipse(tuple(round(v*ss) for v in box),fill=color)
    positions={};radii={};curves=[];segment_count=0
    top,bottom=viewport if viewport is not None else (69,max(99,h-80))
    usable=max(30,bottom-top)
    for n in scene['nodes']:
        positions[n['id']]=(22+n['nx']*(w-44),top+n['ny']*usable)
        radii[n['id']]=max(3.1,min(7.6,min(w/65,usable/28)))*(1.12 if n['hub'] else .46+_unit(n.get('visual_key',n['id']),6)*.23)
    lookup={n['id']:n for n in scene['nodes']}
    # Curved, varicose axons follow stored links; no decorative cross-cell links.
    for index,(e,traversed) in enumerate([(e,False) for e in scene['edges'][:100]]+[(e,True) for e in scene.get('activation_edges',[])[:24]]):
        a=positions[e['source']];d=positions[e['target']];dx=d[0]-a[0];dy=d[1]-a[1]
        length=max(1,math.hypot(dx,dy));bend=(_unit(lookup[e['source']].get('visual_key',e['source'])+'|'+lookup[e['target']].get('visual_key',e['target']),3)-.5)*min(100,length*.65)
        b=(a[0]+dx*.34-dy/length*bend,a[1]+dy*.25+dx/length*bend)
        c=(a[0]+dx*.68+dy/length*bend*.5,a[1]+dy*.72-dx/length*bend*.5)
        points=[_bezier(a,b,c,d,t/35) for t in range(36)]
        n=lookup[e['source']];active=n['active'] or lookup[e['target']]['active'];rgb=_rgb(n['color'])
        opacity=200 if traversed else 105 if active else 36
        line(points,(*rgb,opacity),.75 if active else .55)
        # Short sheaths and bouton swellings distinguish an axon from a graph edge.
        for j in range(4,32,5):
            line(points[j:j+3],(*rgb,min(150,opacity+28)),1.35)
            px,py=points[j];ellipse((px-.9,py-.9,px+.9,py+.9),(*rgb,opacity+30))
        curves.append((a,b,c,d,traversed,n['color']))
    ordered=sorted(scene['nodes'],key=lambda n:(n['hub'],n['active']))
    for n in ordered:
        x,y=positions[n['id']];r=radii[n['id']];rgb=_rgb(n['color']);foreground=n['hub'] or n['active']
        anatomy=cell_morphology(n.get('visual_key',n['id']),x,y,r,foreground)
        opacity=205 if foreground else 74
        # Wide translucent membrane underneath, followed by tapered dendritic shaft.
        for points,width in anatomy['branches']:
            if foreground:light.line(xy(points),fill=(*rgb,44 if n['active'] else 24),width=max(2,round((width+1.6)*ss)),joint='curve')
            for j in range(len(points)-1):
                line(points[j:j+2],(*rgb,opacity),max(.27,width*(1-j*.11)))
            segment_count+=len(points)-1
        for a,b in anatomy['spines']:
            line([a,b],(*rgb,int(opacity*.7)),.36);segment_count+=1
        if foreground:
            for px,py in anatomy['tips'][::3]:ellipse((px-.5,py-.5,px+.5,py+.5),(*rgb,145))
        light.ellipse(tuple(round(v*ss) for v in (x-r*2,y-r*1.7,x+r*2,y+r*1.7)),fill=(*rgb,48 if n['active'] else 21))
        draw.polygon(xy(anatomy['soma']),fill=(*rgb,190 if foreground else 90),outline=(*rgb,255 if foreground else 130))
        # Cytoplasm, displaced nucleus and nucleolus remain visible in larger cells.
        ellipse((x-r*.61,y-r*.52,x+r*.53,y+r*.48),(20,33,53,235))
        ellipse((x-r*.36,y-r*.30,x+r*.30,y+r*.26),(*rgb,245 if foreground else 140))
        ellipse((x-r*.15,y-r*.14,x+r*.02,y+r*.03),(235,249,255,210 if foreground else 90))
        if foreground:
            for k in range(5):
                a=_unit(n.get('visual_key',n['id']),k+10)*math.tau;rr=r*.69
                px=x+math.cos(a)*rr;py=y+math.sin(a)*rr*.75
                ellipse((px-.35,py-.35,px+.35,py+.35),(*rgb,190))
    image=Image.alpha_composite(image,glow.filter(ImageFilter.GaussianBlur(3.1*ss)))
    image=Image.alpha_composite(image,ink)
    image=image.resize((w,h),Image.Resampling.LANCZOS)
    return image,positions,radii,curves,segment_count

class NeuronCanvas(tk.Canvas):
    """Cached neuronal anatomy; activity highlights only recalled source cells."""
    def __init__(self,parent,panel,host):
        super().__init__(parent,bg=BG,highlightthickness=0,bd=0,cursor='arrow')
        self.panel=panel;self.host=host;self.state='READY';self._closed=False
        self._after=None;self._resize_after=None;self._signature=None;self._phase=0.;self._positions={};self._radii={}
        self._activation_trace=[];self._trace_signature='';self._trace_time=0.;self._cache=OrderedDict();self._photo=None;self._halos={};self._pulses=[];self._hover='';self.last_render_ms=0
        self._eyebrow_font=tkfont.Font(self,family='Trebuchet MS',size=9,weight='bold')
        self._title_font=tkfont.Font(self,family='Bahnschrift',size=18)
        self._body_font=tkfont.Font(self,family='Trebuchet MS',size=10)
        self.scene=dict(nodes=[],edges=[],topics=[],total=0,shown=0)
        self.bind('<Configure>',self._queue_redraw)
        self.bind('<Motion>',self.hover);self.bind('<Leave>',lambda e:self._set_hover(''))
        self.bind('<Button-1>',self.open_node)
        self.bind('<Destroy>',lambda e:self.close() if e.widget is self else None)
        self._after=self.after(60,self.animate)
    def _queue_redraw(self,event=None):
        if self._closed:return
        if self._resize_after:
            try:self.after_cancel(self._resize_after)
            except tk.TclError:pass
        self._resize_after=self.after(80,self.redraw)
    def tick(self):
        if self._closed:return
        p=self.panel;s=p.speech_controls;m=p.microphone_controls
        self.state=('LISTENING' if m.active and getattr(m,'_state','')=='listening' else 'TRANSCRIBING' if m.active else
                    'THINKING' if p.busy else 'SPEAKING' if bool(getattr(s,'speaking',False)) else 'PREPARING VOICE' if s._active else 'READY')
        data=self.host.data;project=self.host.selected_project_id();sources=getattr(self,'recalled_sources',None) or p.sources
        signature=(data.get('revision'),len(data.get('nodes',[])),project,tuple((s.get('passage_id'),s.get('source_uri')) for s in sources),self._trace_signature)
        if signature!=self._signature:
            self._signature=signature
            self.scene=neuron_scene(data.get('nodes',[]),data.get('edges',[]),project,sources)
            self._apply_activation_trace(sources)
            self.redraw()
    def set_activation_trace(self,trace):
        trace=[t for t in (trace or []) if isinstance(t,dict)][:24]
        signature=json.dumps(trace,sort_keys=True,default=str)
        if signature==self._trace_signature:return
        self._activation_trace=trace;self._trace_signature=signature;self._trace_time=time.monotonic();self._signature=None
        self.tick()
    def _apply_activation_trace(self,sources):
        by_passage={s.get('passage_id'):s.get('source_uri') for s in sources}
        nodes=self.scene['nodes'];links=[];seen=set()
        def find(passage,uri):
            exact=next((n for n in nodes if passage and n.get('passage_id')==passage),None)
            return exact or next((n for n in nodes if uri and n.get('source_uri')==uri and n.get('type')=='chat'),None) or next((n for n in nodes if uri and n.get('source_uri')==uri),None)
        for trace in self._activation_trace:
            seed=trace.get('seed_passage_id');target=trace.get('associated_passage_id') or trace.get('target_passage_id')
            a=find(seed,trace.get('seed_source_uri') or by_passage.get(seed));b=find(target,trace.get('associated_source_uri') or trace.get('target_source_uri') or by_passage.get(target))
            if not a or not b or a['id']==b['id']:continue
            pair=(a['id'],b['id'],trace.get('concept_id'))
            if pair in seen:continue
            seen.add(pair);links.append(dict(source=a['id'],target=b['id'],kind='recall_association',concept_id=trace.get('concept_id'),reason=trace.get('concept_name','Source-backed recall path')))
        self.scene['activation_edges']=links
    def redraw(self):
        self._resize_after=None
        if self._closed:return
        w=self.winfo_width();h=self.winfo_height()
        if w<80 or h<120:return
        started=time.perf_counter();self.delete('all');self._halos={};self._pulses=[]
        scale=float(self.tk.call('tk','scaling'))/(96/72)
        padding=max(16,round(20*scale))
        gap=max(6,round(8*scale))
        body_height=self._body_font.metrics('linespace')
        eyebrow_height=self._eyebrow_font.metrics('linespace')
        self._title_font.configure(size=18)
        while self._title_font.measure('Pick up the thread.')>w-2*padding and self._title_font.cget('size')>12:
            self._title_font.configure(size=self._title_font.cget('size')-1)
        title_height=self._title_font.metrics('linespace')
        title_y=padding+eyebrow_height+gap
        graph_top=title_y+title_height+padding
        topics=[];seen=set()
        for node in self.scene['nodes']:
            if node['hub'] and node['topic_title'] not in seen:
                topics.append(node);seen.add(node['topic_title'])
        topics=topics[:4]
        columns=2 if w>=round(320*scale) else 1
        row_height=body_height+2*gap
        status_y=h-padding-body_height*2-gap
        available_rows=max(0,int((status_y-gap-graph_top-padding-80*scale)/(row_height+gap)))
        topics=topics[:available_rows*columns]
        rows=math.ceil(len(topics)/columns)
        legend_y=status_y-gap-rows*(row_height+gap)
        graph_bottom=max(graph_top+30,legend_y-padding)
        key=(w,h,graph_top,graph_bottom,tuple((n['id'],n['color'],n['hub'],n['active']) for n in self.scene['nodes']),tuple((e['source'],e['target']) for e in self.scene['edges']),tuple((e['source'],e['target']) for e in self.scene.get('activation_edges',[])))
        rendered=self._cache.get(key)
        if rendered is None:
            rendered=render_neural_tissue(self.scene,(w,h),(graph_top,graph_bottom));self._cache[key]=rendered
            while len(self._cache)>4:self._cache.popitem(last=False)
        self._cache.move_to_end(key)
        image,self._positions,self._radii,self._curves,self.rendered_segments=rendered
        self._photo=ImageTk.PhotoImage(image,master=self)
        self.create_image(0,0,image=self._photo,anchor='nw')
        self.create_text(padding,padding,text='NEURAL MEMORY',anchor='nw',fill=MUTED,font=self._eyebrow_font,tags='memory-eyebrow')
        self.create_text(padding,title_y,text='Pick up the thread.',anchor='nw',fill=TEXT,font=self._title_font,tags='memory-title')
        self.create_line(padding,graph_top-gap,w-padding,graph_top-gap,fill='#252c36')
        column_width=(w-2*padding-gap*(columns-1))/columns
        for index,node in enumerate(topics):
            x=padding+(index%columns)*(column_width+gap)
            y=legend_y+(index//columns)*(row_height+gap)
            rounded(self,x,y,x+column_width,y+row_height,6,fill='#191e25',outline='#303945')
            dot=round(5*scale)
            self.create_oval(x+gap,y+row_height/2-dot/2,x+gap+dot,y+row_height/2+dot/2,fill=node['color'],outline='')
            title=' '.join(str(node['topic_title']).split())
            available=max(1,column_width-3*gap-dot)
            shown=title
            while shown and self._body_font.measure(shown)>available:
                shown=shown[:-1]
            if shown!=title:
                while shown and self._body_font.measure(shown+'…')>available:
                    shown=shown[:-1]
                shown+='…'
            self.create_text(x+2*gap+dot,y+row_height/2,text=shown,anchor='w',fill=TEXT,font=self._body_font,tags='memory-topic')
        for n in self.scene['nodes']:
            if not n['active']:continue
            x,y=self._positions[n['id']];r=self._radii[n['id']]*1.7
            self._halos[n['id']]=self.create_oval(x-r,y-r*.84,x+r,y+r*.84,outline=n['color'],width=1)
        for curve in self._curves:
            if curve[4]:self._pulses.append((self.create_oval(-5,-5,-2,-2,fill=curve[5],outline=''),curve))
        count=f"{self.scene['shown']} memories · Select a cell"
        if not self.scene['nodes']:count='No memories in this view.'
        self.create_text(padding,status_y,text=count,anchor='nw',fill=MUTED,font=self._body_font,tags='memory-status')
        self._hover_item=self.create_text(padding,status_y+body_height+gap,text=self._hover,anchor='nw',fill=TEXT,font=self._body_font,width=max(50,w-2*padding))
        self.last_render_ms=round((time.perf_counter()-started)*1000,2)
    def animate(self):
        if self._closed:return
        mapped=self.winfo_ismapped();busy=mapped and (self.panel.busy or time.monotonic()-self._trace_time<4)
        if mapped:
            self._phase=(self._phase+.035)%1
            for identity,item in self._halos.items():
                n=next((n for n in self.scene['nodes'] if n['id']==identity),None)
                if n:self.itemconfigure(item,outline=_mix(n['color'],.65+.35*math.sin(self._phase*math.tau)**2 if busy else .8))
            for i,(item,curve) in enumerate(self._pulses):
                if busy:
                    x,y=_bezier(*curve[:4],(self._phase+i*.19)%1);self.coords(item,x-1.7,y-1.7,x+1.7,y+1.7)
                else:self.coords(item,-5,-5,-2,-2)
        self._after=self.after(60 if mapped else 180,self.animate)
    def hit(self,event):
        best=None;distance=12**2
        for n in self.scene['nodes']:
            x,y=self._positions.get(n['id'],(-100,-100));d=(event.x-x)**2+(event.y-y)**2
            if d<distance:best=n;distance=d
        return best
    def _set_hover(self,text):
        if text==self._hover:return
        self._hover=text
        shown=text
        available=max(40,self.winfo_width()-round(40*float(self.tk.call('tk','scaling'))/(96/72)))
        while shown and self._body_font.measure(shown)>available:
            shown=shown[:-1]
        if shown!=text:
            while shown and self._body_font.measure(shown+'…')>available:shown=shown[:-1]
            shown+='…'
        if hasattr(self,'_hover_item'):self.itemconfigure(self._hover_item,text=shown)
        self.configure(cursor='hand2' if text else 'arrow')
    def hover(self,event):
        n=self.hit(event);self._set_hover(n.get('title','')[:100] if n else '')
    def open_node(self,event):
        n=self.hit(event)
        if n:
            if n.get('type')=='project':self.host.project.set(n.get('title','All projects'))
            else:self.host.reveal_sources();self.host.choose(n)
    def close(self):
        if self._closed:return
        self._closed=True
        for timer in (self._after,self._resize_after):
            if timer:
                try:self.after_cancel(timer)
                except tk.TclError:pass
        self._after=None;self._resize_after=None;self._cache.clear()