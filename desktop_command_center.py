"""Native KVASIR command center. Existing conversation and memory services stay intact."""
import math
import time
import queue
import threading
import tkinter as tk
from tkinter import ttk
from datetime import datetime
from pathlib import Path
from collections import Counter
from PIL import Image, ImageDraw, ImageFilter, ImageTk
from desktop_widgets import PillButton, RoundedFrame, rounded
from desktop_chat_bubbles import ChatBubbles

BG='#0c131d'
CORE_BG='#08070e'
SURFACE='#101d2e'
EDGE='#315974'
COMPOSER='#14293d'
TEXT='#f1f4f8'
MUTED='#aab4c1'
PURPLE='#b68aff'
BLUE='#9ed7f2'
CYAN='#53e6f6'
AMBER='#ffc470'
FRAME_INTERVAL_MS = 25
CORE_FRAMES = Path(__file__).resolve().parent / 'explorer/core-animation-violet'

class CommandButton(PillButton):
    def __init__(self,parent,*,tone=None,nav=False,**kw):
        self.tone=tone or CYAN;self.nav=nav
        super().__init__(parent,**kw)
    def _size(self):
        s=max(1,float(self.tk.call('tk','scaling'))*72/96)
        tk.Canvas.configure(self,width=self._font.measure(self.label)+round(24*s),height=self._font.metrics('linespace')+round(15*s))
        self._paint()
    def _paint(self,event=None):
        if not hasattr(self,'_font'):return
        w=max(self.winfo_width(),self.winfo_reqwidth());h=max(self.winfo_height(),self.winfo_reqheight())
        enabled=self._state!='disabled';tone=self.tone if enabled else '#607080'
        bright = self.primary and enabled and not self.nav
        fill = tone if bright else '#1a3a51' if self._hover else BG if self.nav else '#122337'
        focused = str(self.tk.call('focus')) == str(self)
        border = TEXT if focused else tone if (self.primary or self._hover or not self.nav) else ''
        self.delete('all')
        rounded(self, 1, 1, w-1, h-1, h/2, fill=fill, outline=border, width=1.3)
        self.create_text(w/2, h/2, text=self.label, font=self._font, fill=BG if bright else tone)
        if self.nav and self.primary:self.create_line(12,h-2,w-12,h-2,fill=self.tone,width=2)

class CommandCard(tk.Canvas):
    def __init__(self,parent,title,accent=None,**kw):
        super().__init__(parent,bg=BG,bd=0,highlightthickness=0,**kw)
        self.scale=max(1,float(self.tk.call('tk','scaling'))*72/96)
        self.accent=accent or CYAN;self.title=title
        self.pad=round(15*self.scale);self.header=round(45*self.scale)
        self.body=tk.Frame(self,bg=SURFACE)
        self._body=self.create_window(self.pad,self.header,window=self.body,anchor='nw')
        self.bind('<Configure>',self._layout)
    def _layout(self,event=None):
        w=max(1,self.winfo_width());h=max(1,self.winfo_height());s=self.scale;p=self.pad
        self.delete('chrome')
        rounded(self, 1, 1, w-1, h-1, 19*s, fill=SURFACE,
                outline=self.accent, width=max(1, s*.65), tags='chrome')
        x=17*s;y=22*s;r=3*s
        self.create_polygon(x,y-r,x+r,y,x,y+r,x-r,y,fill=self.accent,outline='',tags='chrome')
        self.create_text(28*s,y,text=self.title,anchor='w',fill=self.accent,font=('Segoe UI',10,'bold'),tags='chrome')
        self.create_line(p,self.header-6*s,w-p,self.header-6*s,fill='#354b5b',tags='chrome')
        self.tag_lower('chrome');self.coords(self._body,p,self.header)
        self.itemconfigure(self._body,width=max(1,w-2*p),height=max(1,h-self.header-p))
    def heading(self,text):
        if text!=self.title:self.title=text;self._layout()

