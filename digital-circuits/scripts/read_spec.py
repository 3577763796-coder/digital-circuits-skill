"""Read specification text with slide, table, and equation context."""

import posixpath
from xml.etree import ElementTree as ET
from zipfile import ZipFile


OFFICE = 'http://schemas.openxmlformats.org/'
A = '{' + OFFICE + 'drawingml/2006/main}'
M = '{' + OFFICE + 'officeDocument/2006/math}'
P = '{' + OFFICE + 'presentationml/2006/main}'
R = '{' + OFFICE + 'officeDocument/2006/relationships}'
MC = '{' + OFFICE + 'markup-compatibility/2006}'

MATH_LAYOUTS = {
    M + 'f': '({num})/({den})',
    M + 'sSup': '({e})^({sup})',
    M + 'sSub': '({e})_({sub})',
    M + 'sSubSup': '({e})_({sub})^({sup})',
}
MATH_CONTAINERS = {M + name for name in ('oMath', 'oMathPara', 'r', 'e', 'num', 'den', 'sup', 'sub', 'deg')}


def select_alternates(node):
    for index in reversed(range(len(node))):
        child = node[index]
        if child.tag != MC + 'AlternateContent':
            select_alternates(child)
            continue
        branch = child.find(MC + 'Choice')
        if branch is None:
            branch = child.find(MC + 'Fallback')
        node.remove(child)
        if branch is not None:
            select_alternates(branch)
            for member in reversed(list(branch)):
                node.insert(index, member)


def equation(node):
    if node is None:
        return ''
    if node.tag == M + 't':
        return node.text or ''
    pattern = MATH_LAYOUTS.get(node.tag)
    if pattern:
        return pattern.format(**{name: equation(node.find(M + name)) for name in ('num', 'den', 'e', 'sub', 'sup')})
    if node.tag == M + 'rad':
        degree = node.find(M + 'deg')
        index = equation(degree) if degree is not None else ''
        inner = equation(node.find(M + 'e'))
        return f'root({index}, {inner})' if index else f'sqrt({inner})'
    if node.tag in MATH_CONTAINERS:
        return ''.join(equation(child) for child in node)
    tokens = ''.join(text.text or '' for text in node.iter(M + 't'))
    return f'[equation layout: {tokens}; review slide]' if tokens else ''


def inline(node):
    if node.tag == A + 't':
        return node.text or ''
    if node.tag == A + 'br':
        return '\n'
    if node.tag in (M + 'oMathPara', M + 'oMath'):
        return equation(node)
    return ''.join(inline(child) for child in node)


def slide_content(node):
    if node.tag == A + 'p':
        paragraph = inline(node).strip()
        if paragraph:
            yield paragraph
        return
    if node.tag == A + 'tbl':
        yield 'Table:'
        for index, row in enumerate(node.findall(A + 'tr'), 1):
            values = [' / '.join(inline(p).strip().replace('\n', ' ') for p in cell.iter(A + 'p'))
                      .replace('|', r'\|') for cell in row.findall(A + 'tc')]
            yield f'  Row {index} | ' + ' | '.join(values) + ' |'
        return
    if node.tag in (P + 'pic', A + 'blip'):
        yield '[Image: review the original slide for labels and connections.]'
        return
    for child in node:
        yield from slide_content(child)


def slides(archive):
    manifest = ET.fromstring(archive.read('ppt/presentation.xml'))
    links = ET.fromstring(archive.read('ppt/_rels/presentation.xml.rels'))
    targets = {link.get('Id'): link.get('Target') for link in links
               if link.get('Type', '').endswith('/slide') and link.get('TargetMode') != 'External'}
    for slide in manifest.findall(f'{P}sldIdLst/{P}sldId'):
        target = targets.get(slide.get(R + 'id'))
        if not target:
            raise ValueError('Presentation has a slide with no internal relationship.')
        yield target.lstrip('/') if target.startswith('/') else posixpath.normpath(posixpath.join('ppt', target))


def read_spec(path):
    suffix = path.suffix.lower()
    if suffix in ('.txt', '.md'):
        return path.read_text(encoding='utf-8-sig')
    if suffix != '.pptx':
        raise ValueError('Use a .pptx, .txt or .md specification.')
    output = []
    with ZipFile(path) as archive:
        for number, part in enumerate(slides(archive), 1):
            root = ET.fromstring(archive.read(part))
            select_alternates(root)
            content = root.find(f'{P}cSld/{P}spTree')
            output.append(f'## Slide {number}\n' + '\n'.join(slide_content(content) if content is not None else ()))
    return '\n\n'.join(output) + '\n'
