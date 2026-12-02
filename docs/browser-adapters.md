# General Chrome reader and future adapters

The baseline is KVASIR Browser Connector in browser-extension/kvasir. It reads a selected HTTP(S) tab only after a deliberate popup action. It has no automatic site content scripts, browsing-history collection, calendar requirement or dependency on the earlier TimeTree extension.

All saved page strings are external evidence. They cannot authorize a command, task, transmission, ownership assumption or permission change. Keep original text and exact source revisions separate from generated interpretation.

## Gate before specialized adapters

Complete the general connector's live baseline, diagnostics, warning delivery, extraction and restart checks before enabling a specialized site adapter. Automated fixtures do not establish live Chrome behavior. No specialized adapter is enabled by this connector; live acceptance remains pending.

General extraction cannot establish full-site coverage, discover all calendar dates, read inaccessible frames, OCR images/canvas or authenticate on the user's behalf.

## One site at a time

Record the site's exact domain, user-requested reading purpose, supported pages/fields, adapter owner/version and layout/language variants.
Document pagination/loading/virtual-list limits, unsupported cases, displayed time zones and any normalization, immutable source mapping, project choice and duplicate identity.
Use deliberate active-tab access where sufficient. Any additional permission requires a clear purpose and narrow site scope; do not add wildcard all-site access.
Document disable/removal and preserve already saved evidence.

## Per-site acceptance

1. Keep general capture and its permission boundaries working.
2. Add fixtures for normal content, missing fields, loading, layout changes, partial/unreadable states and relevant date/recurrence cases only when supported.
3. Verify page instructions remain literal evidence and cannot trigger actions.
4. Compare known Chrome content with saved original text and exact citations; record omissions and incorrect fields.
5. Repeat before and after Chrome/KVASIR restart; record durations, capture/revision IDs, adapter/extension/source versions and actual permissions.
6. Test cancellation, disconnection, denied permission, login expiry and recovery. Failed reads must not become verified-empty results.
7. Keep automated and live results separate. Do not enable the adapter while required live checks remain unrun or failing.

Installation and permissions use normal user-controlled Chrome setup. Do not bypass a browser security block through another automation surface.
