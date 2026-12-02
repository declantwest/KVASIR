# K.V.A.S.I.R

Double-click the K.V.A.S.I.R desktop shortcut. The current launcher opens a native Windows app, not a browser. It reads the existing database directly and needs no HTTP server, port, internet connection, or terminal window. Closing the app stops its own reader. Market Lens is separate and unchanged.

The shortcut runs `launch_kvasir.py` using the bundled Python windowed runtime. Startup failures are shown in a dialog and written to `data/kvasir-launch-error.log`. Runtime diagnostics stay in `data/kvasir-desktop-error.log`; `data/kvasir-desktop-status.json` records the last successful refresh. Shortcut WindowStyle is normal rather than minimized.

The app requests per-monitor DPI awareness before creating its window, then sets Tk font scaling from the window DPI. Labels use native fonts at a stable reading size rather than shrinking with graph zoom. A+ and A− adjust graph, list and reading text. Low-priority labels are hidden when their bounding boxes would overlap; hovering a bubble shows its full title. Selected and matching labels take priority. Use Ctrl+F to focus search and Escape to clear it.

Search covers all stored node titles and summaries or record text, even if the graph is filtered to Saved knowledge. Filter by project or type, drag bubbles, drag the background to pan, scroll to zoom, and choose Fit graph to reset the view. Click a bubble or list result to read its content, authority, verification, dates, evidence passages, current-source flags, connections, and record history.

The app refreshes the existing SQLite data every five seconds. Graph work runs in a background reader; Tk widget updates run on the UI thread. Incoming chat captures remain unverified. The viewer does not capture additional chats, write relationships, change the schema, or promote text into verified knowledge.

Dashed edges indicate project membership. Other edges show evidence links, recorded relationships, or inferred shared-word similarity. Similarity uses normalized weighted shared terms, up to four neighbors per node, and a minimum cosine score of 0.16. Thickness indicates this lexical score, not factual confidence. Current chat sources and knowledge records without a superseding record are displayed; superseded records remain available in record history.

The earlier browser interface and `run_explorer.py` HTTP entry point remain as legacy files, but the desktop shortcut does not launch them. Native rendering reuses its read-only graph/detail queries. Very large corpora may need additional clustering.

## Wireframe orb appearance

Nodes use locally generated, supersampled wavy spherical meshes, a soft glow and small surrounding particles. Knowledge stays purple, projects teal and chats blue. Orb pixels are cached by type, size and variation; labels remain native text. `orb_renderer.py` requires the Pillow library already present in the bundled runtime.

Label placement reserves every orb sprite including its glow. It tries below, above and to either side before omitting a label. Selection and search never bypass collision rules. Full names remain available on hover and in details. The native rendering check verifies label-to-label and label-to-orb clearance at three zoom levels, including selected and search-highlighted states.

## Grouped navigation (November 4, 2026)
The native app opens with project groups. Clicking drills into bounded groups based on existing shared-term links, then original memories. Back and Overview restore broader views. Search still returns original source passages across the selected project and memory type. Grouping changes presentation only; it does not write to memory or replace retrieval. Purple links use three brightness/width levels based on existing graph weights; project membership stays muted and dashed. These weights are browsing strength, not truth or personal importance. Native verification covers drill-down termination, group membership, navigation, line widths, and label clearance.
