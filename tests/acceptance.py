"""Verify specification extraction, firmware execution and submission contracts."""

import argparse
import json
from pathlib import Path
import shutil
import subprocess
import sys
from tempfile import TemporaryDirectory
from xml.etree import ElementTree as ET
from zipfile import ZipFile

from complex import CLI, layout, write
from projects import attributes


def runner(root, jar, java):
    def run(*args, error=None):
        engine = [] if args[0] in {'assemble', 'read-spec', 'check-submission', 'route'} else [
            '--jar', str(jar), '--java', java]
        result = subprocess.run([sys.executable, str(CLI), *args, *engine], cwd=root,
                                capture_output=True, encoding='utf-8', errors='replace', timeout=100)
        log = result.stdout + result.stderr
        assert (result.returncode != 0 and error in log) if error else result.returncode == 0, (args, log)
        return log
    return run


def firmware(root, run, customasm):
    (root/'isa.asm').write_text('#ruledef demo {\n  SET {x: u8} => 0x12 @ x\n}\n', encoding='ascii')
    (root/'first.asm').write_text('SET 0x34\nSET 0xf0\n', encoding='ascii')
    (root/'second.asm').write_text('SET 0x42\n', encoding='ascii')
    (root/'expected.hex').write_text(':04000000123412F0B4\n:00000001FF\n', encoding='ascii')
    (root/'bad.hex').write_text(':04000000123412F0B5\n:00000001FF\n', encoding='ascii')
    run('assemble', 'isa.asm', 'first.asm', '--out', 'bad-build.hex',
        '--customasm', customasm, '--expect-hex', 'bad.hex', error='checksum')
    assert not (root/'bad-build.hex').exists()
    run('assemble', 'isa.asm', 'first.asm', '--out', 'built.hex',
        '--customasm', customasm, '--expect-hex', 'expected.hex')

    sheet = root/'placed.dig'
    layout(sheet, [('In', 'Addr', 80, 100, 2), ('Const', '', 80, 240, 1),
                   ('ROM', 'Program', 280, 100, 16), ('Register', '', 520, 100, 16),
                   ('In', 'Clk', 80, 340, 1), ('Out', 'Q', 740, 100, 16),
                   ('In', 'Write', 80, 420, 1)])
    tree = ET.parse(sheet)
    attributes(tree, 1, Value=('long', 1))
    attributes(tree, 2, AddrBits=('int', 2), autoReload=('boolean', 'true'),
               lastDataFile=('file', 'missing-editor-image.hex'))
    tree.write(sheet, encoding='utf-8')
    nets = {'address': [(0, 'out'), (2, 'A')], 'select': [(1, 'out'), (2, 'sel')],
            'data': [(2, 'D'), (3, 'D')], 'clock': [(4, 'out'), (3, 'C')],
            'result': [(3, 'Q'), (5, 'in')], 'write': [(6, 'out'), (3, 'en')]}
    plan = [{'element': index, 'pin': pin, 'net': name} for name, endpoints in nets.items()
            for index, pin in endpoints]
    write(root/'plan.json', {'main.dig': plan})
    run('inspect', 'placed.dig', '--out', 'pins.json')
    run('route', 'placed.dig', '--pins', 'pins.json', '--plan', 'plan.json', '--out', 'main.dig')
    original = (root/'main.dig').read_bytes()

    steps = [
        {'inputs': {'Addr': 0, 'Write': 1}, 'ticks': 1,
         'phases': {'before': {'Q': 0}, 'rising': {'Q': '0x1234'}, 'falling': {'Q': '0x1234'}}},
        {'inputs': {'Addr': 1, 'Write': 0}, 'ticks': 2, 'signals': {'Q': '0x1234'}},
        {'inputs': {'Write': 1}, 'ticks': 1, 'signals': {'Q': '0x12f0'}},
    ]
    writes = [{'name': 'register writes', 'phase': 'rising', 'when': {'Write': 1},
               'expect': [{'Addr': 0, 'Q': '0x1234'}, {'Addr': 1, 'Q': '0x12f0'}]}]
    cases = [
        {'name': 'Edge and write sequence', 'sources': ['first.asm'],
         'expected_hex': 'expected.hex', 'steps': steps, 'events': writes},
        {'name': 'Fresh ROM and model', 'sources': ['second.asm'], 'steps': [
            {'inputs': {'Addr': 0, 'Write': 1}, 'ticks': 1,
             'phases': {'before': {'Q': 0}, 'rising': {'Q': '0x1242'}}}]},
    ]
    suite = {'rules': ['isa.asm'], 'rom': 'Program', 'word_bits': 16, 'big_endian': True,
             'clock': 'Clk', 'trace': ['Addr', 'Write', 'Q'], 'cases': cases}
    write(root/'suite.json', suite)
    verify = ('verify', 'main.dig', '--assembly', 'suite.json', '--customasm', customasm)
    log = run(*verify, '--trace-out', 'trace.json')
    assert "Event 'register writes' (rising): 4 samples, 2 matches." in log, log
    trace = json.loads((root/'trace.json').read_text(encoding='utf-8'))
    assert 'rising' in str(trace) and 'falling' in str(trace), trace
    writes[0]['expect'].pop()
    write(root/'suite.json', suite)
    run(*verify, error="Tick 4 rising, event 'register writes' #2: unexpected extra event")
    quiet = {'name': 'forbid writes', 'phase': 'before', 'when': {'Write': 1}, 'expect': []}
    step = {'inputs': {'Write': 0}, 'ticks': 8, 'signals': {'Q': 0}}
    suite['cases'] = [{'name': 'Disabled', 'sources': ['first.asm'], 'steps': [step], 'events': [quiet]}]
    write(root/'suite.json', suite)
    assert "Event 'forbid writes' (before): 8 samples, 0 matches." in run(*verify)
    for ticks, until in [(0, None), (8, {'signal': 'Q', 'value': 0})]:
        step['ticks'] = ticks
        if until is not None:
            step['until'] = until
        write(root/'suite.json', suite)
        run(*verify, error="Event 'forbid writes' (before): 0 samples, 0 matches")
    (root/'oversize.asm').write_text('SET 0x42\n' * 5, encoding='ascii')
    suite['cases'] = [{'name': 'Oversized program', 'sources': ['oversize.asm'], 'steps': steps}]
    write(root/'suite.json', suite)
    run(*verify, error="Program word address 0x4 exceeds ROM 'Program' capacity of 4 words.")
    assert (root/'main.dig').read_bytes() == original
    print('Verified two assembly cases, independent Intel HEX, ROM capacity, phase samples and an unexpected write.')


