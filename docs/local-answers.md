# Local answers in KVASIR

Update November 8, 2026: local speech, microphone transcription and the selected personality are now integrated. See [voice-conversation.md](voice-conversation.md) for current controls, verification, limitations and rollback. The original November 6 milestone details below are historical.

Installed November 6, 2026 (America/New_York). The sole installation remains C:/Users/Example/Desktop/AI_Data_Memory. This milestone adds local text conversation toward the user's JARVIS-style assistant goal.

## Use

1. Close an older KVASIR window and reopen the existing Desktop shortcut.
2. Choose the project, memory type, and optional message dates above the tabs.
3. Select **Ask KVASIR**, enter a question, and press **Ask** or Enter.
4. The first supported question loads the local model; later questions reuse it. No-source questions return guidance without loading a model.
5. Answers stream into the conversation. Select **[S1]** or another source link to read its original passage and exact stored source revision in the existing reading panel.
6. Ask follow-ups such as 'Explain that further.' **Stop** interrupts work; partial stopped text is excluded from follow-up context. **New conversation** clears the panel's context. Changing project/type/date starts a new conversation.
7. **Unload model** releases the owned model process. A later Ask loads it again. Closing KVASIR cancels work and closes the owned process on normal exit. A hard crash/force-kill is outside the normal-exit acceptance check.

## Configuration and performance

The active default is the official Qwen3-8B Q4_K_M model using the Intel Arc Vulkan backend, with CPU fallback if GPU startup fails. Both 4B (2.50 GB) and 8B (5.03 GB) candidates are installed with pinned revisions and verified publisher SHA-256 values. The 8B provided citations on the real-memory development questions where the 4B omitted them. This comparison is not a held-out general accuracy benchmark.

Initial 8B native answers with a larger evidence packet took approximately 21-30 seconds. The smaller evidence packet plus in-memory prefix reuse produced a 21.83-second first answer and 6.50-second follow-up in the real-memory comparison. First loading and new topics take longer than repeated context. Final native measurements are in data/local-answer-acceptance.json. Timings vary with system load and prompt length; the small synthetic benchmark timings are not full-workflow promises.

models/generation-model.json records the active model, context size (8192), backend and candidates. models/generation-runtime.json records portable llama.cpp b12177 paths and hashes under runtime/llama.cpp/b12177. Models stay under models/Qwen3-4B-GGUF and models/Qwen3-8B-GGUF. Temporary files/caches remain under cache, and operational logs under logs. Runtime working memory exceeds file size; CPU working-set figures exclude GPU shared-memory accounting.

## Local operation and evidence

Generation reads local GGUF files and uses an authenticated per-process service bound to 127.0.0.1, explicit offline mode, and a disabled web UI. This milestone has no cloud-generation provider or automatic remote download during answering. Installation downloads required internet. A strict network-denied CLI test stalled in this environment and was canceled, so hard-network-isolation verification is not claimed. Offline settings, local-file loading and successful local CPU/Vulkan inference were checked separately.

The answer layer supplies at most four sources within a 6000-character evidence budget and bounded recent conversation. Original source links retain full passages; excerpts sent to the model can be truncated. Sources preserve dates, roles, revision IDs, partial-capture flags and recorded claim status. New active corrections take priority when claim lists are bounded, and omissions are disclosed. Unknown evidence produces an insufficiency response. Retrieval scores are not verification.

Generated answers can be wrong. Citations locate supplied passages and do not establish that every generated claim is supported. Missing or unrecognized citations produce warnings. Conversation in this initial panel is in memory, cleared on close, and not automatically indexed as independent evidence. Voice, app actions and proactive monitoring are later milestones.

## Troubleshooting and reversible disable

If generation fails, use Search results and the original-source reader. Inspect the panel status and logs/local-generation.log. Integrity mismatches fail explicitly rather than downloading replacements. Stop may terminate the owned server to guarantee cancellation; the next Ask then reloads it.

To disable local model loading, close KVASIR and rename models/generation-model.json to models/generation-model.disabled.json within the same folder. Reopen and use search; Ask reports missing configuration. To re-enable, close KVASIR and restore the filename. Keep the model files.

## Recovery

The pre-change application archive is backups/local-generation-prechange-20261106T1408/application.zip, with member hashes in its adjacent manifest.json. Its archive SHA-256 is 755ca57a378964133d0279fb7829c4b58fbc38d752a9edd81ba74438f8135e7e. All 367 archived members were hash-verified. A supplementary source snapshot is backups/pre-local-answers-source-20261106T1404/source.zip.

The committed database bundle is backups/recovery/recovery-2026-11-06T140400.981207_0000-cfb8c6f3.zip, SHA-256 c71447b0d1ed9bee97be2da74e24f71aa830de2bf447d643a6e9a2fccefbd5b2. The restore drill passed integrity, foreign-key and FTS checks and verified 217 archived members. Its report is evaluations/recovery-drills/drill-2026-11-06T140412.141685_0000.json.

Prefer application-only rollback: close KVASIR, preserve current application files separately, verify archive/member hashes and restore changed existing modules from application.zip: kvasir_desktop.py, run_review.py and ai_data_memory/local_search.py. The original desktop module does not import desktop_ask.py, so the new files and models can remain inert. Keep current data/memory.sqlite and capture journals. No database schema migration was needed.

Do not replace the database merely to remove local answers: the older snapshot predates later captured chats. Use database recovery only for a separately diagnosed problem, after preserving current data and reviewing the loss window. Keep recovery archives and all restore staging inside the Desktop installation.
