# Automatic project observation

Installed November 3, 2026 for the local Back Memory project. The project-root
`.codex/hooks.json` launches the existing bundled Python runtime directly with
`-B` and `AI_Data_Memory/run_hook.py`. No schedule or extra server
is used. No global settings are changed.

## Enable in Codex

Start/reload a local Codex session in Back Memory. The project configuration
must be trusted. Codex requires review and trust of each new hook definition;
use `/hooks` in the CLI to review and trust the project hooks. Installation is
not evidence of trust or live event delivery. Hooks are enabled in the installed
CLI feature list, version `0.165.0-alpha.1.2`.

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
Back Memory captures join the existing `memory-system` project. Explicit roots
in `connections.json` select their own existing project, including Market Lens.
Imported content
is searchable and updates the existing catalog/map. Maintenance queues unverified
knowledge candidates; reviewed compact knowledge records still require deliberate
extraction. No source text is executed, and no verification status is upgraded.

Only documented event text is collected. Transcripts, tools, attachments,
interrupted partial assistant output, pre-install history and fork ancestry are
not collected. Sources explicitly retain partial-coverage metadata. This avoids
relying on the unstable transcript file format. No previous history is implied
by a session resume or fork.

## Scope and disable

Only local Codex sessions whose working directory is Back Memory or an explicitly
registered root (including subdirectories) are accepted. Unregistered projects
and hosted ChatGPT chats are not connected. Within Back Memory, the root config
is intentionally the only hook definition; do not
copy it into the child `.codex` directory because active hook layers accumulate.

Disable the project hooks in the hook browser or remove these three entries
from the root `.codex/hooks.json`, then start a new session. Saved history remains.
The launcher points to absolute paths on this machine; moving the folder requires
updating the config and trusting its new definition.

Reference: https://learn.chatgpt.com/docs/hooks (checked November 3, 2026).

## Capture health and expanded retrieval

`memory.ps1 status` now reports last prompt/reply/retrieval observations, pending
extraction, partial coverage, checkpoint inconsistencies, and recent failures or
retries. Hook prompts use evidence expansion and original-passage fallback.
Metadata-only launcher journals remain available during SQLite lock failures.
See task6-capture-health.md for tested retry limits and
unobservable omissions. A health report cannot prove that every host event was
delivered; the fresh-chat acceptance check is recorded separately.
