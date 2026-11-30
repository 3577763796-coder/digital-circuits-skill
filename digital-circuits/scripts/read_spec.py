"""Read specification text with slide, table, and equation context."""

import posixpath
import shutil
import subprocess
from pathlib import Path
from tempfile import TemporaryDirectory
from xml.etree import ElementTree as ET
from zipfile import ZipFile


OFFICE = 'http://schemas.openxmlformats.org/'
A = '{' + OFFICE + 'drawingml/2006/main}'
M = '{' + OFFICE + 'officeDocument/2006/math}'
P = '{' + OFFICE + 'presentationml/2006/main}'
W = '{' + OFFICE + 'wordprocessingml/2006/main}'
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
    return f'[equation layout: {tokens}; review original]' if tokens else ''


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


def word_inline(node):
    if node.tag in {W + 'del', W + 'moveFrom'}:
        return ''
    if node.tag == W + 't':
        return node.text or ''
    if node.tag == W + 'tab':
        return '\t'
    if node.tag in {W + 'br', W + 'cr'}:
        return '\n'
    if node.tag in {M + 'oMath', M + 'oMathPara'}:
        return equation(node)
    if node.tag in {W + 'drawing', W + 'pict', W + 'object'}:
        return '[Figure: review the original document.]'
    return ''.join(word_inline(child) for child in node)


def word_content(node):
    if node.tag in {W + 'del', W + 'moveFrom'}:
        return
    if node.tag == W + 'p':
        paragraph = word_inline(node).strip()
        if paragraph:
            style = node.find(f'{W}pPr/{W}pStyle')
            name = style.get(W + 'val', '') if style is not None else ''
            if name == 'Title' or name.startswith('Heading'):
                prefix = '#' if name == 'Title' else '##'
                yield f'{prefix} {paragraph}'
            else:
                yield paragraph
        return
    if node.tag == W + 'tbl':
        yield 'Table:'
        for index, row in enumerate(node.findall(W + 'tr'), 1):
            cells = [' / '.join(word_content(cell)).replace('\n', ' ').replace('|', r'\|')
                     for cell in row.findall(W + 'tc')]
            yield f'  Row {index} | ' + ' | '.join(cells) + ' |'
        return
    for child in node:
        yield from word_content(child)


def word_document(path):
    with ZipFile(path) as archive:
        body = ET.fromstring(archive.read('word/document.xml'))
        select_alternates(body)
        blocks = list(word_content(body))
        for part, heading in [('footnotes', 'Footnotes'), ('endnotes', 'Endnotes')]:
            name = f'word/{part}.xml'
            if name in archive.namelist():
                notes = ET.fromstring(archive.read(name))
                select_alternates(notes)
                text = list(word_content(notes))
                if text:
                    blocks.extend([f'## {heading}', *text])
    return '\n'.join(blocks) + '\n'


def pdf_command(argv, timeout):
    result = subprocess.run(argv, stdin=subprocess.DEVNULL, capture_output=True, timeout=timeout,
                            encoding='utf-8', errors='replace')
    if result.returncode:
        raise ValueError(f'{Path(argv[0]).name} could not read PDF: {result.stderr.strip()}')
    return result.stdout


def pdf_pages(path, timeout):
    converter = shutil.which('pdftotext')
    if converter:
        text = pdf_command([converter, '-layout', '-enc', 'UTF-8', str(path), '-'], timeout)
        pages = text.split('\f')
        return pages[:-1] if text.endswith('\f') else pages
    try:
        from pypdf import PdfReader
        from pypdf.errors import PdfReadError
    except ImportError as error:
        raise ValueError('PDF text extraction needs pdftotext (Poppler) or pypdf>=5 in this Python environment.') from error
    try:
        with path.open('rb') as stream:
            return [page.extract_text(extraction_mode='layout') or '' for page in PdfReader(stream).pages]
    except PdfReadError as error:
        raise ValueError(f'Could not read {path.name}: {error}') from error


def ocr_page(path, number, language, timeout):
    render, ocr = shutil.which('pdftoppm'), shutil.which('tesseract')
    if not render or not ocr:
        raise ValueError('PDF OCR needs both pdftoppm (Poppler) and Tesseract on PATH.')
    with TemporaryDirectory(prefix='digital-spec-ocr-') as directory:
        prefix = Path(directory)/'page'
        pdf_command([render, '-f', str(number), '-l', str(number), '-singlefile',
                     '-scale-to', '2400', '-png', str(path), str(prefix)], timeout)
        return pdf_command([ocr, str(prefix.with_suffix('.png')), 'stdout', '-l', language], timeout)


def pdf_document(path, ocr, language, timeout):
    output = []
    for number, page in enumerate(pdf_pages(path, timeout), 1):
        section = f'## Page {number}'
        if ocr == 'all' or (ocr == 'missing' and not page.strip()):
            page = ocr_page(path, number, language, timeout)
            section += ' (OCR)'
        text = page.strip('\r\n')
        output.append(f'{section}\n' + (text if text.strip() else '[No text recovered. Review the page image or use OCR.]'))
    return '\n\n'.join(output) + '\n'


def read_spec(path, ocr=None, ocr_language='eng', timeout=60):
    suffix = path.suffix.lower()
    if ocr and suffix != '.pdf':
        raise ValueError('OCR options apply to PDF input.')
    if suffix in ('.txt', '.md'):
        return path.read_text(encoding='utf-8-sig')
    if suffix == '.docx':
        return word_document(path)
    if suffix == '.pdf':
        return pdf_document(path, ocr, ocr_language, timeout)
    if suffix != '.pptx':
        raise ValueError('Use a .pptx, .docx, .pdf, .txt or .md specification.')
    output = []
    with ZipFile(path) as archive:
        for number, part in enumerate(slides(archive), 1):
            root = ET.fromstring(archive.read(part))
            select_alternates(root)
            content = root.find(f'{P}cSld/{P}spTree')
            output.append(f'## Slide {number}\n' + '\n'.join(slide_content(content) if content is not None else ()))
    return '\n\n'.join(output) + '\n'