def render_core(size, phase, energy):
    """Draw the rotating instrument rings and their violet illumination."""
    from PIL import ImageChops

    size = max(80, min(1000, int(size)))
    center = size / 2
    scale = size / 480
    image = Image.new('RGB', (size, size), CORE_BG)
    chassis = ImageDraw.Draw(image)
    lights = Image.new('RGB', image.size)
    glow = ImageDraw.Draw(lights)

    def bounds(radius):
        r = radius * scale
        return center - r, center - r, center + r, center + r

    def arc(draw, radius, start, sweep, color, weight=1):
        draw.arc(bounds(radius), start, start + sweep, fill=color,
                 width=max(1, round(weight * scale)))

    def mark(draw, radius, length, angle, color, weight=1):
        radians = math.radians(angle)
        dx, dy = math.cos(radians) * scale, math.sin(radians) * scale
        draw.line((center + dx * radius, center + dy * radius,
                   center + dx * (radius - length), center + dy * (radius - length)),
                  fill=color, width=max(1, round(weight * scale)))

    # Stationary outer housing, recessed channels and calibration ticks.
    for radius, color, weight in (
        (224, '#15131e', 2), (219, '#252131', 1), (205, '#332a43', 1),
        (183, '#211b30', 2), (165, '#342944', 1), (150, '#252035', 6),
        (131, '#211b33', 14), (102, '#39275d', 1), (89, '#312346', 4),
        (72, '#4f3671', 1), (58, '#231635', 9),
    ):
        chassis.ellipse(bounds(radius), outline=color, width=max(1, round(weight * scale)))

    for tick in range(144):
        major = tick % 12 == 0
        middle = tick % 3 == 0
        mark(chassis, 216, 12 if major else 6 if middle else 2,
             tick * 2.5, '#9283ae' if major else '#554761' if middle else '#362d43')
        if tick % 2 == 0:
            mark(chassis, 174, 6 if middle else 2, tick * 2.5, '#483b5b')

    for start, sweep in ((4, 42), (51, 33), (96, 57), (164, 50), (225, 35), (274, 76)):
        arc(chassis, 202, start, sweep, '#776887', 2)
        arc(chassis, 196, start + 2, sweep * .65, '#322a42', 3)
        mark(chassis, 207, 11, start, '#9a8da8')

    rotation = math.degrees(phase)
    for segment in range(8):
        outer = segment * 45 + rotation
        inner = segment * 45 - rotation
        arc(chassis, 157, outer, 15 + (segment % 3) * 6, '#514166', 8)
        arc(chassis, 152, outer + 4, 10, '#736189', 2)
        arc(glow, 133, inner, 32, '#5932a0', 4)
        arc(glow, 127, outer, 24, '#ac6df4', 3)
        arc(glow, 114, inner + 4, 32, '#6438ac', 5)
        arc(glow, 110, inner + 5, 21, '#bd93ff', 2)
        arc(glow, 94, outer + 8, 21, '#8151ce', 2)
        arc(chassis, 78, inner + 4, 17, '#846998', 3)

    for tick in range(120):
        angle = tick * 3 + rotation
        if tick % 20 < 16:
            mark(glow, 143, 9 if tick % 5 == 0 else 4, angle,
                 '#b783ff' if tick % 5 == 0 else '#4d268c')
        if tick % 4 == 0:
            mark(chassis, 67, 4, angle, '#6a4d88')

    pulse = .5 + .5 * math.cos(phase * 3)
    for radius in range(48, 0, -1):
        intensity = (1 - radius / 49) ** .65
        brightness = intensity * (18 + 9 * pulse + 10 * energy)
        chassis.ellipse(bounds(radius), fill=(24 + int(brightness), 10 + int(brightness * .6),
                                              43 + int(brightness * 2)))
    arc(glow, 51, 0, 360, '#a56bee', 2)
    for segment in range(6):
        arc(glow, 56, segment * 60 - rotation, 23, '#7445bd', 2)

    bloom = lights.filter(ImageFilter.GaussianBlur(max(1, 5 * scale)))
    halo = lights.filter(ImageFilter.GaussianBlur(max(2, 14 * scale)))
    image = ImageChops.add(ImageChops.add(image, bloom), halo)
    return ImageChops.add(image, lights)

