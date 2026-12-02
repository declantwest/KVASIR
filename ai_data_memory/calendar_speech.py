"""Natural date/time wording for local speech only."""
import re
from datetime import date
ONES='zero one two three four five six seven eight nine ten eleven twelve thirteen fourteen fifteen sixteen seventeen eighteen nineteen'.split()
TENS='zero ten twenty thirty forty fifty sixty seventy eighty ninety'.split()
ORD='zeroth first second third fourth fifth sixth seventh eighth ninth tenth eleventh twelfth thirteenth fourteenth fifteenth sixteenth seventeenth eighteenth nineteenth twentieth'.split()
MONTHS='January February March April May June July August September October November December'.split()
def number(n):
    return ONES[n] if n<20 else TENS[n//10]+(' '+ONES[n%10] if n%10 else '')
def ordinal(n):
    return ORD[n] if n<=20 else ('twenty '+ORD[n-20] if n<30 else 'thirtieth' if n==30 else 'thirty first')
def calendar_speech(text):
    def day(m):
        try:d=date.fromisoformat(m[0])
        except ValueError:return m[0]
        year=str(d.year)
        if 2000<=d.year<2100:year='two thousand'+(' and '+number(d.year-2000) if d.year>2000 else '')
        return MONTHS[d.month-1]+' '+ordinal(d.day)+', '+year
    text=re.sub(r'(?<![\w/])\d{4}-\d{2}-\d{2}(?![\w/])',day,text)
    clock=r'(?:1[0-2]|0?[1-9]):[0-5]\d\s*[AP]\.?M\.?'
    text=re.sub('('+clock+r')\s*(?:[-\u2013\u2014]|to)?\s*('+clock+')',r'from \1 to \2',text,flags=re.I)
    def at(m):
        hour=int(m[1]);minute=int(m[2])
        minutes='' if minute==0 else ' oh '+number(minute) if minute<10 else ' '+number(minute)
        return number(hour)+minutes+', '+('A M' if m[3].lower()=='a' else 'P M')
    text=re.sub(r'\b(1[0-2]|0?[1-9]):([0-5]\d)\s*([AP])\.?M\.?(?!\w)',at,text,flags=re.I)
    lines=text.splitlines()
    for i,line in enumerate(lines):
        if re.search(r'\b(?:A M|P M)\b',line):
            line=re.sub(r'\s+[\u00b7|]\s+',', ',line)
            if not re.search(r'[.!?]\s*$',line):line=line.rstrip()+'.'
            lines[i]=line
    return '\n'.join(lines)
