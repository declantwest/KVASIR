# Local voice conversation in KVASIR

## Use

Open the existing Desktop K.V.A.S.I.R shortcut, then select Conversation. Conversation and original sources appear side by side so microphone controls leave room for the transcript.

1. Click **Talk to KVASIR**. Wait for **Listening** before speaking.
2. Click **Finish recording**. Transcription runs locally.
3. Review the recognized words in the question box, edit as needed, then press **Ask** or Enter. Existing typed words are preserved; recognition appends to the draft. Nothing is sent automatically.
4. KVASIR uses the same project/type/date scope, conversation history and grounded answer engine for typed and spoken questions. A successful complete answer is spoken when **Speak replies** is checked.
5. **Replay** speaks the latest successful answer. **Stop speaking** stops playback or synthesis. Uncheck **Speak replies** for silent replies; manual Replay remains available.
6. **Cancel recording** discards microphone input. Clicking the main recording button while it is still loading also cancels. Recordings have a 60-second limit.

Starting microphone input stops and suspends reply audio. Ask/Replay are unavailable during input, and Talk is unavailable during answer generation. New chat, scope changes, resume, unload and normal app close stop/cancel appropriate audio work. Failures leave typed chat and source reading available.

## What KVASIR reads aloud

The default Kokoro voice reads supported equations in plain language. Citations, raw links, and code remain available in the transcript. Long replies may be shortened for playback.

## Local components

- App runtime and Desktop shortcut: runtime/python/pythonw.exe -B launch_kvasir.py --ask. The separate .venv test runtime is not the GUI launcher and does not have Pillow.
- Speech adapter: ai_data_memory/voice_service.py.
- Persistent speech worker: runtime/voice-preview/voice_worker.py.
- Audio/transcription runtime: runtime/voice-preview/Scripts/python.exe.
- Speech models: models/voice-preview/kokoro/kokoro-v1.0.onnx and voices-v1.0.bin.
- Recognition: Vosk 0.3.45; microphone: sounddevice 0.5.3.
- Recognition model: models/voice-input/vosk-model-small-en-us-0.15. Installation source and SHA-256 are recorded in models/voice-input/installation.json.
- Tk controls: desktop_voice.py and desktop_voice_input.py, wired into desktop_ask.py.

Model downloads were installation-only. Normal synthesis and recognition load explicit local files without cloud services or automatic model downloads. Microphone PCM stays in the owned input worker's memory and is not saved. Transcript text enters the existing conversation flow only after review and submission. Normal conversation persistence is unchanged.

The speech model is loaded lazily and reused between replies. Stop during synthesis terminates the owned speech worker to cancel promptly; a later request reloads it. Stopping playback keeps an idle loaded worker. A fresh recognition worker per recording owns microphone capture, releasing it on finish, cancellation or normal close.

Temporary reply WAVs stay under cache/voice/<session>/ and are deleted after playback/cancellation. Speech errors go to logs/local-voice.log. All local models, caches, logs, reports and backups stay inside the Desktop installation. No global Python or Codex settings were changed.