def template_and_archive(root, run):
    (root/'starter.dig').write_bytes((root/'main.dig').read_bytes())
    tree = ET.parse(root/'main.dig')
    rom = tree.findall('./visualElements/visualElement')[2]
    marker = rom.find("elementAttributes/entry[string='lastDataFile']/file")
    assert marker is not None
    marker.text = 'program.hex'
    tree.write(root/'configured.dig', encoding='utf-8')
    run('template-check', 'starter.dig', 'configured.dig', error='protected attributes')
    allow = ('--allow-attribute', 'Program.lastDataFile')
    run('template-check', 'starter.dig', 'configured.dig', *allow)
    tree.find('wires').clear()
    tree.write(root/'broken.dig', encoding='utf-8')
    run('template-check', 'starter.dig', 'broken.dig', *allow, error='disconnected or split')

    write(root/'contract.json', {'archive_pattern': r'build-[0-9]+\.zip',
                                 'required': ['main.dig', 'code/program.hex'], 'allowed': ['notes.md']})
    with ZipFile(root/'build-1.zip', 'w') as archive:
        archive.write(root/'configured.dig', 'main.dig')
        archive.write(root/'built.hex', 'code/program.hex')
    run('check-submission', 'build-1.zip', '--contract', 'contract.json')
    shutil.copyfile(root/'build-1.zip', root/'wrong-name.zip')
    run('check-submission', 'wrong-name.zip', '--contract', 'contract.json', error='Archive filename')
    with ZipFile(root/'build-1.zip', 'a') as archive:
        archive.writestr('scratch.txt', 'unexpected')
    run('check-submission', 'build-1.zip', '--contract', 'contract.json', error="Unexpected: ['scratch.txt']")
    print('Verified template attribute allowances and disconnected nets, plus exact ZIP name and file checks.')


def documents(root, run, ocr):
    from reportlab.pdfgen import canvas
    from PIL import Image, ImageDraw, ImageFont

    word = '''<w:document xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main"
      xmlns:m="http://schemas.openxmlformats.org/officeDocument/2006/math"><w:body>
      <w:p><w:pPr><w:pStyle w:val="Heading1"/></w:pPr><w:r><w:t>Bus sizing</w:t></w:r></w:p>
      <w:p><m:oMath><m:r><m:t>16</m:t></m:r></m:oMath><w:r><w:t>-bit output</w:t></w:r></w:p>
      <w:tbl><w:tr><w:tc><w:p><w:r><w:t>Data</w:t></w:r></w:p></w:tc>
      <w:tc><w:p><w:r><w:t>output</w:t></w:r></w:p></w:tc></w:tr></w:tbl>
      </w:body></w:document>'''
    with ZipFile(root/'design.docx', 'w') as archive:
        archive.writestr('word/document.xml', word)
    result = run('read-spec', 'design.docx')
    assert all(text in result for text in ('## Bus sizing', '16-bit output', 'Row 1 | Data | output |')), result

    scan = Image.new('L', (800, 180), color=255)
    ImageDraw.Draw(scan).text((52, 45), 'OUTPUT 16 BITS', fill=0, font=ImageFont.load_default(size=62))
    scan.save(root/'scan.png')
    pdf = canvas.Canvas(str(root/'design.pdf'), pagesize=(420, 290))
    pdf.drawString(32, 190, 'Digital timing specification')
    pdf.showPage()
    pdf.drawImage(str(root/'scan.png'), 20, 100, width=375, height=84)
    pdf.save()
    result = run('read-spec', 'design.pdf')
    assert all(text in result for text in ('## Page 1', 'Digital timing specification', '## Page 2', 'No text recovered')), result
    if ocr:
        result = run('read-spec', 'design.pdf', '--ocr', 'missing')
        assert 'Page 1 (OCR)' not in result and '## Page 2 (OCR)' in result and 'OUTPUT 16 BITS' in result, result
    print('Verified Word headings, inline equations and tables, PDF page context and scan detection'
          + (', plus Tesseract OCR.' if ocr else '.'))


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--jar', type=Path, required=True)
    parser.add_argument('--java', default='java')
    parser.add_argument('--customasm', default='customasm')
    parser.add_argument('--ocr', action='store_true')
    args = parser.parse_args()
    assembler = shutil.which(args.customasm)
    assert assembler, 'Use --customasm to select an installed customasm executable.'
    with TemporaryDirectory(prefix='digital-acceptance-') as folder:
        root = Path(folder)
        run = runner(root, args.jar.resolve(), args.java)
        firmware(root, run, str(Path(assembler).resolve()))
        template_and_archive(root, run)
        documents(root, run, args.ocr)
