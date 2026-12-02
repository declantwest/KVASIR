# Local answers in KVASIR

See [voice conversation](voice-conversation.md) for microphone and playback controls.

## Use

1. Open KVASIR from the Desktop shortcut.
2. Choose the project, memory type, and optional message dates above the tabs.
3. Select **Conversation**, enter a question, and press **Ask** or Enter.
4. The first supported question loads the local model; later questions reuse it. No-source questions return guidance without loading a model.
5. Answers stream into the conversation. Select **[S1]** or another source link to read its original passage and exact stored source revision in the existing reading panel.
6. Ask follow-ups such as 'Explain that further.' **Stop** interrupts work; partial stopped text is excluded from follow-up context. **New conversation** clears the panel's context. Changing project/type/date starts a new conversation.
7. **Unload model** releases the owned model process. A later Ask loads it again. Closing KVASIR cancels work and closes the owned process on normal exit. A hard crash/force-kill is outside the normal-exit acceptance check.

## Configuration and performance

The generation settings are stored in models/generation-model.json. Model files live under the local models directory.

## Local operation and evidence

Generation reads local GGUF files and uses an authenticated per-process service bound to 127.0.0.1, explicit offline mode, and a disabled web UI. This milestone has no cloud-generation provider or automatic remote download during answering. Installation downloads required internet. A strict network-denied CLI test stalled in this environment and was canceled, so hard-network-isolation verification is not claimed. Offline settings, local-file loading and successful local CPU/Vulkan inference were checked separately.

The answer layer supplies at most four sources within a 6000-character evidence budget and bounded recent conversation. Original source links retain full passages; excerpts sent to the model can be truncated. Sources preserve dates, roles, revision IDs, partial-capture flags and recorded claim status. New active corrections take priority when claim lists are bounded, and omissions are disclosed. Unknown evidence produces an insufficiency response. Retrieval scores are not verification.

Generated answers can be wrong. Citations locate supplied passages and do not establish that every generated claim is supported. Missing or unrecognized citations produce warnings. Saved conversations can be reopened with **Resume last**.

## Troubleshooting and reversible disable

If generation fails, use Search results and the original-source reader. Inspect the panel status and logs/local-generation.log. Integrity mismatches fail explicitly rather than downloading replacements. Stop may terminate the owned server to guarantee cancellation; the next Ask then reloads it.

To disable local model loading, close KVASIR and rename models/generation-model.json to models/generation-model.disabled.json within the same folder. Reopen and use search; Ask reports missing configuration. To re-enable, close KVASIR and restore the filename. Keep the model files.

