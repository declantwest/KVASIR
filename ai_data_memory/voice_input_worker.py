"""Owned offline microphone worker. PCM stays in RAM and transcripts go to stdout."""
import argparse, json, queue, sys, threading, time, wave
def emit(kind, **fields):
    print(json.dumps(dict(type=kind, **fields), ensure_ascii=False), flush=True)
def recognize(model, blocks, rate):
    from vosk import KaldiRecognizer
    rec = KaldiRecognizer(model, rate)
    parts = []
    for block in blocks:
        if rec.AcceptWaveform(block):
            text = json.loads(rec.Result()).get('text','').strip()
            if text: parts.append(text)
    final = json.loads(rec.FinalResult()).get('text','').strip()
    if final: parts.append(final)
    return ' '.join(parts)
def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--model', required=True)
    parser.add_argument('--max-seconds', type=float, default=60)
    parser.add_argument('--transcribe-wav')
    parser.add_argument('--probe', action='store_true')
    args = parser.parse_args()
    if args.probe:
        import sounddevice as sd
        info = sd.query_devices(kind='input')
        emit('input_probe', device=info['name'], sample_rate=info['default_samplerate'], channels=info['max_input_channels'])
        return
    finish = threading.Event(); cancel = threading.Event()
    def commands():
        for line in sys.stdin:
            try: command = json.loads(line).get('command')
            except (ValueError, AttributeError): continue
            if command == 'finish': finish.set()
            elif command in ('cancel','close'): cancel.set(); finish.set(); return
        cancel.set(); finish.set()
    if not args.transcribe_wav: threading.Thread(target=commands, daemon=True).start()
    from vosk import Model, SetLogLevel
    SetLogLevel(-1)
    model = Model(args.model)
    if args.transcribe_wav:
        with wave.open(args.transcribe_wav,'rb') as wav:
            if wav.getnchannels()!=1 or wav.getsampwidth()!=2: raise RuntimeError('Smoke audio must be mono 16-bit PCM')
            rate = wav.getframerate(); blocks = []
            while True:
                block = wav.readframes(8000)
                if not block: break
                blocks.append(block)
        emit('transcript', text=recognize(model, blocks, rate)); emit('input_status', state='ready', text='Ready'); return
    if cancel.is_set():
        emit('input_status', state='ready', text='Recording cancelled'); return
    if finish.is_set():
        emit('input_status', state='ready', text='Ready · recording ended before microphone opened'); return
    import sounddevice as sd
    info = sd.query_devices(kind='input')
    if info['max_input_channels'] < 1: raise RuntimeError('No default microphone is available')
    rate = int(info['default_samplerate'])
    audio_queue = queue.Queue(maxsize=64); audio_error = threading.Event()
    def callback(indata, frames, timing, status):
        if status: audio_error.set()
        try: audio_queue.put_nowait(bytes(indata))
        except queue.Full: audio_error.set()
    blocks = []; duration = max(1.0, min(args.max_seconds, 60.0))
    if finish.is_set() or cancel.is_set():
        emit('input_status', state='ready', text='Ready · recording ended before microphone opened'); return
    with sd.RawInputStream(samplerate=rate, blocksize=max(256,int(rate*.1)), dtype='int16', channels=1, callback=callback):
        emit('input_status', state='listening', text='Listening · click Finish recording when done')
        deadline = time.monotonic()+duration; total_bytes = 0
        while not finish.is_set() and not cancel.is_set() and time.monotonic()<deadline:
            if audio_error.is_set(): raise RuntimeError('Microphone audio overflowed; please try again')
            try: block = audio_queue.get(timeout=.1)
            except queue.Empty: continue
            blocks.append(block); total_bytes += len(block)
            if total_bytes >= rate*2*duration: break
    if cancel.is_set():
        emit('input_status', state='ready', text='Recording cancelled'); return
    if audio_error.is_set(): raise RuntimeError('Microphone audio overflowed; please try again')
    while True:
        try: blocks.append(audio_queue.get_nowait())
        except queue.Empty: break
    emit('input_status', state='transcribing', text='Transcribing locally…')
    text = recognize(model, blocks, rate) if blocks else ''
    if text: emit('transcript', text=text)
    emit('input_status', state='ready', text='Ready · review the transcript before sending' if text else 'Ready · no speech detected; try again')
if __name__ == '__main__':
    try: main()
    except Exception as exc:
        emit('input_error', text='Microphone/transcription unavailable: '+str(exc))
        emit('input_status', state='ready', text='Ready · typed chat remains available')