class CoreCanvas(tk.Canvas):
    """Persistent canvas items with time-based motion and off-thread ring rendering."""
    def __init__(self,parent,panel):
        super().__init__(parent,bg=CORE_BG,highlightthickness=0,bd=0)
        from desktop_core_animation import FrameLoader
        self.panel=panel;self.state='IDLE';self._photo=None;self._phase=0.;self._last=0.
        self._closed=False;self._after=None;self._requested=None;self._display_key=None
        self._energy = 0.0
        self._speed = 0.46
        self._buffers = [None, None]
        self._buffer_index = -1
        self._buffer_size = None
        self.loader=FrameLoader(assets=CORE_FRAMES, fallback=render_core);self.frame_times=[];self.upload_times=[]
        self._image=self.create_image(0,0)
        self._wordmark = self.create_text(0, 0, text='KVASIR', fill='#eee0ff')
        self._status = self.create_text(0, 0, text='', font=('Segoe UI', 11, 'bold'))
        self._waves = [
            self.create_line(0, 0, 1, 1, fill=color, width=2, smooth=True)
            for color in ('#382557', '#60428c', '#8f60cc', '#c29aff', '#ebd6ff')
        ]
        self.bind('<Destroy>',self._destroy,add='+');self._after=self.after(FRAME_INTERVAL_MS,self._animate)
    def tick(self):
        if self._closed or not self.winfo_ismapped():return
        p=self.panel;s=p.speech_controls;m=p.microphone_controls
        self.state=('LISTENING' if m.active and getattr(m,'_state','')=='listening' else
                    'TRANSCRIBING' if m.active else 'THINKING' if p.busy else
                    'SPEAKING' if bool(getattr(s,'speaking',False)) else 'PREPARING VOICE' if s._active else 'READY')
    def _animate(self):
        if self._closed:return
        started=time.perf_counter()
        if not self.winfo_ismapped():
            self._last=0.;self._after=self.after(100,self._animate);return
        self.tick();now=started;w=self.winfo_width();h=self.winfo_height()
        speaking=self.state=='SPEAKING';dt=min(.1,now-self._last) if self._last else 0.;self._last=now
        speech_level = getattr(self.panel.speech_controls, 'visual_level', None)
        target = speech_level(now) if speaking and callable(speech_level) else 0.55 if speaking else 0.0
        self._energy += (target - self._energy) * (1 - math.exp(-dt / (.065 if target > self._energy else .19)))
        speed = .46 + self._energy * 1.1 if self.state in ('READY', 'SPEAKING') else .8
        self._speed += (speed - self._speed) * (1 - math.exp(-dt / .22))
        self._phase = (self._phase + dt * self._speed) % math.tau
        size=max(96,min(1024,round(min(w*1.05,h*.82)/16)*16))
        index = round(self._phase / math.tau * 128 * 32) / 32 % 128
        completed=self.loader.poll()
        if completed is not None:
            frame,loaded_size,pixels=completed
            if loaded_size==size and not self._closed:
                stamp = time.perf_counter()
                self._upload(pixels, size)
                self._display_key = (frame, size)
                self.upload_times.append((time.perf_counter()-stamp)*1000);self.upload_times=self.upload_times[-300:]
                self.frame_times.append(now);self.frame_times=self.frame_times[-300:]
        key = (index, size, round(self._energy * 64) / 64)
        if key != self._requested:
            self.loader.request(*key)
            self._requested = key
        x, y = w / 2, h * .39
        self.coords(self._image, x, y)
        self.coords(self._wordmark, x, y)
        if getattr(self, '_wordmark_size', None) != size:
            self.itemconfigure(self._wordmark, font=('Segoe UI', -max(7, round(size * .036)), 'bold'))
            self._wordmark_size = size
        color = AMBER if self.state in ('THINKING', 'PREPARING VOICE') else PURPLE
        self.coords(self._status, w / 2, h * .81)
        self.itemconfigure(self._status, text=self.state, fill=color)
        amp=h*(.009 + .040 * self._energy)
        for layer,item in enumerate(self._waves):
            coords=[]
            for i in range(41):
                u=i/40;x=w*(.06+.88*u);envelope=math.sin(math.pi*u)**2
                wave = math.sin(u * math.tau * 2.4 - self._phase * 2 + layer * .19)
                wave += .3 * math.sin(u * math.tau * 4 + self._phase * 3)
                coords.extend((x,h*.91+wave*amp*envelope*(1+layer*.13)))
            self.coords(item,*coords)
        elapsed = round((time.perf_counter() - started) * 1000)
        self._after = self.after(max(1, FRAME_INTERVAL_MS - elapsed), self._animate)
    def _upload(self, pixels, size):
        # Paste into an inactive image so Tk never redraws a partly updated frame.
        if size == self._buffer_size:
            buffers = self._buffers
            index = 1 - self._buffer_index
        else:
            buffers = [None, None]
            index = 0
        photo = buffers[index]
        if photo is None:
            photo = ImageTk.PhotoImage(pixels, master=self)
            buffers[index] = photo
        else:
            photo.paste(pixels)
        self.itemconfigure(self._image, image=photo)
        self._photo = photo
        self._buffers = buffers
        self._buffer_index = index
        self._buffer_size = size

    def _destroy(self,event):
        if event.widget is self:self.close()
    def close(self):
        if self._closed:return
        self._closed=True;self.loader.close()
        if self._after:
            try:self.after_cancel(self._after)
            except tk.TclError:pass
        self._after=None

