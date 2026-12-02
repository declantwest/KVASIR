"""Rounded views of the same Tk transcript, including its source tags and math."""
import tkinter as tk
from tkinter import ttk

from desktop_widgets import RoundedFrame


class TranscriptPeer(tk.Text):
    def __init__(self, parent, transcript, **options):
        # A Text peer shares the source's characters, tags, and inline images.
        self._setup(parent, {})
        self.tk.call(str(transcript), 'peer', 'create', self._w,
                     *self._options(options))


class ChatBubbles(tk.Frame):
    COLORS = {
        'user': ('#0d303d', '#4ce3f1'),
        'assistant': ('#251d44', '#a681ee'),
        'meta': ('#122135', '#31516a'),
    }

    def __init__(self, parent, transcript, background):
        super().__init__(parent, bg=background)
        self.transcript = transcript
        self.background = background
        self._peers = {}
        self._refresh_id = None
        self._scroll_target = None
        self._scroll_id = None
        self.bind('<Destroy>', self._destroy, add='+')
        self.canvas = tk.Canvas(self, bg=background, highlightthickness=0, bd=0)
        scrollbar = ttk.Scrollbar(self, orient='vertical', command=self.canvas.yview)
        scrollbar.pack(side='right', fill='y')
        self.canvas.pack(side='left', fill='both', expand=True)
        self.canvas.configure(yscrollcommand=scrollbar.set)
        self.stack = tk.Frame(self.canvas, bg=background)
        self._window = self.canvas.create_window(0, 0, window=self.stack, anchor='nw')
        self.canvas.bind('<Configure>', self._resize)
        self.stack.bind('<Configure>', self._scroll_region)
        self._bind_scroll(self.canvas)
        self._bind_scroll(self.stack)

    def _bind_scroll(self, widget):
        widget.bind('<MouseWheel>', self._wheel)

    def _wheel(self, event):
        self.canvas.yview_scroll(-int(event.delta / 120) * 3, 'units')
        return 'break'

    def _resize(self, event):
        self.canvas.itemconfigure(self._window, width=max(1, event.width))
        self.refresh()

    def _scroll_region(self, _event=None):
        self.canvas.configure(scrollregion=self.canvas.bbox(self._window))
        if self._scroll_target is not None and self._scroll_id is None:
            self._scroll_id = self.after(40, self._scroll_to_target)

    def _scroll_to_target(self):
        self._scroll_id = None
        if self._scroll_target == 'end':
            self.canvas.yview_moveto(1.0)
        elif self._scroll_target is not None and self._scroll_target in self._peers:
            card = self._peers[self._scroll_target][0]
            self.canvas.yview_moveto(card.winfo_y() / max(1, self.stack.winfo_height()))
        self._scroll_target = None

    def _destroy(self, event):
        if event.widget is self:
            for job in (self._refresh_id, self._scroll_id):
                if job is not None:
                    self.after_cancel(job)

    def refresh(self, *, follow=False, answer_start=None):
        if answer_start is not None:
            self._scroll_target = int(self.transcript.index(answer_start).split('.')[0]) - 1
        elif follow and self._scroll_target is None and self.canvas.yview()[1] >= 0.97:
            self._scroll_target = 'end'
        if self._refresh_id is None:
            self._refresh_id = self.after_idle(self._render)

    def _sections(self):
        t = self.transcript
        if not t.get('1.0', 'end-1c').strip():
            return []
        headings = {}
        for role in ('user', 'assistant'):
            ends = t.tag_ranges(role)[1::2]
            for end in ends:
                line = int(str(end).split('.')[0]) - 1
                if line > 0:
                    headings[line] = role
        if 1 not in headings and t.get('1.0', f'{min(headings, default=2)}.0').strip():
            headings[1] = 'meta'
        rows = sorted(headings.items())
        return [(line, rows[i + 1][0] if i + 1 < len(rows) else 0, role)
                for i, (line, role) in enumerate(rows)]

    def _render(self):
        self._refresh_id = None
        sections = self._sections()
        for line in self._peers.keys() - {section[0] for section in sections}:
            self._peers.pop(line)[0].destroy()
        width = self.canvas.winfo_width()
        font = self.transcript.cget('font')
        for line, end, role in sections:
            if line in self._peers and self._peers[line][2] != role:
                self._peers.pop(line)[0].destroy()
            if line not in self._peers:
                fill, edge = self.COLORS[role]
                card = RoundedFrame(self.stack, background=self.background,
                                    fill=fill, padding=9, radius=22, stretch=True, height=54)
                card.border = edge
                peer = TranscriptPeer(card.body, self.transcript, startline=line,
                                      endline=end, bg=fill, fg='#f1f4f8',
                                      selectbackground='#445a83', selectforeground='#ffffff',
                                      font=font, wrap='word', state='disabled',
                                      relief='flat', bd=0, highlightthickness=0,
                                      padx=7, pady=2, width=1, height=1, spacing1=2)
                peer.pack(fill='both', expand=True)
                self._bind_scroll(peer)
                self._bind_scroll(card)
                self._peers[line] = (card, peer, role)
            card, peer, _ = self._peers[line]
            if int(peer.cget('endline') or 0) != end:
                peer.configure(endline=end)
            if peer.cget('font') != font:
                peer.configure(font=font)
            left, right = (20, 3) if role == 'user' else (3, 20)
            card.pack(fill='x', padx=(left, right), pady=(4, 4))
            body_width = max(1, width - left - right - 2 * card.padding)
            # Wait for Tk to apply the resized width before measuring wrapped text.
            if peer.winfo_width() != body_width and width > 1:
                peer.bind('<Configure>', lambda _e, c=card, p=peer: self._size_card(c, p))
            else:
                self._size_card(card, peer)
        self._scroll_region()

    @staticmethod
    def _size_card(card, peer):
        if peer.winfo_width() <= 1:
            return
        height = peer.tk.call(str(peer), 'count', '-update', '-ypixels', '1.0', 'end')
        requested = max(48, int(height) + 2 * card.padding + 4)
        if int(card.cget('height')) != requested:
            card.configure(height=requested)
