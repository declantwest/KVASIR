"""Bounded off-thread loading of local core animation frames. No Tk calls."""
from pathlib import Path
from collections import OrderedDict
import threading
import math
from PIL import Image

FRAME_COUNT=128
ASSETS=Path(__file__).resolve().parent/'explorer/core-animation-v2'
class FrameLoader:
    def __init__(self,assets=ASSETS,fallback=None):
        self.assets = Path(assets) if assets is not None else None
        self.fallback = fallback
        self._condition=threading.Condition();self._pending=None;self._result=None
        self._closed=False;self._thread=None;self._cache=OrderedDict();self._last=None;self.error=None
    def request(self, position, size, energy=0.0):
        position = (round(position * 32) / 32) % FRAME_COUNT
        key = (position, max(80, min(1024, int(size))))
        if energy:
            key += (max(0.0, min(1.0, energy)),)
        with self._condition:
            if self._closed or key==self._last:return
            self._last=key;self._pending=key
            if self._thread is None:
                self._thread=threading.Thread(target=self._run,name='KVASIR-core-frames',daemon=True);self._thread.start()
            self._condition.notify()
    def poll(self):
        with self._condition:
            result,self._result=self._result,None
            return None if self._closed else result
    def _base(self, index):
        base=self._cache.pop(index,None)
        if base is None:
            path = self.assets / f'{index:03d}.png' if self.assets is not None else None
            if path is not None and path.is_file():
                with Image.open(path) as image:
                    base = image.convert('RGB')
            elif self.fallback is not None:
                base = self.fallback(480, index * math.tau / FRAME_COUNT, .6)
            else:
                raise FileNotFoundError(path or 'No animation frame source configured')
        self._cache[index]=base
        while len(self._cache)>16:self._cache.popitem(last=False)
        return base

    def _load(self, position, size, energy=0.0):
        index = math.floor(position)
        frame = self._base(index)
        fraction = position - index
        if fraction:
            following = self._base((index + 1) % FRAME_COUNT)
            frame = Image.blend(frame, following, fraction)
        expanded = size + round(size * 0.075 * energy)
        if frame.size != (expanded, expanded):
            frame = frame.resize((expanded, expanded), Image.Resampling.BILINEAR)
        if expanded != size:
            inset = (expanded - size) // 2
            frame = frame.crop((inset, inset, inset + size, inset + size))
        return frame
    def _run(self):
        while True:
            with self._condition:
                self._condition.wait_for(lambda:self._closed or self._pending is not None)
                if self._closed:return
                request = self._pending
                self._pending = None
            try:
                image = self._load(*request)
                index, size = request[:2]
                with self._condition:
                    if self._closed:return
                    self._result=(index,size,image);self.error=None
            except Exception as exc:
                with self._condition:
                    if self._closed:return
                    self.error=str(exc)
    def close(self):
        with self._condition:
            self._closed=True;self._pending=None;self._result=None;self._condition.notify_all()