class CommandCenter(tk.Frame):
    def __init__(self,panel,host,top,brand,filters,dates):
        super().__init__(panel,bg=BG)
        self.panel=panel;self.host=host;self.top=top;self.filters=filters;self.dates=dates
        self._closed=False;self._after=None;self._snapshot=None;self._sources=None;self._project_rows=[]
        self._old_children=list(panel.winfo_children())
        for child in self._old_children:child.pack_forget()
        self.pack(fill='both',expand=True)
        self.grid_columnconfigure(0,weight=23,uniform='columns')
        self.grid_columnconfigure(1,weight=40,uniform='columns')
        self.grid_columnconfigure(2,weight=37,uniform='columns')
        self.grid_rowconfigure(0,weight=47,uniform='rows')
        self.grid_rowconfigure(1,weight=44,uniform='rows')
        self.grid_rowconfigure(2,weight=0,minsize=round(56*host.ui_scale))
        self.brief=CommandCard(self,'PROJECT MEMORY',accent=AMBER)
        self.brief.grid(row=0,column=0,sticky='nsew',padx=(0,9),pady=(3,9))
        self.projects=CommandCard(self,'PROJECTS',accent=BLUE)
        self.projects.grid(row=1,column=0,sticky='nsew',padx=(0,9),pady=(0,8))
        self.network=tk.Frame(self,bg=BG)
        self.network.grid(row=0,column=1,rowspan=2,sticky='nsew',pady=(3,8))
        from desktop_neurons import NeuronCanvas
        self.core=NeuronCanvas(self.network,panel,host)
        self.activity_card=CommandCard(self.network,'RECALL ACTIVITY',accent=PURPLE,height=round(160*host.ui_scale))
        self.activity_card.pack(side='bottom',fill='x',pady=(8,0))
        self.activity_text=self.make_text(self.activity_card.body)
        self.activity_text.configure(font=('Segoe UI',9),height=5)
        self.activity_text.tag_configure('stage',foreground=CYAN)
        self.activity_text.tag_configure('source',foreground=PURPLE,underline=True)
        self.core.pack(side='top',fill='both',expand=True)
        self._dashboard_queue=queue.Queue();self._dashboard_loading=False;self._dashboard_last=0
        self._brief_packet=None;self._brief_scope=None;self._activity_snapshot=None;self._external_activity=None

        self.conversation=CommandCard(self,'CONVERSATION')
        self.conversation.grid(row=0,column=2,rowspan=3,sticky='nsew',padx=(9,0),pady=(3,8))
        self.brief_title=tk.Label(self.brief.body,text='Your memory archive',bg=SURFACE,fg=TEXT,font=('Segoe UI',15,'bold'),anchor='w',justify='left')
        self.brief_title.pack(fill='x',pady=(4,10))
        self.brief_text=tk.Label(self.brief.body,text='Connecting to local memory...',bg=SURFACE,fg=MUTED,font=('Segoe UI',10),anchor='nw',justify='left')
        self.brief_text.pack(fill='both',expand=True)
        self.brief_stats=tk.Label(self.brief.body,text='',bg=SURFACE,fg=BLUE,font=('Segoe UI',11),anchor='w')
        self.brief_stats.pack(fill='x',pady=(5,2))
        self.brief_open=CommandButton(self.brief.body,text='Open project brief',command=self.open_brief,background=SURFACE,tone=AMBER,font=('Segoe UI',9))
        self.brief_open.pack(fill='x',pady=(3,0))
        self.brief_title.configure(fg=AMBER)
        self.project_picker=ttk.Combobox(self.projects.body,textvariable=host.project,state='readonly',font=('Segoe UI',9),width=15)
        self.project_picker.pack(fill='x',pady=(0,7))
        self.project_picker.bind('<<ComboboxSelected>>',lambda e:self.chat())
        self.projects_text=self.make_text(self.projects.body)
        self.projects_text.pack_configure(side='left',fill='both',expand=True)
        self.project_scroll=ttk.Scrollbar(self.projects.body,orient='vertical',command=self.projects_text.yview)
        self.project_scroll.pack(side='right',fill='y')
        self.projects_text.configure(yscrollcommand=self.project_scroll.set)

        self.projects_text.tag_configure('title',foreground=TEXT,font=('Segoe UI',11,'bold'),spacing1=6)
        self.projects_text.tag_configure('meta',foreground=BLUE,font=('Segoe UI',9),spacing3=12)
        conversation = self.conversation.body
        self.composer_slot = tk.Frame(conversation, bg=SURFACE, height=round(57*host.ui_scale))
        self.composer_slot.pack(side='bottom', fill='x', pady=(7, 1))
        panel.composer.place(in_=self.composer_slot, x=0, y=0, relwidth=1, relheight=1)
        panel.composer.configure(bg=SURFACE)
        panel.composer.border = CYAN
        panel.composer.stretch = True
        panel.composer.padding = round(8 * host.ui_scale)
        panel.composer.radius = round(34 * host.ui_scale)
        panel.composer._geometry = None
        panel.composer.fill = COMPOSER
        panel.composer.body.configure(bg=COMPOSER)
        panel.entry.configure(bg=COMPOSER, fg=TEXT, insertbackground=CYAN, font=('Segoe UI',12))
        panel.placeholder.configure(text='Ask KVASIR…', bg=COMPOSER, fg=MUTED, font=('Segoe UI',11))
        panel.entry.pack_forget()
        panel.ask_button.destroy()
        panel.ask_button = CommandButton(panel.composer.body, text='Send  ➤', command=panel.submit,
                                         primary=True, tone=CYAN, background=COMPOSER)
        panel.ask_button.pack(side='right')
        panel.entry.pack(side='left', fill='both', expand=True, padx=(12, 7))
        from tkinter.font import Font
        def resize_composer(lines):
            line_height=Font(root=panel.entry,font=panel.entry.cget('font')).metrics('linespace')
            self.composer_slot.configure(height=round(57*host.ui_scale)+(lines-1)*line_height)
        panel.on_composer_lines=resize_composer
        tk.Misc.lift(panel.composer)
        self.conversation_status = tk.Label(conversation, textvariable=panel.model_status,
                                            bg=SURFACE, fg=MUTED, font=('Segoe UI',9), anchor='w')
        self.conversation_status.pack(side='bottom', fill='x', pady=(4, 0))
        self.source_dock = tk.Frame(conversation, bg=SURFACE)
        self.source_dock.pack(side='bottom', fill='x')
        self.source_toggle = CommandButton(self.source_dock, text='Sources (0)  ▸',
                                           command=self.toggle_source_dock, background=SURFACE,
                                           state='disabled')
        self.source_toggle.pack(side='top', anchor='w', pady=2)
        self.source_list = tk.Frame(self.source_dock, bg=SURFACE)
        self.source_text = self.make_text(self.source_list)
        self.source_text.configure(height=4)
        self.source_text.tag_configure('title', foreground=TEXT, font=('Segoe UI',10,'bold'), spacing1=4)
        self.source_text.tag_configure('meta', foreground=MUTED, font=('Segoe UI',9), spacing3=6)
        self.transcript_slot = tk.Frame(conversation, bg=SURFACE)
        self.transcript_slot.pack(fill='both', expand=True)
        panel.transcript_card.place(in_=self.transcript_slot, x=0, y=0, relwidth=1, relheight=1)
        panel.transcript_card.configure(bg=SURFACE)
        panel.transcript_card.fill = SURFACE
        panel.transcript_card.padding = 0
        panel.transcript_card.border = SURFACE
        for widget in panel.transcript_card.body.winfo_children():
            widget.pack_forget()
        panel.transcript.configure(bg=SURFACE, fg=TEXT, font=('Segoe UI',11), padx=4, pady=5)
        panel.transcript.tag_configure('user', foreground=CYAN, font=('Segoe UI',10,'bold'),
                                      spacing1=1, spacing3=3)
        panel.transcript.tag_configure('assistant', foreground=PURPLE, font=('Segoe UI',10,'bold'),
                                      spacing1=1, spacing3=3)
        panel.transcript.tag_configure('meta', foreground=MUTED, font=('Segoe UI',10))
        panel.transcript_view = ChatBubbles(panel.transcript_card.body, panel.transcript, SURFACE)
        panel.transcript_view.pack(fill='both', expand=True)
        panel.transcript_view.refresh()
        tk.Misc.lift(panel.transcript_card)
        voice = tk.Frame(self, bg=BG)
        voice.grid(row=2, column=1, sticky='n')
        self.mute_button = CommandButton(voice, text='Mute', tone=AMBER, command=self.toggle_mute, background=BG)
        self.mute_button.pack(side='left', padx=(0,6))
        self.mic_button = CommandButton(voice, text='Mic', primary=True,
                                        command=panel.microphone_controls.toggle, background=BG)
        self.mic_button.pack(side='left')
        self.stop_button = CommandButton(voice, text='Stop', tone='#ee9d8f', command=panel.stop, background=BG)
        self.stop_button.pack(side='left', padx=(6,0))
        self._build_navigation(brand)
        self.bind('<Configure>',self._resize)
        self.brief.body.bind('<Configure>',self._resize,add='+')
        self.conversation.body.bind('<Configure>',self._resize,add='+')
        self.bind('<Destroy>',self._destroy,add='+')
        self._tick()
    def make_text(self,parent):
        t=tk.Text(parent,bg=SURFACE,fg=MUTED,font=('Segoe UI',10),wrap='word',state='disabled',relief='flat',bd=0,highlightthickness=0,height=2,cursor='arrow',padx=3,pady=2)
        t.pack(fill='both',expand=True);return t
    def _resize(self,event=None):
        width=self.brief.body.winfo_width()
        self.brief_title.configure(wraplength=max(80,width-8))
        self.brief_text.configure(wraplength=max(80,width-8))
        self.conversation_status.configure(wraplength=max(80,self.conversation.body.winfo_width()-8))
    def _build_navigation(self,brand):
        for child in brand.winfo_children():child.destroy()
        self.top.configure(padx=18,pady=13);brand.pack_configure(pady=0)
        tk.Label(brand,text='◎',bg=BG,fg=CYAN,font=('Segoe UI',24)).pack(side='left',padx=(0,8))
        tk.Label(brand,text='K V A S I R',bg=BG,fg=TEXT,font=('Bahnschrift',20,'bold')).pack(side='left',padx=(0,22))
        self.nav={}
        for title,command in [('Chat',self.chat),('Memory',self.memory),('Projects',self.projects_menu),('Calendar',self.calendar_menu),('Connections',self.connections_menu)]:
            b=CommandButton(brand,tone=PURPLE if title=='Chat' else CYAN,nav=True,text=title,command=command,font=('Segoe UI',10),background=BG)
            b.outline_accent=True;b.accent=PURPLE if title=='Chat' else CYAN
            b.pack(side='left',padx=5);self.nav[title]=b
        self.settings_button=CommandButton(brand,tone=BLUE,nav=True,text='Settings',command=self.settings,font=('Segoe UI',9),background=BG)
        self.settings_button.pack(side='right')
        self.settings_menu=tk.Menu(self,tearoff=False,bg=SURFACE,fg=TEXT,activebackground='#46335f',activeforeground=TEXT)
        menu=self.settings_menu;p=self.panel;h=self.host
        for label,fn in [('New conversation',p.new_conversation),('Resume last saved conversation',p.resume_saved),('Save answer as note',p.save_answer_note),('Project work tools',p.open_project_tools),('Replay last reply',p.speech_controls.replay),('Unload local model',p.unload)]:
            menu.add_command(label=label,command=fn)
        menu.add_separator()
        menu.add_checkbutton(label='Speak replies',variable=p.speech_controls.enabled,command=p.speech_controls._toggle_enabled)
        menu.add_checkbutton(label='Look online when local information is incomplete',variable=p.web_enabled)
        menu.add_command(label='Voice and microphone status',command=self.voice_status)
        menu.add_separator()
        menu.add_command(label='Larger text',command=lambda:h.change_text(1))
        menu.add_command(label='Smaller text',command=lambda:h.change_text(-1))
        menu.add_command(label='Refresh local memory',command=h.refresh)
    def popup(self,menu,widget):
        menu.tk_popup(widget.winfo_rootx(),widget.winfo_rooty()+widget.winfo_height())
    def settings(self):self.popup(self.settings_menu,self.settings_button)
    def chat(self):
        self.host.search_tabs.select(self.panel);self.panel.entry.focus_set()
    def memory(self):self.host.search_tabs.select(self.host.search_tab)
    def projects_menu(self):
        menu=tk.Menu(self,tearoff=False,bg=SURFACE,fg=TEXT)
        menu.add_command(label='Project work tools',command=self.panel.open_project_tools)
        menu.add_command(label='Browse project connections',command=lambda:self.host.search_tabs.select(self.host.graph_tab))
        menu.add_command(label='All projects in archive',command=lambda:(self.host.project.set('All projects'),self.memory()))
        self.popup(menu,self.nav['Projects'])
    def calendar_menu(self):
        from desktop_google import open_google
        from desktop_browser import open_browser
        menu=tk.Menu(self,tearoff=False,bg=SURFACE,fg=TEXT)
        menu.add_command(label='Ask about my calendar',command=lambda:self.draft('What is on my calendar today?'))
        menu.add_command(label='Google calendar connection',command=lambda:open_google(self.panel))
        menu.add_command(label='TimeTree browser connection',command=lambda:open_browser(self.panel))
        self.popup(menu,self.nav['Calendar'])
    def connections_menu(self):
        from desktop_google import open_google
        from desktop_browser import open_browser
        menu=tk.Menu(self,tearoff=False,bg=SURFACE,fg=TEXT)
        menu.add_command(label='Memory connection graph',command=lambda:self.host.search_tabs.select(self.host.graph_tab))
        menu.add_command(label='Browser pairing',command=lambda:open_browser(self.panel))
        menu.add_command(label='Google connection',command=lambda:open_google(self.panel))
        from desktop_ai_connections import open_ai_connections
        menu.add_command(label='AI models and agent workflows',command=lambda:open_ai_connections(self.panel,self.host.selected_project_id(),self.host.project.get()))
        self.popup(menu,self.nav['Connections'])
    def draft(self,text):
        self.chat();self.panel.prompt.set(text)
    def voice_status(self):
        from tkinter import messagebox
        messagebox.showinfo('Voice and microphone',self.panel.speech_controls.status.get()+'\n\n'+self.panel.microphone_controls.status.get(),parent=self.winfo_toplevel())
    def toggle_mute(self):
        speech=self.panel.speech_controls
        speech.enabled.set(not speech.enabled.get());speech._toggle_enabled()
    def navigation_changed(self,asking):
        if asking:
            self.filters.pack_forget();self.dates.pack_forget()
            if not self.host.sources_expanded:self.host.sources_toggle.pack_forget()
        else:
            self.filters.pack(fill='x')
            if self.host.advanced_open:self.dates.pack(fill='x',pady=(10,0))
        for title,b in self.nav.items():
            b.primary=(title=='Chat' and asking) or (title=='Memory' and self.host.search_tabs.select()==str(self.host.search_tab))
            b._paint()
    def _update_projects(self,nodes):
        projects=sorted([n for n in nodes if n.get('type')=='project'],key=lambda n:n.get('title','').lower())
        counts=Counter(n.get('project') for n in nodes if n.get('type')!='project')
        snapshot=(tuple((p['id'],p.get('title'),counts[p.get('project')]) for p in projects),self.host.project.get())
        if snapshot==self._snapshot:return
        self._snapshot=snapshot;self._project_rows=projects
        names=tuple(['All projects']+[p.get('title') or 'Untitled project' for p in projects])
        if tuple(self.project_picker.cget('values'))!=names:self.project_picker.configure(values=names)
        t=self.projects_text;scroll=t.yview()[0];t.configure(state='normal');t.delete('1.0','end')
        for i,p in enumerate(projects):
            tag='project_'+str(i);count=counts[p.get('project')]
            title=p.get('title') or 'Untitled project'
            t.insert('end',title+'\n',('title',tag))
            t.insert('end',str(count)+' memory records  →\n',('meta',tag))
            t.tag_bind(tag,'<Button-1>',lambda e,name=title:self.select_project(name))
            t.tag_bind(tag,'<Enter>',lambda e:t.configure(cursor='hand2'))
            t.tag_bind(tag,'<Leave>',lambda e:t.configure(cursor='arrow'))
        if not projects:t.insert('end','Projects appear here when local memory is connected.')
        t.configure(state='disabled')
        t.yview_moveto(scroll)
        self.brief_stats.configure(text=f'{len(projects)} PROJECTS   /   {sum(counts.values()):,} RECORDS')
    def select_project(self,name):
        self.host.project.set(name);self.chat()
    def toggle_source_dock(self):
        if self.source_list.winfo_manager():
            self.source_list.pack_forget()
        elif self.panel.sources:
            self.source_list.pack(side='top', fill='x')
        self._label_sources()

    def _label_sources(self):
        count = len(self.panel.sources)
        marker = '▾' if self.source_list.winfo_manager() else '▸'
        self.source_toggle.configure(text=f'Sources ({count})  {marker}',
                                     state='normal' if count else 'disabled')

    def _update_sources(self):
        sources=self.panel.sources
        snapshot=tuple((s.get('citation_id'),s.get('passage_id'),s.get('source_version_id'),s.get('title'),s.get('text','')[:50]) for s in sources)
        if snapshot==self._sources:return
        self._sources = snapshot
        self.source_list.pack_forget()
        self._label_sources()
        from ai_data_memory.relevance import display_title
        t=self.source_text;t.configure(state='normal');t.delete('1.0','end')
        for i,source in enumerate(sources):
            tag='source_'+str(i)
            t.insert('end','↗  '+display_title(source)+'\n',('title',tag))
            kind='Internet source' if source.get('source_kind')=='web' else 'Original memory record'
            t.insert('end',kind+'  ·  open source\n',('meta',tag))
            t.tag_bind(tag,'<Button-1>',lambda e,s=source:self.panel.open_source(s))
            t.tag_bind(tag,'<Enter>',lambda e:t.configure(cursor='hand2'))
            t.tag_bind(tag,'<Leave>',lambda e:t.configure(cursor='arrow'))
        if not sources:t.insert('end','Supporting sources will appear here after an answer.\n\nSelect a source to read the original record.')
        t.configure(state='disabled')
    def _tick(self):
        if self._closed or self.panel._closed:return
        self._update_projects(self.host.data.get('nodes',[]));self._update_sources();self._dashboard_tick()
        project=self.host.project.get()
        self.brief_title.configure(text='Your memory archive' if project=='All projects' else project)
        today=datetime.now().astimezone().strftime('%A, %B %d')
        mic=self.panel.microphone_controls;speech=self.panel.speech_controls
        detail=mic.status.get() if getattr(mic,'_error_latched',False) or mic.active else speech.status.get() if getattr(speech,'_error_latched',False) else self.panel.model_status.get()
        from desktop_memory_dashboard import compact_brief
        self.brief_text.configure(text=compact_brief(self._brief_packet if self._brief_scope==self.host.selected_project_id() else None))
        mic=self.panel.microphone_controls
        self.mic_button.configure(text='Finish' if getattr(mic,'_state','')=='listening' else 'Mic',state=mic.talk_button.cget('state'))
        self.stop_button.configure(state='normal' if self.panel.busy or mic.active or self.panel.speech_controls._active else 'disabled')
        self.mute_button.configure(text='Mute' if self.panel.speech_controls.enabled.get() else 'Unmute')
        self.core.tick()
        self._after=self.after(250,self._tick)
    def _dashboard_tick(self):
        project=self.host.selected_project_id()
        try:
            while True:
                scope,packet=self._dashboard_queue.get_nowait()
                self._dashboard_loading=False
                if scope==project:self._brief_scope=scope;self._brief_packet=packet
        except queue.Empty:pass
        now=time.monotonic()
        if not self._dashboard_loading and (project!=self._brief_scope or now-self._dashboard_last>15):
            self._dashboard_loading=True;self._dashboard_last=now
            def read():
                try:
                    from desktop_memory_dashboard import read_brief
                    packet=read_brief(project)
                except Exception as exc:packet=dict(error=str(exc),sections={})
                self._dashboard_queue.put((project,packet))
            threading.Thread(target=read,daemon=True).start()
        if now-getattr(self,'_activity_last',0)>1:
            self._activity_last=now
            from desktop_memory_dashboard import read_activity
            self._external_activity=read_activity(project)
        app_rows=self.panel.__dict__.get('activity_events',[])
        external=self._external_activity or {}
        ext_rows=external.get('events',[])
        use_external=bool(ext_rows) and not self.panel.busy and (not app_rows or str(ext_rows[-1].get('observed_at',''))>str(app_rows[-1].get('observed_at','')))
        rows=ext_rows if use_external else app_rows
        sources=external.get('sources',[]) if use_external else self.panel.sources
        self.core.recalled_sources=sources
        trace=external.get('activation_trace',[]) if use_external else self.panel.__dict__.get('activation_trace',[])
        setter=getattr(self.core,'set_activation_trace',None)
        if callable(setter):setter(trace)
        title='CODEX RECALL' if use_external and external.get('origin')=='codex' else 'RECALL ACTIVITY'
        self.activity_card.heading(title)
        snapshot=tuple((r.get('stage'),r.get('text'),r.get('observed_at')) for r in rows)
        if snapshot==self._activity_snapshot:return
        self._activity_snapshot=snapshot
        by_id={r.get('passage_id'):r for r in sources}
        t=self.activity_text;t.configure(state='normal');t.delete('1.0','end')
        if not rows:t.insert('end','Ready to recall. Search and source activity will appear here as you work.\n')
        for i,row in enumerate(rows[-12:]):
            stamp=str(row.get('observed_at',''))
            try:stamp=datetime.fromisoformat(stamp.replace('Z','+00:00')).astimezone().strftime('%H:%M:%S')
            except ValueError:stamp=''
            tag='activity_'+str(i)
            t.insert('end',stamp+'  ',('stage',tag))
            text=str(row.get('text') or row.get('stage','Memory activity'))[:230]
            linked=next((by_id.get(k) for k in row.get('source_ids',[]) if by_id.get(k)),None)
            t.insert('end',text+'\n',('source',tag) if linked else tag)
            if linked:
                t.tag_bind(tag,'<Button-1>',lambda e,source=linked:self.panel.open_source(source))
                t.tag_bind(tag,'<Enter>',lambda e:t.configure(cursor='hand2'))
                t.tag_bind(tag,'<Leave>',lambda e:t.configure(cursor='arrow'))
        t.configure(state='disabled');t.see('end')

    def open_brief(self):
        from desktop_memory_dashboard import section_entries
        from ai_data_memory.working_memory_brief import LABELS
        win=tk.Toplevel(self);win.title('KVASIR · Project memory');win.geometry('720x620');win.configure(bg=BG)
        text=tk.Text(win,bg=SURFACE,fg=TEXT,wrap='word',relief='flat',font=('Segoe UI',11),padx=22,pady=18)
        scroll=ttk.Scrollbar(win,command=text.yview);scroll.pack(side='right',fill='y');text.configure(yscrollcommand=scroll.set);text.pack(fill='both',expand=True)
        text.tag_configure('heading',foreground=CYAN,font=('Segoe UI',12,'bold'),spacing1=15,spacing3=6)
        text.tag_configure('meta',foreground=MUTED,font=('Segoe UI',9),spacing3=8)
        packet=self._brief_packet or {}
        if not self.host.selected_project_id():text.insert('end','Choose a project from the project list first.\n')
        elif packet.get('error'):text.insert('end','Project brief unavailable: '+packet['error'])
        else:
            sections=packet.get('sections',{})
            for key in sections:
                entries=section_entries(packet,key)
                if not entries:continue
                text.insert('end',LABELS.get(key,key.replace('_',' ')).upper()+'\n','heading')
                for i,item in enumerate(entries):
                    tag='brief_'+key+str(i)
                    text.insert('end',str(item.get('text',item.get('quote',''))) +'\n',tag)
                    text.insert('end',str(item.get('authority','source statement')).replace('_',' ')+' · '+str(item.get('source_created_at',item.get('created_at','')))[:10]+'\n','meta')
                    if item.get('passage_id'):
                        source=dict(item,role=item.get('speaker',item.get('role','unknown')),citation_id='brief',source_kind='chat')
                        text.tag_bind(tag,'<Button-1>',lambda e,s=source:(win.destroy(),self.panel.open_source(s)))
                        text.tag_configure(tag,foreground=PURPLE,underline=True)
            text.insert('end','\nCoverage\n','heading');coverage=packet.get('coverage',{});text.insert('end',str(coverage.get('sources_total',0))+' source chats · '+str(coverage.get('sources_with_complete_extraction',0))+' extracted · '+str(coverage.get('sources_without_extraction',0))+' awaiting extraction\n','meta')
        text.configure(state='disabled')

    def _destroy(self,event):
        if event.widget is self:
            self._closed=True
            self.core.close()
            if self._after:
                try:self.after_cancel(self._after)
                except tk.TclError:pass
            self._after=None

