"""Generate a Russian assignment list or a meeting brief using only Python 3."""
import json
import sys
import zipfile
from pathlib import Path
from xml.etree import ElementTree as E

W = 'http://schemas.openxmlformats.org/wordprocessingml/2006/main'
R = 'http://schemas.openxmlformats.org/officeDocument/2006/relationships'
E.register_namespace('w', W)
E.register_namespace('r', R)


def w(tag):
    return '{%s}%s' % (W, tag)


def add(node, tag, **attrs):
    return E.SubElement(node, w(tag), {w(k): str(v) for k, v in attrs.items()})


def run(p, value, size=11, bold=False, italic=False):
    r = add(p, 'r')
    props = add(r, 'rPr')
    font = 'Times New Roman'
    add(props, 'rFonts', ascii=font, hAnsi=font, cs=font)
    if bold:
        add(props, 'b')
    if italic:
        add(props, 'i')
    add(props, 'sz', val=size*2)
    for i, line in enumerate(value.splitlines()):
        if i:
            add(r, 'br')
        t = add(r, 't')
        t.set('{http://www.w3.org/XML/1998/namespace}space', 'preserve')
        t.text = line


def para(node, text='', size=11, bold=False, align='left', indent=0,
         keep=False, italic=False, after=0):
    p = add(node, 'p')
    props = add(p, 'pPr')
    if keep:
        add(props, 'keepNext')
    add(props, 'keepLines')
    add(props, 'spacing', before=0, after=after, line=240, lineRule='auto')
    add(props, 'ind', left=round(indent*567))
    add(props, 'jc', val=align)
    run(p, text, size, bold, italic)
    return p


def pair(body, widths):
    table = add(body, 'tbl')
    props = add(table, 'tblPr')
    add(props, 'tblW', w=sum(widths), type='dxa')
    borders = add(props, 'tblBorders')
    for edge in ('top', 'left', 'bottom', 'right', 'insideH', 'insideV'):
        add(borders, edge, val='nil')
    add(props, 'tblLayout', type='fixed')
    grid = add(table, 'tblGrid')
    row = add(table, 'tr')
    cells = []
    for width in widths:
        add(grid, 'gridCol', w=width)
        cell = add(row, 'tc')
        props = add(cell, 'tcPr')
        add(props, 'tcW', w=width, type='dxa')
        add(props, 'vAlign', val='center')
        cells.append(cell)
    return cells


def content(body, d):
    brief = d.get('mode') == 'brief'
    para(body, keep=True)
    if d.get('organization'):
        para(body, d['organization'].upper(), 20, True, 'center', keep=True)
    if d.get('doc_code'):
        para(body, d['doc_code'], align='right', keep=True)
    if d.get('city'):
        para(body, d['city'], align='center', keep=True)
    para(body, keep=True)
    title = 'ПОДГОТОВКА К ВСТРЕЧЕ' if brief else 'ПЕРЕЧЕНЬ ПОРУЧЕНИЙ'
    para(body, title, 18, True, 'center', keep=True)
    sub = d.get('topic') if brief else 'по итогам ' + (d.get('meeting_kind') or 'совещания')
    for text in (sub, d.get('meeting_line2')):
        if text:
            para(body, text, 12, True, 'center', keep=True)
    if d.get('warning'):
        para(body, d['warning'], italic=True)
    if any(d.get(k) for k in ('meeting_date', 'start_time', 'end_time')):
        for _ in range(3):
            para(body, keep=True)
        a, b = pair(body, (5783, 3400))
        if d.get('meeting_date'):
            run(para(a, 'Дата совещания: '), d['meeting_date'], bold=True)
        else:
            para(a)
        for key, label in [('start_time', 'Время начала: '), ('end_time', 'Время окончания: ')]:
            if d.get(key):
                run(para(b, label), d[key], bold=True)
        if b.find(w('p')) is None:
            para(b)
    if brief:
        if not d.get('sections'):
            raise ValueError('Нет разделов подготовки')
        for section in d['sections']:
            para(body, keep=True)
            para(body, section['title'], 13, True, keep=True, after=80)
            for line in section['lines']:
                para(body, line, after=80)
        return
    if not d.get('assignments'):
        raise ValueError('Нет поручений')
    if d.get('intro'):
        para(body, keep=True)
        para(body, d['intro'], bold=True, italic=True, keep=True)
    for n, item in enumerate(d['assignments'], 1):
        if not item['text'].strip() or not item['quote'].strip():
            raise ValueError('Нет текста или цитаты для пункта %d' % n)
        if not item.get('confident', True):
            print('Проверить пункт', n)
        para(body, keep=True)
        names = item.get('assignees') or ['Исполнитель не указан']
        parts = item.get('subitems') or []
        gap = 240 if parts or len(names) > 1 else 0
        for i, name in enumerate(names):
            para(body, name, bold=True, indent=1.9 if i else 1.25, keep=True,
                 after=gap if i == len(names)-1 else 0)
        para(body, item['text'], align='both', keep=True, after=0 if parts else gap)
        for i, part in enumerate(parts):
            last = i == len(parts)-1
            para(body, '– '+part, align='both', indent=1.25, keep=last, after=gap if last else 0)
        para(body, 'Срок – '+item['due'] if item.get('due') else 'Срок не указан')
    if d.get('controller'):
        para(body, keep=True)
        para(body, d['controller']+' – на контроль', bold=True, indent=8.75)
    if d.get('signer'):
        for _ in range(3):
            para(body, keep=True)
        a, b = pair(body, (5200, 4000))
        para(a, '\n'.join(filter(None, [d.get('sign_date_words'), d.get('chair_rank')])), bold=True)
        para(b, d['signer'], bold=True, align='right')


def build(d, path):
    root = E.Element(w('document'))
    body = add(root, 'body')
    content(body, d)
    sect = add(body, 'sectPr')
    add(sect, 'footerReference', type='default').set('{%s}id' % R, 'rId1')
    add(sect, 'pgSz', w=11906, h=16838)
    add(sect, 'pgMar', left=1701, right=850, top=1134, bottom=1134,
        header=567, footer=567, gutter=0)
    footer = E.Element(w('ftr'))
    field = add(para(footer, align='right'), 'fldSimple', instr=' PAGE ')
    run(field, '1')
    def rel(kind, target):
        return ('<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
                f'<Relationship Id="rId1" Type="{R}/{kind}" Target="{target}"/></Relationships>')
    mime = 'application/vnd.openxmlformats-officedocument.wordprocessingml.'
    files = {
        '[Content_Types].xml': f'''<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">
        <Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/>
        <Default Extension="xml" ContentType="application/xml"/>
        <Override PartName="/word/document.xml" ContentType="{mime}document.main+xml"/>
        <Override PartName="/word/footer1.xml" ContentType="{mime}footer+xml"/></Types>''',
        '_rels/.rels': rel('officeDocument', 'word/document.xml'),
        'word/_rels/document.xml.rels': rel('footer', 'footer1.xml'),
        'word/document.xml': E.tostring(root, encoding='utf-8'),
        'word/footer1.xml': E.tostring(footer, encoding='utf-8')}
    for xml in files.values():
        E.fromstring(xml)
    with zipfile.ZipFile(path, 'x', zipfile.ZIP_DEFLATED) as out:
        for name, data in files.items():
            out.writestr(name, data)
    with zipfile.ZipFile(path) as check:
        if check.testzip():
            raise ValueError('Ошибка проверки DOCX')
    print(path.name, path.stat().st_size)


if __name__ == '__main__':
    build(json.loads(Path(sys.argv[1]).read_text(encoding='utf-8-sig')), Path(sys.argv[2]))
