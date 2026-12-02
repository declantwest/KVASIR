"""Parser, raster, and real Tk transcript integration checks."""
import unittest
import tkinter as tk
from desktop_math import math_spans, render_math, TranscriptMath

FORMULA = r"\int_C \nabla \phi \cdot d\mathbf{r}"

class MathTests(unittest.TestCase):
    def test_delimiters(self):
        text = r"Inline $x^2$ and \(\alpha\), display $$\frac{1}{2}$$ and \[\sum_i x_i\]."
        spans = list(math_spans(text))
        self.assertEqual(len(spans), 4)
        self.assertEqual([s.display for s in spans], [False,False,True,True])
        self.assertEqual(spans[0].expression, "x^2")

    def test_code_prices_and_unclosed_are_literal(self):
        for text in (r"Cost $5 and $10", r"Cost \$5 and \$10", r"`$x^2$`",
                     "```latex\n$x^2$\n```", "~~~latex\n$x^2$\n~~~", "$$unfinished", r"\(unfinished"):
            self.assertEqual(list(math_spans(text)), [], text)

    def test_screenshot_and_common_math(self):
        for expression in (FORMULA, r"\frac{-b\pm\sqrt{b^2-4ac}}{2a}",
                           r"\sum_{n=1}^{\infty}\frac{1}{n^2}=\frac{\pi^2}{6}",
                           r"\dfrac{\partial f}{\partial x}", r"\text{Area}=\pi r^2"):
            with self.subTest(expression=expression):
                image = render_math(expression, 14, 96, "#e7e5f4")
                self.assertGreater(image.width, 5)
                self.assertGreater(image.height, 5)
                self.assertEqual(image.getpixel((0,0))[3], 0)


    def test_practice_problem_and_standard_inequality_aliases(self):
        for expression in (r"\iint_R x^2 y \, dA",
                           r"R = \{(x,y): 0 \le x \le 1, \quad 0 \le y \le x\}",
                           r"x \ge 0, x \ne 1"):
            with self.subTest(expression=expression):
                expected = render_math(expression, 14, 96, "#eee8db")
                escaped = render_math(expression.replace("\\", "\\\\"), 14, 96, "#eee8db")
                self.assertGreater(expected.width, 5)
                self.assertEqual(expected.size, escaped.size)
                self.assertEqual(expected.tobytes(), escaped.tobytes())

class NativeMathTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.root = tk.Tk()
        cls.root.withdraw()

    @classmethod
    def tearDownClass(cls):
        cls.root.destroy()

    def setUp(self):
        self.text = tk.Text(self.root, fg="#e7e5f4", bg="#131b2b", font=("Segoe UI",12))
        self.renderer = TranscriptMath(self.text)

    def tearDown(self):
        self.text.destroy()

    def test_source_copy_links_history_and_resize(self):
        raw = "The integral $" + FORMULA + "$ works. [S1]\n" + r"\[\frac{1}{2}\]" + "\n"
        self.text.insert("1.0", raw)
        self.text.tag_add("citation", "1.end-4c", "1.end")
        self.text.configure(state="disabled")
        self.renderer.render("1.0", "end-1c")
        self.assertEqual(len(self.text.image_names()), 2)
        self.assertEqual(self.text.get("1.0","end-1c"), raw)
        self.assertEqual(self.text.get(*self.text.tag_ranges("citation")), "[S1]")
        self.text.tag_add("sel","1.0","end-1c")
        from unittest.mock import patch
        with patch.object(self.text, "clipboard_clear"), patch.object(self.text, "clipboard_append") as copy:
            self.renderer._copy()
            copy.assert_called_once_with(raw)
        self.renderer.refresh()
        self.assertEqual(len(self.text.image_names()), 2)
        self.assertEqual(self.text.cget("state"), "disabled")


    def test_unicode_before_formula_keeps_exact_span(self):
        raw = "😀 Integral $" + FORMULA + "$ [S1]"
        self.text.insert("1.0", raw)
        self.renderer.render("1.0","end-1c")
        ranges = self.text.tag_ranges("math_source_1")
        self.assertEqual(self.text.get(*ranges), "$" + FORMULA + "$")
    def test_exact_escaped_practice_problem(self):
        raw = r"Evaluate $ \\iint_R x^2 y \\, dA $ over the region $ R = \\{(x,y): 0 \\le x \\le 1, \\quad 0 \\le y \\le x\\} $ [S1]."
        self.text.insert("1.0", raw)
        self.text.tag_add("citation", "1.end-5c", "1.end-1c")
        self.renderer.render("1.0", "end-1c")
        self.assertEqual(len(self.text.image_names()), 2)
        self.assertEqual(self.text.get("1.0", "end-1c"), raw)
        self.assertEqual(self.text.get(*self.text.tag_ranges("citation")), "[S1]")
        self.renderer.refresh()
        self.assertEqual(len(self.text.image_names()), 2)

    def test_invalid_math_remains_literal(self):
        raw = r"Bad $\notarealcommand{x}$ then valid $x^2$"
        self.text.insert("1.0", raw)
        self.renderer.render("1.0","end-1c")
        self.assertEqual(len(self.text.image_names()), 1)
        self.assertEqual(self.text.get("1.0","end-1c"), raw)
        self.assertEqual(len(self.renderer.entries), 1)

    def test_completed_panel_answer_keeps_citations_and_history(self):
        from desktop_ask import AskPanel
        from types import SimpleNamespace
        from unittest.mock import Mock
        panel = AskPanel.__new__(AskPanel)
        panel.transcript = self.text
        panel.math_renderer = self.renderer
        panel.answer_start = "1.0"
        panel.answer = ""
        panel.question = "Explain"
        panel._scope = dict(project_id=None,category="All memories",date_from="",date_to="")
        panel.sources = []
        panel.history = []
        panel.token = 0
        panel.cancel_event = __import__("threading").Event()
        panel.model_status = SimpleNamespace(set=Mock())
        panel._busy = Mock()
        panel._add_source = Mock()
        panel.open_source = Mock()
        self.text.tag_configure("syntax", elide=True)
        raw = "The integral $" + FORMULA + "$ is conservative [S1]."
        panel._handle(dict(type="done", answer=raw, sources=[dict(citation_id="S1")]))
        self.assertEqual(len(self.text.image_names()), 1)
        self.assertEqual(panel.history[-1]["content"],raw)
        self.assertEqual(self.text.get(*self.text.tag_ranges("cite_0_S1")), "S1")
        panel.new_conversation()
        self.assertFalse(self.text.image_names())
        self.assertFalse(self.renderer.entries)

if __name__ == "__main__":
    unittest.main()
