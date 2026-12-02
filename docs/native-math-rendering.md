# Native math rendering — November 6, 2026

The existing Desktop KVASIR Ask panel now renders completed replies containing inline $...$ or \(...\), and display $$...$$ or \[...\] math. Rendering uses the bundled Python runtime and Matplotlib Mathtext offline, with transparent images matching the dark transcript. No full TeX distribution is installed.

Verified: the screenshot's integral (\int_C \nabla \phi \cdot d\mathbf{r}), fractions, roots, sums, Greek letters, partial derivatives, and text labels render. The original answer stays intact in follow-up history and copying; citation tags stay clickable. Font-size changes and widget resizing refresh equation images. Code snippets and ordinary prices stay literal; malformed or unsupported formulas remain readable as source text. Rendering happens when an answer completes; streamed tokens remain text until completion. Stopped partial replies remain plain text.

This supports a math subset, not arbitrary LaTeX documents, custom packages, or all environments such as align and pmatrix.

Files: desktop_math.py, desktop_ask.py, tests/test_desktop_math.py, requirements-desktop-math.lock.txt.
Backup: backups/latex-20261106/desktop_ask.py.
Matplotlib's cache is confined to cache/matplotlib in the Desktop installation. No global Python or settings changed.

Validation on November 6, 2026: bundled runtime, python -B -m unittest discover -s tests -p 'test_desktop_*.py': 55 tests passed. Includes real hidden Tk transcript integration, exact raw-source copying (mock clipboard), citation preservation, Unicode before equations, malformed fallback, clearing, and resizing. Visually inspected data/latex-preview.png on the dark background. No live model generation was needed or tested for this display change.

Activation: close and reopen KVASIR using its existing Desktop shortcut.


## Practice problem fix - November 7, 2026

Reproduced the user's exact practice problem: doubled backslashes caused both math spans to fail parsing; even correctly escaped inequalities failed because Mathtext does not recognize the standard TeX alias `\le`.

Updated desktop_math.py to normalize doubled command, brace, and spacing escapes only in the rendering copy of detected math spans. Maps complete command names `\le`, `\ge`, and `\ne` to supported equivalents. Original transcript, copying, history, and citations are preserved. Existing unsupported-command fallback remains.

Validation: bundled runtime `python -B -m unittest discover -s tests -p 'test_desktop_*.py'` passed all 57 tests. New checks cover the exact reported answer in a real hidden Tk transcript (two equation images, preserved raw text and citation), resizing, and pixel equality between single- and double-escaped formulas. Preview: data/latex-practice-preview.png. Live model generation was not tested. Close and reopen KVASIR to load the fix.
