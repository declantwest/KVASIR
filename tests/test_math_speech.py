import unittest
from ai_data_memory.math_speech import expression_speech,FALLBACK
from ai_data_memory.voice_service import spoken_text
class MathSpeechTests(unittest.TestCase):
    def test_fraction(self):self.assertEqual(spoken_text(r'Use $\frac{1}{2}$ of it.'),'Use 1 divided by 2 of it.')
    def test_fraction_grouping(self):self.assertEqual(expression_speech(r'\frac{x+1}{y}'),'fraction with numerator x plus 1 and denominator y end fraction')
    def test_powers_root_greek(self):self.assertEqual(spoken_text(r'Compute \(x^2+\sqrt{y}+\pi\).'),'Compute x squared plus square root of y plus pi.')
    def test_subscript_exponent(self):
        self.assertEqual(expression_speech(r'a_{n+1}'),'a sub quantity n plus 1 end subscript');self.assertIn('quantity n plus 1 end exponent',expression_speech(r'x^{n+1}'))
    def test_integral_sum(self):
        for formula in (r'\int_0^1 x^2 dx',r'\sum_{n=1}^{10}n',r'\iint_D f dA'):self.assertEqual(expression_speech(formula),FALLBACK)
    def test_matrix(self):self.assertEqual(spoken_text(r'Result: $\begin{bmatrix}1&2\\3&4\end{bmatrix}$.'),'Result: equation shown on screen.')
    def test_currency(self):
        self.assertEqual(spoken_text('Price $5 and $10.'),'Price $5 and $10.');self.assertEqual(spoken_text(r'Price \$5 and \$10.'),'Price $5 and $10.')
    def test_prose_letters(self):self.assertEqual(spoken_text('The curve $ C $ encloses region $ D $.'),'The curve C encloses region D.')
    def test_malformed(self):
        for formula in (r'\frac{1}{',r'x=',r'\unknown{x}',r'x^{2',r'\sqrt[3]{x}'):self.assertEqual(expression_speech(formula),FALLBACK)
        self.assertEqual(spoken_text(r'Bad \(x^{2 and more.'),'Bad equation shown on screen')
    def test_json_tex(self):self.assertEqual(expression_speech(r'\\frac{1}{2}'),'1 divided by 2')
    def test_bare_tex(self):
        self.assertEqual(spoken_text(r'The result is \frac{1}{2}, so continue.'),'The result is 1 divided by 2, so continue.');self.assertEqual(spoken_text(r'Use \sqrt[3]{x} here.'),'Use equation shown on screen here.')
    def test_unicode(self):self.assertEqual(spoken_text('π × 2 ≈ 6.28'),'pi times 2 approximately equals 6.28')
    def test_plain_equation(self):self.assertEqual(spoken_text('Thus x=2 and y^2.'),'Thus x equals 2 and y squared.')
    def test_filters(self):
        ticks=chr(96)*3;value=spoken_text('Answer $x^2$. [ S1 , S2 ] '+ticks+'python\nprint(123)\n'+ticks+'\nSee [note](https://example.com).')
        self.assertIn('x squared',value);self.assertIn('See note.',value)
        for hidden in ('S1','print','https://',chr(96),'$'):self.assertNotIn(hidden,value)
    def test_ambiguous(self):
        self.assertEqual(expression_speech('x+'*120+'x'),FALLBACK);self.assertEqual(expression_speech(r'\frac{1}{2}^2'),FALLBACK)
    def test_greens(self):
        original=(r"Green's Theorem relates a line integral around a curve $ C $ to a double integral over $ D $. "+r'If $ \mathbf{F} = P\mathbf{i} + Q\mathbf{j} $, then:'+'\n\n'+r'$$\oint_C \mathbf{F}\cdot d\mathbf{r}=\iint_D\left(\frac{\partial Q}{\partial x}-\frac{\partial P}{\partial y}\right)dA$$'+'\n\n'+'This converts line integrals into double integrals.')
        value=spoken_text(original);self.assertIn('curve C',value);self.assertIn('double integral over D',value);self.assertIn('This converts line integrals into double integrals.',value);self.assertEqual(value.count(FALLBACK),2)
        for raw in ('\\','$','{','}','_','partial','mathbf','oint','iint'):self.assertNotIn(raw,value)
    def test_bare_complex_prose(self):self.assertEqual(spoken_text(r'Use \int_0^1 x dx here, then continue.'),'Use equation shown on screen x dx here, then continue.')
    def test_paths(self):
        for path in (r'C:\Users\Example\project.py',r'\\server\folder\file.txt'):self.assertEqual(spoken_text('Open '+path+' today.'),'Open '+path+' today.')

    def test_currency_ranges(self):
        for value in ('Cost is $5-$10 and tax is 5%.','Cost is $5–$10.','Cost is $5 + $10.'):
            self.assertEqual(spoken_text(value),value)
        self.assertEqual(spoken_text('Calculate $5-10$.'),'Calculate 5 minus 10.')
    def test_multiple_escaped_commands(self):
        for count in (2,4):
            self.assertEqual(spoken_text('Compute '+'\\'*count+'frac{1}{2} now.'),'Compute 1 divided by 2 now.')
    def test_doubled_delimiters(self):
        self.assertEqual(spoken_text(r'Compute \\(x^2+1\\).'),'Compute x squared plus 1.')
        self.assertEqual(spoken_text(r'Compute \\[\\left(\\frac{1}{2}\\right)\\].'),'Compute open parenthesis 1 divided by 2 close parenthesis.')

class ResumedMathTests(unittest.TestCase):
    def test_resume_renders_math_and_preserves_raw_history(self):
        import tkinter as tk
        from types import SimpleNamespace
        from unittest.mock import Mock,patch
        from desktop_ask import AskPanel
        from tests.test_voice_integration import SpeechBackend,InputBackend
        root=tk.Tk();root.withdraw()
        host=SimpleNamespace(project=tk.StringVar(root,value='A'),mode=tk.StringVar(root,value='Chats'),date_from=tk.StringVar(root),date_to=tk.StringVar(root),selected_project_id=lambda:'p',detail_token=0,show_passage=Mock(),status=tk.StringVar(root))
        panel=AskPanel(root,host,speech_backend=SpeechBackend(),input_backend=InputBackend())
        raw='**Result:** $x^2$.'
        try:
            saved=dict(id='test-resume',turns=[dict(question='Square?',answer=raw,sources=[])])
            with patch('ai_data_memory.conversations.latest',return_value=saved):panel.resume_saved()
            self.assertEqual(len(panel.math_renderer.entries),1)
            self.assertEqual(panel.history[-1]['content'],raw)
            self.assertTrue(panel.transcript.tag_ranges('strong'))
            panel.speech_controls.backend.speak.assert_not_called()
        finally:panel.close();root.destroy()

if __name__=='__main__':unittest.main()
