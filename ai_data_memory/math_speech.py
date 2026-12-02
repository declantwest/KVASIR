"""Conservative speech rendering for math; display text is never modified."""
import re
FALLBACK='equation shown on screen'
WORDS={
'alpha':'alpha','beta':'beta','gamma':'gamma','delta':'delta','epsilon':'epsilon','theta':'theta','lambda':'lambda','mu':'mu','sigma':'sigma','phi':'phi','omega':'omega',
'pi':'pi','infty':'infinity','sin':'sine','cos':'cosine','tan':'tangent','log':'log','ln':'natural log',
'cdot':'times','times':'times','div':'divided by','pm':'plus or minus','le':'less than or equal to','leq':'less than or equal to','ge':'greater than or equal to','geq':'greater than or equal to','ne':'not equal to','neq':'not equal to','approx':'approximately equals','equiv':'is equivalent to'}
SYMBOLS={'+':'plus','-':'minus','−':'minus','=':'equals','<':'less than','>':'greater than','≤':'less than or equal to','≥':'greater than or equal to','≠':'not equal to','≈':'approximately equals','±':'plus or minus','×':'times','·':'times','÷':'divided by','/':'divided by','π':'pi','θ':'theta','α':'alpha','β':'beta','γ':'gamma','δ':'delta','λ':'lambda','μ':'mu','σ':'sigma','φ':'phi','ω':'omega','∞':'infinity','²':'squared','³':'cubed'}
TOKEN=re.compile(r'\\[A-Za-z]+|\\.|[A-Za-z]|\d+(?:\.\d+)?|[^\s]')
OPERATORS=set('+-−=<>≤≥≠≈±×·÷/')
COMMAND_OPERATORS={'cdot','times','div','pm','le','leq','ge','geq','ne','neq','approx','equiv'}
class _Unsupported(ValueError):pass
class _Reader:
    def __init__(self,expression):
        expression=re.sub(r'\\(?:left|right|displaystyle|textstyle)\b','',expression)
        expression=re.sub(r'\\(?:,|;|!|quad\b|qquad\b)',' ',expression)
        self.tokens=TOKEN.findall(expression);self.pos=0;self.depth=0
        if len(self.tokens)>55:raise _Unsupported()
    def peek(self):return self.tokens[self.pos] if self.pos<len(self.tokens) else None
    def take(self):
        token=self.peek()
        if token is None:raise _Unsupported()
        self.pos+=1;return token
    def sequence(self,closing=None):
        words=[];needs_value=True
        while self.peek() is not None and self.peek()!=closing:
            token=self.peek();command=token[1:] if token.startswith('\\') else ''
            operator=token in OPERATORS or command in COMMAND_OPERATORS
            if operator:
                if needs_value and token not in ('+','-','−'):raise _Unsupported()
                self.take();words.append(SYMBOLS.get(token,WORDS.get(command)));needs_value=True;continue
            if token in ('}',')',']'):raise _Unsupported()
            value=self.atom()
            while self.peek() in ('^','_'):
                if value.startswith(('square root','fraction with')) or ' divided by ' in value:raise _Unsupported()
                script=self.take();arg=self.argument()
                if script=='_':value+=(' sub '+arg if len(arg.split())==1 else ' sub quantity '+arg+' end subscript')
                elif arg=='2':value+=' squared'
                elif arg=='3':value+=' cubed'
                else:value+=(' to the power of '+arg if len(arg.split())==1 else ' to the power of quantity '+arg+' end exponent')
            words.append(value);needs_value=False
        if needs_value or not words:raise _Unsupported()
        if closing is not None:
            if self.take()!=closing:raise _Unsupported()
        return ' '.join(words)
    def group(self,opening,closing):
        if self.take()!=opening:raise _Unsupported()
        self.depth+=1
        if self.depth>8:raise _Unsupported()
        value=self.sequence(closing);self.depth-=1;return value
    def argument(self,required=False):
        if self.peek()=='{':return self.group('{','}')
        if required:raise _Unsupported()
        token=self.peek()
        if token and (len(token)==1 or token.startswith('\\')):return self.atom()
        raise _Unsupported()
    def atom(self):
        token=self.peek()
        if token=='{':return self.group('{','}')
        if token=='(':return 'open parenthesis '+self.group('(',')')+' close parenthesis'
        if token=='[':return 'open bracket '+self.group('[',']')+' close bracket'
        token=self.take()
        if token.startswith('\\'):
            command=token[1:]
            if command in ('frac','dfrac','tfrac'):
                numerator=self.argument(True);denominator=self.argument(True)
                if len(numerator.split())==len(denominator.split())==1:return numerator+' divided by '+denominator
                return 'fraction with numerator '+numerator+' and denominator '+denominator+' end fraction'
            if command=='sqrt':
                if self.peek()=='[':raise _Unsupported()
                value=self.argument(True);return 'square root of '+value+(' end root' if len(value.split())>1 else '')
            if command=='boxed':return self.argument(True)
            if command in WORDS:return WORDS[command]
            raise _Unsupported()
        if token in SYMBOLS and token not in OPERATORS:return SYMBOLS[token]
        if re.fullmatch(r'[A-Za-z]|\d+(?:\.\d+)?',token):return token
        raise _Unsupported()
