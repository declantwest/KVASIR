# Local voice conversation in KVASIR

Implemented November 8, 2026. The sole installation is C:/Users/Example/Desktop/AI_Data_Memory.

## Use

Open the existing Desktop K.V.A.S.I.R shortcut, then select Conversation. Conversation and original sources appear side by side so microphone controls leave room for the transcript. Older running windows must be closed and reopened to load changed modules.

1. Click **Talk to KVASIR**. Wait for **Listening** before speaking.
2. Click **Finish recording**. Transcription runs locally.
3. Review the recognized words in the question box, edit as needed, then press **Ask** or Enter. Existing typed words are preserved; recognition appends to the draft. Nothing is sent automatically.
4. KVASIR uses the same project/type/date scope, conversation history and grounded answer engine for typed and spoken questions. A successful complete answer is spoken when **Speak replies** is checked.
5. **Replay** speaks the latest successful answer. **Stop speaking** stops playback or synthesis. Uncheck **Speak replies** for silent replies; manual Replay remains available.
6. **Cancel recording** discards microphone input. Clicking the main recording button while it is still loading also cancels. Recordings have a 60-second limit.

Starting microphone input stops and suspends reply audio. Ask/Replay are unavailable during input, and Talk is unavailable during answer generation. New chat, scope changes, resume, unload and normal app close stop/cancel appropriate audio work. Failures leave typed chat and source reading available.

## Selected voice and personality

The accepted original British voice uses local Kokoro v1.0 with 55% bm_george, 25% am_fenrir and 20% am_michael, British English phonemization, and an explicit KVASIR pronunciation target of **KVAHSS-ir**. Runtime synthesis uses a default speed of 0.98 and short sentence pauses. These are stock voice presets, without actor voice cloning.

The existing answer prompt specifies relaxed confidence, playful banter and dry sarcasm, with friendly teasing rather than belittling remarks. Useful answers, honest uncertainty and evidence/citation rules take priority. Serious or distressed contexts get calmer delivery. This is a generation instruction, not a guaranteed emotional speech-control feature. Fixed no-evidence guidance and deterministic project-tool answers may not exhibit the personality.

Readable prose is sent to speech; citations, raw web URLs, fenced code and formatting remain on screen. Full text and clickable original sources are preserved. Long speech is bounded and the user is told the remainder is on screen.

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

## Verification and limitations

Automated results are in data/voice-integration-acceptance/. Unit/widget integration checks cover stale requests, cancellation, failed answers, transcript review, typed draft preservation, scope resets, citations and cleanup. Native local inference verified reuse of one loaded speech worker and cancellation. An actual microphone was opened for a bounded RAM-only ambient capture and released; offline recognition of the audition WAV was coherent but heard the proper name KVASIR as "classier". Human speaking quality has not been evaluated, and names may require edits.

A fresh actual GUI is checked separately from mocked widgets. A temporary GUI check launched with the test .venv interpreter failed for missing PIL; using the verified Desktop shortcut's bundled runtime resolves that mismatch. This did not require installing Pillow.

There is no wake word, continuous listening, automatic send, or voice-triggered app-action system in this milestone. Existing retrieval/generation delays still apply. Force-kill/crash cleanup is outside normal-exit acceptance.

## Backup and rollback

Pre-integration app/config backup:
backups/voice-integration-20261108T222245Z/application.zip
SHA-256: 58d5564a0f88a3f90edd9ea0a6f10ad4e164548a3c9b6b4ab1103a44c1c0e682

The adjacent manifest records all 106 source/config members and hashes. The archive excludes the database, large model weights and dependencies. For application-only rollback, close KVASIR, preserve the current changed files, verify the archive hashes, and restore only changed existing application modules from that archive. The added voice modules/models can remain inert if the original desktop_ask.py is restored. Do not replace the live memory database to undo voice features.


## Final application acceptance

The final bundled-runtime app was checked with a live generated answer and automatic speech, Talk stopping speech, listening/transcribing/ready status transitions, no automatic submission, Resume last, citation navigation, Archive, and Connections. The new side-by-side Conversation/source layout leaves approximately 281 logical pixels of visible transcript at the checked default window size. No new callback error was observed. Prior test windows closed normally and the final updated app was left open on Conversation.

The final automated suite passed 95 checks with no failures, errors or skips. Repeated short-lived Tk test windows emitted ThemeChanged teardown warnings; the actual application callback log did not gain a new error. The standalone graph-rendering harness was corrected to select Connections before measuring that previously hidden canvas; its graph/source/resizing/clearance checks then passed.

A separate memory-recall failure was observed: "What voice did I choose for KVASIR?" missed the latest British selection and referred to older Nordic evidence. This was not counted as a correct recall result. The voice backend itself uses the configured British blend above. Fixing retrieval coverage is separate from the completed speech integration.

Full acceptance details: data/voice-integration-acceptance/report.json.


## November 9 refinement: latency, spoken math, source placement

Three dedicated issue agents prepared the changes; the coordinating agent applied them and an independent agent checked the app.

- Model-only JSON now omits opaque internal record identifiers and compacts whitespace. Full original source records, passage/revision IDs for navigation, source text, authority, dates and verification disclosures are retained. Model selection, retrieval source limits and the 512-token answer cap are unchanged.
- A paired ABBA timing probe on the saved Green's theorem question reduced model input from 2746 to 2011 tokens. Mean first-token time after model readiness was 8.569 seconds before and 5.806 seconds after (32.24% lower in this four-run probe). This excludes loading/retrieval and uses 64 output tokens; it is not a guarantee for full-answer latency or an answer-quality evaluation. Cold startup and long replies still take time.
- Numeric-only stage measurements are retained in logs/answer-timing.jsonl and AnswerEngine.last_timings. Question and answer text are not logged there.
- Speech converts supported simple LaTeX to readable words. Unsupported complex formulas are referred to as "equation shown on screen" instead of reading control sequences. Currency, Windows paths and surrounding prose are preserved. Original on-screen math stays intact, and Resume last now applies math/format rendering too.
- Source titles, metadata, excerpts and source counts are no longer appended to conversation. A compact scrollable list appears under SOURCE / ORIGINAL RECORD above the full original viewer. Small inline citation labels remain clickable. Selecting a list item opens its exact passage/revision; streaming does not replace the source currently being read.
- New chat/scope changes clear the source list; Resume repopulates it. Archive record viewing remains independent.

Acceptance reports, the native speech sample, readable Green's theorem speech text and detailed timings are in data/voice-refinement-acceptance/. Final regression suite: 133 passed, zero failures/errors/skips. The final GUI checked resumed rendered equations, right-only source cards, exact source navigation, Replay, Talk interrupting speech, recording/transcription/ready controls and no automatic submission. Microphone capture used ambient silence, so human recognition quality is not newly certified.

Backup before these refinements: backups/voice-refinement-20261109T024916Z/application.zip and adjacent manifest (95 verified members). This backup retains the prior working voice integration. Application-only rollback can restore the changed existing modules; added desktop_sources.py/math_speech.py can remain inert. Preserve the current memory database.

The final updated app was left open on Conversation. Older running windows must be reopened to load the changes.
