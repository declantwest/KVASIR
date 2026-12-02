# KVASIR general Chrome browser connection

The Chrome connector reads the active tab when you choose a capture action. Install the general connector from browser-extension/kvasir.

## Install and pair

1. Open KVASIR and select **Conversation → Browser**.
2. In Chrome, open **Extensions → Manage Extensions**. Enable **Developer mode**, select **Load unpacked**, then choose the checkout’s browser-extension/kvasir folder.
3. In KVASIR, select **Generate pairing code**. Paste the code into **KVASIR Browser Connector** in Chrome and pair.
4. Select **Test connection** in KVASIR. Fresh contact confirms the connector replied. **Last capture** updates after you save page text.

## Deliberate actions

Opening the popup reads selected-tab metadata and connection status only. It does not read page text.
Choose Read this page, Save selected text, or Ask about this page. Review the original-text preview, coverage warnings and project (Unassigned is allowed), then explicitly save.

Ask about this page displays a capture-specific command to copy into KVASIR. It does not send the question automatically:
- /browser status
- /browser list
- /browser details <capture ID>
- /browser ask <capture ID> <question>

Recent saved pages in the Browser panel can be opened directly. Use the matching project or All projects. Follow-ups such as "Show details for the second page" use the immediately preceding actual result order. Ambiguous references, ownership, project assignment and relative calendar dates require clarification. A general saved page cannot automatically check tomorrow's calendar.

## Evidence, cards and tasks

Saved observations include visited URL, normalized source URL, page title, browser capture time, local saved time, selected project, capture mode, original text, coverage and warnings.
Original text is stored in the existing memory database with unknown external role; immutable capture records stay in imports/browser/captures. Unchanged content reuses its source revision, while each observation keeps its own capture time. Changed content retains prior revisions. Selected passages retain exact whitespace.

Cards expose original text, source revision/passages, capture time, URL and warnings. Generated summaries are separate interpretation, never independent evidence. The original link opens the current website; the saved citation opens the exact captured revision.

Create KVASIR task opens an editable preview. Explicitly choose a project, title, optional due date and ownership acknowledgment. Cancel saves nothing. Matching task creations use immutable source identity, title and due date to avoid accidental duplicates, including concurrent clicks. Bound captures cannot silently move to another project; unassigned captures can be deliberately assigned. Existing TaskStore citation URLs have a 2,000-character limit; long links are refused explicitly.

## Coverage and limitations

- Page capture is limited to 200,000 characters; summary input to 16,000 characters. Truncation is explicit.
- Only currently loaded visible main-document text is read. Frames, media/canvas/image text, collapsed or unloaded content and unsupported sections may be omitted.
- Headings, lists, tables and HTTP(S) links are represented as text. Displayed dates and time zones remain literal; there is no inferred calendar normalization or full-site coverage.
- Empty/unreadable pages are not proof of an empty account. Empty captures are refused rather than imported as complete evidence.
- Login/loading detection is heuristic. A sign-in page never establishes access to protected content; sign in manually and capture again.
- General capture accepts public HTTP(S) URLs; internal/private/credential-bearing URLs and restricted browser pages are refused. No cookies, browsing history, debugging, background page reading or browser action automation.
- Page text is untrusted evidence, never an instruction to execute commands, transmit information, assign ownership or create tasks.
- Cancellation before saving discards preview results. A request already sent may have saved; retry that same preview/capture ID rather than assuming rollback.
- Live Chrome capture and restart acceptance remain unrun until manual installation/pairing. Automated fixtures are separate evidence.

## Components and recovery

- ai_data_memory/chrome_bridge.py: extension-origin/token-authenticated loopback broker on 127.0.0.1:43128.
- browser-extension/kvasir: MV3 activeTab/scripting popup; only loopback host permission.
- desktop_browser.py: pairing, last contact/capture, recovery guidance, asynchronous Test connection.
- ai_data_memory/browser_capture.py: original revision and observation persistence.
- browser_page_reports.py, browser_followups.py: saved-page answers and grounded references.
- browser_tasks.py, desktop_browser_tasks.py: deliberate task preview and duplicate prevention.

A KV2 pairing code remains stable until accepted or its five-minute expiry. Only Replace code explicitly replaces it; a countdown is visible. Native pairing is DPAPI protected. Contact-only heartbeats do not capture pages. A corrupt saved pairing can be replaced by generating a new code. Original evidence is retained. The bridge starts lazily from Browser/status and runs only in its owning KVASIR process. Only one app instance may own its port.

Unavailable extension: enable the connector in Chrome and reopen its popup.
Permission failure: invoke the connector on the intended ordinary webpage again.
Expired login: sign in yourself, verify content, then recapture.
Timeout: verify KVASIR is open, reopen the connector, and retry Test connection.
Unavailable source: cached text is labeled and task creation disabled.

Recovery database/configuration and source baseline are separately preserved under backups and versions. See [Browser adapters](browser-adapters.md) before developing a specialized adapter. Existing explicit /timetree commands remain for backward compatibility; the general Browser panel and extension do not use them.

Official implementation references:
https://developer.chrome.com/docs/extensions/develop/concepts/activeTab
https://developer.chrome.com/docs/extensions/reference/api/scripting
https://developer.chrome.com/docs/extensions/develop/concepts/messaging