def expression_speech(expression):
    if not expression or len(expression)>220:return FALLBACK
    expression=re.sub(r'(?<!\\)\\{2,}(?=[A-Za-z])',r'\\',expression)
    if re.search(r'\\(?:begin|end|int|iint|iiint|oint|sum|prod|lim|partial|nabla)\b|&',expression):return FALLBACK
    try:
        reader=_Reader(expression);words=reader.sequence()
        if reader.peek() is not None or len(words)>360:raise _Unsupported()
        return words
    except (_Unsupported,RecursionError):return FALLBACK
MATH=re.compile(r'(?P<display>\$\$(?P<dd>[\s\S]*?)\$\$|\\\[(?P<bracket>[\s\S]*?)\\\])|(?P<inline>\\\((?P<paren>[^\n]*?)\\\)|(?<![\\$])\$(?!\$)(?P<dollar>[^\n$]+?)(?<!\\)\$(?!\$))')
BARE=re.compile(r'\\[A-Za-z]+')
def _balanced_end(text,start):
    if start>=len(text) or text[start]!='{':return start
    depth=0
    for index in range(start,len(text)):
        if text[index]=='{':depth+=1
        elif text[index]=='}':
            depth-=1
            if depth==0:return index+1
    return len(text)
def math_speech(text):
    paths={};prefix='KVASIRPATH'
    while prefix in text:prefix+='_'
    def protect_path(match):
        key=prefix+str(len(paths))+'END';paths[key]=match.group(0);return key
    text=re.sub(r'(?i)\b[A-Z]:\\[^\s<>"]+|\\\\[A-Za-z0-9_.-]+\\[^\s<>"]+',protect_path,text)
    text=re.sub(r'(?<!\\)\\{2,}(?=[A-Za-z])',r'\\',text)
    text=re.sub(r'\\{2,}(?=[()\[\]])',r'\\',text)
    def convert(match):
        expression=next((match.group(n) for n in ('dd','bracket','paren','dollar') if match.group(n) is not None),'').strip()
        if match.group('dollar') and re.match(r'^\d[\d,.]*\s+\w',expression):return match.group(0)
        if match.group('dollar') and expression[:1].isdigit() and match.end()<len(match.string) and match.string[match.end()].isdigit():return match.group(0)
        return expression_speech(expression)
    text=MATH.sub(convert,text)
    text=text.replace(r'\$','$').replace(r'\%',' percent ')
    text=re.sub(r'\\[\[(][^\n]*',FALLBACK,text)
    text=re.sub(r'(?<![\\$])\$(?![\d$])[^$\n]*',FALLBACK,text)
    text=re.sub(r'\$\$[^\n]*',FALLBACK,text)
    text=re.sub(r'\\begin\{[^}]*\}[\s\S]*?\\end\{[^}]*\}',FALLBACK,text)
    def bare(match):
        command=match.group(0)[1:];end=match.end()
        while end<len(text) and text[end].isspace() and text[end]!='\n':end+=1
        if command=='sqrt' and end<len(text) and text[end]=='[':
            degree_end=text.find(']',end);end=degree_end+1 if degree_end>=0 else len(text)
        groups=2 if command in ('frac','dfrac','tfrac') else 1 if command in ('sqrt','boxed') else 0
        for _ in range(groups):
            if end>=len(text) or text[end]!='{':break
            end=_balanced_end(text,end)
            while end<len(text) and text[end]==' ':end+=1
        if groups==0 and end<len(text) and text[end]=='{':end=_balanced_end(text,end)
        while end<len(text) and text[end] in '^_':
            end+=1
            if end<len(text) and text[end]=='{':end=_balanced_end(text,end)
            elif end<len(text):end+=1
        return end,expression_speech(text[match.start():end])
    result=[];position=0
    for match in BARE.finditer(text):
        if match.start()<position:continue
        result.append(text[position:match.start()]);end,words=bare(match)
        result.append(words+(' ' if end and text[end-1].isspace() else ''));position=end
    result.append(text[position:]);text=''.join(result)
    for symbol,words in SYMBOLS.items():
        if symbol not in '+-=/<>':text=text.replace(symbol,' '+words+' ')
    text=re.sub(r'(?<!\w)[A-Za-z](?:\^[{]?\d+[}]?|_[{]?[A-Za-z0-9]+[}]?)(?!\w)',lambda m:expression_speech(m.group()),text)
    text=re.sub(r'(?<!\w)([A-Za-z])\s*=\s*(\d+(?:\.\d+)?)(?!\w)',r'\1 equals \2',text)
    text=re.sub(r'(?:equation shown on screen\s*){2,}',FALLBACK+' ',text)
    for key,path in paths.items():text=text.replace(key,path)
    return text