def recolor(widget):
    palette={'#111b20':BG,'#203039':SURFACE,'#19272e':SURFACE,'#263941':'#252c36','#35474c':'#47515e','#f0e9dc':TEXT,'#a2b3b6':MUTED,'#eda967':PURPLE,'#69b9af':BLUE,'#6dbbb2':MUTED,'#73c8bc':BLUE,'#83d1c5':PURPLE,'#e3ecec':TEXT,'#a9bdc3':MUTED,'#263c43':'#322543','#3c4033':'#49355e','#354b54':'#394452','#4a4939':'#49355e'}
    for option in ('background','foreground','insertbackground','activebackground','activeforeground','selectbackground','selectcolor','highlightbackground'):
        try:
            old=str(widget.cget(option)).lower()
            if old in palette:widget.configure(**{option:palette[old]})
        except (tk.TclError,AttributeError):pass
    for child in widget.winfo_children():recolor(child)

def install(host,top,brand,filters,dates):
    # Keep the notebook and legacy tab APIs, exposing them through top navigation.
    style=ttk.Style(host.window)
    style.layout('Command.TNotebook.Tab',[])
    style.configure('Command.TNotebook',background=BG,borderwidth=0,tabmargins=0)
    host.search_tabs.configure(style='Command.TNotebook')
    top.pack_configure(padx=0,pady=0)
    host.content_split.pack_configure(padx=16,pady=(8,0))
    host.window.configure(bg=BG)
    host.command_center=CommandCenter(host.ask_panel,host,top,brand,filters,dates)
    recolor(host.window)
    try:
        import ctypes
        hwnd=ctypes.windll.user32.GetParent(host.window.winfo_id())
        enabled=ctypes.c_int(1)
        ctypes.windll.dwmapi.DwmSetWindowAttribute(hwnd,20,ctypes.byref(enabled),ctypes.sizeof(enabled))
    except (AttributeError,OSError):pass

    from ai_data_memory.working_memory_runtime import install_panel_memory
    install_panel_memory(host.ask_panel)
