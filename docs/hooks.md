# Automatic project observation

Codex project hooks can send prompt and completed reply text to the local KVASIR database through run_hook.py. The checkout contains the handler. Enable host-specific hook definitions in the client project before starting capture.

## Enable in Codex

Configure SessionStart, UserPromptSubmit and Stop to launch the absolute paths to runtime/python/python.exe and run_hook.py, with -B before the script path. Start a fresh Codex session and review and trust the hook definitions in the client.

Open a fresh chat in the project and send a distinctive sentence. After its
reply, search that sentence with `memory.ps1 search` and inspect its passages.
Confirm both user and assistant roles and source URI `codex-thread:<session-id>`.
The `hook_sessions` and `hook_messages` tables in the existing memory database
provide capture checkpoints. A launch or handler failure produces a visible
system message; it does not block the chat.

## Events and evidence

- `SessionStart`: register the session and supply memory usage guidance.
- `UserPromptSubmit`: retrieve up to three project matches with a 6,000-character
  retrieval budget before storing the submitted prompt.
- `Stop`: store the documented `last_assistant_message`, when available.

Capture is keyed by session, turn, and role. Distinct user prompts delivered within one host turn receive stable variant IDs, so steering messages do not overwrite the initial request. Exact repeated prompts deduplicate within that host turn. Completed replies attach to its latest user variant; corrected assistant text replaces that reply while previous imported source versions remain immutable. SQLite serializes updates from concurrent chats. Source versions use
the distinct `codex-hook` provider so they do not overwrite connector imports.
The default workspace uses the memory-system project. Explicit roots in connections.json can route captures to other projects. Imported text is searchable and remains unverified.

Only documented event text is collected. Transcripts, tools, attachments,
interrupted partial assistant output, pre-install history and fork ancestry are
not collected. Sources explicitly retain partial-coverage metadata. This avoids
relying on the unstable transcript file format. No previous history is implied
by a session resume or fork.

## Scope and disable

The handler accepts its default workspace and explicitly registered roots. Hosted chats and unregistered projects are outside this capture flow.

Disable the project hooks in the hook browser or remove these three entries
from the root `.codex/hooks.json`, then start a new session. Saved history remains.
The launcher points to absolute paths on this machine; moving the folder requires
updating the config and trusting its new definition.

## Capture health and expanded retrieval

`memory.ps1 status` now reports last prompt/reply/retrieval observations, pending
extraction, partial coverage, checkpoint inconsistencies, and recent failures or
retries. Hook prompts use evidence expansion and original-passage fallback.
Metadata-only launcher journals remain available during SQLite lock failures.
A health report cannot prove that every host event was
delivered; the fresh-chat acceptance check is recorded separately.
