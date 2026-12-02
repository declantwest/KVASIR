"""Offline TeX-style math for the native transcript; no shell or TeX execution."""
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path
import os
import re
import tkinter as tk
from tkinter import font as tkfont

ROOT = Path(__file__).resolve().parent
# Matplotlib must never put its font/config cache in the user's global profile.
os.environ["MPLCONFIGDIR"] = str(ROOT / "cache" / "matplotlib")

@dataclass(frozen=True)
class MathSpan:
    start: int
    end: int
    expression: str
    display: bool

# Consume code first so examples and fenced snippets stay literal.
TOKENS = re.compile(
    r"(?P<code>(?P<fence>`{3,}|~{3,})[^\n]*\n[\s\S]*?(?P=fence)|"
    r"(?P<ticks>`+)[^\n]*?(?P=ticks))"
    r"|(?P<display>\$\$(?P<dd>[\s\S]*?)\$\$|\\\[(?P<bracket>[\s\S]*?)\\\])"
    r"|(?P<inline>\\\((?P<paren>[^\n]*?)\\\)|(?<![\\$])\$(?!\$)(?P<dollar>[^\n$]+?)(?<!\\)\$(?!\$))"
)

def math_spans(text):
    for match in TOKENS.finditer(text):
        if match.group("code") or (match.start() and text[match.start()-1] == "\\"):
            continue
        expression = next((match.group(n) for n in ("dd","bracket","paren","dollar") if match.group(n) is not None), "").strip()
        # Avoid ordinary prices such as "$5 and $10".
        if not expression or len(expression) > 2000:
            continue
        if match.group("dollar") and re.match(r"^\d[\d,.]*\s+\w", expression):
            continue
        yield MathSpan(match.start(), match.end(), expression, bool(match.group("display")))

@lru_cache(maxsize=128)
def render_math(expression, size, dpi, color):
    from io import BytesIO
    from PIL import Image
    from matplotlib import rc_context
    from matplotlib.font_manager import FontProperties
    from matplotlib.mathtext import math_to_image
    # Mathtext implements math notation, never document commands or external files.
    # Local models sometimes emit JSON-escaped commands in otherwise plain math.
    # Normalize only the rendering copy, inside an already detected math span.
    # Leave bare double backslashes (TeX row separators) alone.
    expression = re.sub(r"(?<!\\)\\\\(?=[A-Za-z{},;!: ])", r"\\", expression)
    aliases = {"le": "leq", "ge": "geq", "ne": "neq",
               "dfrac": "frac", "tfrac": "frac"}
    expression = re.sub(r"\\([A-Za-z]+)",
                        lambda m: "\\" + aliases.get(m[1], m[1]), expression)
    expression = re.sub(r"\\(?:displaystyle|textstyle)\b", "", expression)
    output = BytesIO()
    with rc_context({"savefig.transparent": True, "text.usetex": False}):
        math_to_image("$" + expression + "$", output,
                      prop=FontProperties(size=size, math_fontfamily="dejavusans"),
                      dpi=dpi, format="png", color=color)
    output.seek(0)
    image = Image.open(output).convert("RGBA")
    if image.width > 16000 or image.height > 4000:
        raise ValueError("Equation too large")
    return image.copy()

class TranscriptMath:
    def __init__(self, widget):
        self.widget = widget
        self.entries = []
        self.serial = 0
        self.pending = None
        self.widget.bind("<Configure>", self._schedule_resize, add="+")
        self.widget.bind("<<Copy>>", self._copy, add="+")
        self.widget.bind("<Destroy>", self._destroy, add="+")

    def _copy(self, event=None):
        # Tk's default copy omits elided text; include original math source.
        try:
            content = self.widget.get("sel.first", "sel.last")
        except tk.TclError:
            return "break"
        self.widget.clipboard_clear()
        self.widget.clipboard_append(content)
        return "break"

    def _settings(self):
        font = tkfont.Font(font=self.widget.cget("font"))
        size = abs(font.actual("size"))
        dpi = float(self.widget.winfo_fpixels("1i"))
        return size, round(dpi), self.widget.cget("fg")

    def _photo(self, expression, display):
        from PIL import Image, ImageTk
        size, dpi, color = self._settings()
        image = render_math(expression, size + (2 if display else 0), dpi, color)
        available = max(80, self.widget.winfo_width() - 32)
        if image.width > available:
            image = image.copy()
            image.thumbnail((available, max(300, image.height)), Image.Resampling.LANCZOS)
        return ImageTk.PhotoImage(image, master=self.widget)

    def render(self, start, end):
        text = self.widget.get(start, end)
        spans = list(math_spans(text))[:64]
        state = self.widget.cget("state")
        self.widget.configure(state="normal")
        try:
            # Reverse order keeps all offsets stable. Raw source is hidden, never removed.
            for span in reversed(spans):
                try:
                    photo = self._photo(span.expression, span.display)
                except Exception:
                    continue  # Malformed/unsupported notation stays readable.
                self.serial += 1
                tag = "math_source_" + str(self.serial)
                begin = self.widget.index(f"{start}+{span.start}c")
                finish = self.widget.index(f"{start}+{span.end}c")
                self.widget.tag_configure(tag, elide=True)
                self.widget.tag_add(tag, begin, finish)
                name = self.widget.image_create(finish, image=photo, align="center", padx=3)
                self.entries.append((name, span.expression, span.display, photo))
        finally:
            self.widget.configure(state=state)

    def refresh(self):
        self.pending = None
        updated = []
        for name, expression, display, old_photo in self.entries:
            try:
                photo = self._photo(expression, display)
                self.widget.image_configure(name, image=photo)
                updated.append((name, expression, display, photo))
            except Exception:
                updated.append((name, expression, display, old_photo))
        self.entries = updated

    def _schedule_resize(self, event=None):
        if self.pending:
            self.widget.after_cancel(self.pending)
        self.pending = self.widget.after(180, self.refresh)

    def clear(self):
        self.entries.clear()
        for tag in self.widget.tag_names():
            if tag.startswith("math_source_"):
                self.widget.tag_delete(tag)

    def _destroy(self, event):
        if event.widget == self.widget and self.pending:
            self.widget.after_cancel(self.pending)
            self.pending = None
