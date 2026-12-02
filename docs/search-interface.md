# KVASIR search interface

Implementation date: November 5, 2026 (America/New_York).

## Components

- Search controls: plain-language query, Search/Enter, Clear, and Ctrl+F.
- Scope controls: project, Chats / Saved knowledge / All memories, and optional inclusive local message dates.
- Results: readable source excerpts, highlighted query terms, project, date, speaker, and match basis.
- Reader: exact source passage, provenance, role, and partial-source disclosure.
- Context navigation: stored conversation from the selected source version, a selected-passage marker, and return to passage.
- Graph: separate tab retaining existing grouped memory navigation.
- State handling: debounced input, one active search and the latest pending query, request tokens rejecting stale search/reader responses, loading, empty, and error states.

The interface uses the sole existing data/memory.sqlite store. Search controls reuse the established keyword and semantic engine. Source evidence and speaker roles retain their original meaning; retrieval scores do not independently establish factual accuracy.

## Use

Open KVASIR using the existing Desktop shortcut. Describe the information in Search, choose an optional project/type, and press Enter or Search. Date fields use YYYY-MM-DD and the computer's local time; they filter original message timestamps. Select a result to read its exact passage. View conversation loads the stored source version and jumps to the selected passage; Return to passage restores the focused excerpt. Capture coverage can be partial, so the stored conversation may not contain attachments, tool outputs, or all prior history.

Clear removes the query and dates. Project/type filters remain selected. With no query the interface shows a bounded browse list; dates apply to text searches. The graph remains available in its own tab.

## Validation

Focused regression checks live in tests/test_desktop_search.py, tests/test_desktop_reader.py, tests/test_desktop_workflow.py, and tests/test_desktop_rendering.py. evaluations/verify_search_interface.py exercises the native Tk app against the live store without changing its evidence records and writes data/search-interface-acceptance.json. Additional visual inspection is a separate check; automated widget checks alone do not establish screenshot-based visual approval.

## Recovery

The pre-change desktop module is retained in backups/search-interface-20261105-221802. Core retrieval backups, where changed, are kept under that recovery directory. Stop KVASIR before restoring files. No database replacement is needed for these UI changes.

## Final acceptance

All 207 regression tests and 20 native interface checks passed. The suite uses the bundled desktop runtime with the installation-local .venv dependency folder appended for optional numerical tests. The old project-pilot fixture now resolves its Market Lens root from the existing connection registry after relocation; no routing settings changed. Three filtered hybrid searches passed through the restarted warm local service without direct fallback. See data/search-interface-delivery.json for measured timings and category counts.

The Computer Use helper failed twice with a same-owner window ownership error. Native widget, layout, interaction, and Unicode checks passed, but screenshot visual inspection remains unverified.
