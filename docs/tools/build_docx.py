import re,sys
from docx import Document
from docx.shared import Pt,Inches,RGBColor
from docx.oxml.ns import qn
from docx.oxml import OxmlElement
src,out=sys.argv[1:3]
TITLE='Candidate screening: architecture and technology proposal'
FOOT='Candidate screening architecture, draft v0.2 · Page '
L=open(src,encoding='utf8').read().split('\n')
doc=Document()
sec=doc.sections[0]
sec.page_width,sec.page_height=Inches(8.5),Inches(11)
for a in('left_margin','right_margin','top_margin','bottom_margin'):setattr(sec,a,Inches(0.8))
W=Inches(6.9)
st=doc.styles
st['Normal'].font.name='Arial';st['Normal'].font.size=Pt(10.5)
st['Normal'].element.rPr.rFonts.set(qn('w:eastAsia'),'Arial')
for n,sz in(('Title',22),('Heading 1',15),('Heading 2',12.5),('Heading 3',11)):
    s=st[n];s.font.name='Arial';s.font.size=Pt(sz);s.font.bold=True;s.font.color.rgb=RGBColor(0x1F,0x1F,0x1F)
    s.element.rPr.rFonts.set(qn('w:ascii'),'Arial');s.element.rPr.rFonts.set(qn('w:hAnsi'),'Arial')
def shade(pr,fill):
    sh=OxmlElement('w:shd');sh.set(qn('w:val'),'clear');sh.set(qn('w:color'),'auto');sh.set(qn('w:fill'),fill);pr.append(sh)
def runs(p,t,size=None,bold=None,color=None,italic=None):
    for part in re.split(r'(\*\*[^*]+\*\*|`[^`]+`)',t):
        if not part:continue
        if part.startswith('**'):r=p.add_run(part[2:-2]);r.bold=True
        elif part.startswith('`'):
            r=p.add_run(part[1:-1]);r.font.name='Consolas';shade(r._r.get_or_add_rPr(),'EEEEEE')
            if size:r.font.size=Pt(size-1)
            continue
        else:r=p.add_run(part);r.bold=bold
        if size:r.font.size=Pt(size)
        if color:r.font.color.rgb=color
        if italic:r.italic=True
def para(t,size=None,**k):
    p=doc.add_paragraph();p.paragraph_format.space_after=Pt(6);runs(p,t,size,**k);return p
def table(rows):
    cells=[[c.strip() for c in re.split(r'(?<!\\)\|',r.strip().strip('|'))] for i,r in enumerate(rows) if i!=1]
    n=len(cells[0]);emptyhead=all(c=='' for c in cells[0])
    if emptyhead:cells=cells[1:]
    wts=[min(40,max(8,max(len(r[c]) if c<len(r) else 0 for r in cells))) for c in range(n)]
    tot=sum(wts);cw=[int(W*w/tot) for w in wts]
    t=doc.add_table(rows=len(cells),cols=n);t.style='Table Grid';t.autofit=False
    tblPr=t._tbl.tblPr;lay=OxmlElement('w:tblLayout');lay.set(qn('w:type'),'fixed');tblPr.append(lay)
    for c in range(n):t.columns[c].width=cw[c]
    for e in tblPr.findall(qn('w:tblW')):tblPr.remove(e)
    tw=OxmlElement('w:tblW');tw.set(qn('w:w'),str(int(W/635)));tw.set(qn('w:type'),'dxa');tblPr.append(tw)
    bd=OxmlElement('w:tblBorders')
    for k in('top','left','bottom','right','insideH','insideV'):
        b=OxmlElement('w:'+k);[b.set(qn('w:'+a),v) for a,v in(('val','single'),('sz','4'),('space','0'),('color','BBBBBB'))];bd.append(b)
    tblPr.append(bd)
    for ri,r in enumerate(cells):
        head=(not emptyhead) and ri==0
        trPr=t.rows[ri]._tr.get_or_add_trPr()
        if head:trPr.append(OxmlElement('w:tblHeader'))
        trPr.append(OxmlElement('w:cantSplit'))
        for c in range(n):
            cell=t.cell(ri,c);cell.width=cw[c]
            p=cell.paragraphs[0];p.paragraph_format.space_after=Pt(2)
            runs(p,r[c] if c<len(r) else '',8.5,bold=True if head else None,color=RGBColor(255,255,255) if head else None)
            if head:shade(cell._tc.get_or_add_tcPr(),'1F1F1F')
    doc.add_paragraph().paragraph_format.space_after=Pt(2)
doc.add_heading(TITLE,0)
i=0
while i<len(L):
    l=L[i]
    if i==0 and l.startswith('# '):i+=1;continue
    if l.startswith('```'):
        b=[];i+=1
        while not L[i].startswith('```'):b.append(L[i]);i+=1
        i+=1
        for k,x in enumerate(b):
            p=doc.add_paragraph();pf=p.paragraph_format;pf.space_after=Pt(0);pf.space_before=Pt(0);pf.line_spacing=1.0;pf.keep_with_next=k<len(b)-1
            shade(p._p.get_or_add_pPr(),'F4F4F4')
            r=p.add_run(x or ' ');r.font.name='Consolas';r.font.size=Pt(6.5);r._r.get_or_add_rPr().rFonts.set(qn('w:eastAsia'),'Consolas')
        doc.add_paragraph().paragraph_format.space_after=Pt(2);continue
    if l.startswith('|'):
        r=[]
        while i<len(L) and L[i].startswith('|'):r.append(L[i]);i+=1
        table(r);continue
    m=re.match(r'^(#{2,4}) (.*)',l)
    if m:doc.add_heading(m.group(2),len(m.group(1))-1);i+=1;continue
    if l.startswith('> '):
        p=para(l[2:],10,italic=True);p.paragraph_format.left_indent=Inches(0.25)
        pb=OxmlElement('w:pBdr');lf=OxmlElement('w:left');[lf.set(qn('w:'+k),v) for k,v in(('val','single'),('sz','18'),('space','8'),('color','999999'))];pb.append(lf);p._p.get_or_add_pPr().append(pb);i+=1;continue
    if re.match(r'^---+$',l.strip()) or l.strip()=='':i+=1;continue
    m=re.match(r'^\s*- (.*)',l)
    if m:
        p=doc.add_paragraph(style='List Bullet');p.paragraph_format.space_after=Pt(3);runs(p,m.group(1));i+=1;continue
    m=re.match(r'^(\d+)\. (.*)',l)
    if m:
        p=doc.add_paragraph(style='List Number');p.paragraph_format.space_after=Pt(3);runs(p,m.group(2));i+=1;continue
    para(l);i+=1
fp=sec.footer.paragraphs[0];fp.alignment=1
r=fp.add_run(FOOT);r.font.size=Pt(8)
r2=fp.add_run();r2.font.size=Pt(8)
for t,txt in(('begin',None),('instr',' PAGE '),('end',None)):
    if t=='instr':e=OxmlElement('w:instrText');e.set(qn('xml:space'),'preserve');e.text=txt
    else:e=OxmlElement('w:fldChar');e.set(qn('w:fldCharType'),t)
    r2._r.append(e)
doc.save(out)
