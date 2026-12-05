"""Exercise specification extraction, interface diagnostics and native vector imports."""

import argparse
import json
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory
from zipfile import ZipFile

from complex import CLI, layout


def specification(path):
    presentation = '''
<p:presentation xmlns:p="http://schemas.openxmlformats.org/presentationml/2006/main"
 xmlns:r="http://schemas.openxmlformats.org/officeDocument/2006/relationships">
 <p:sldIdLst><p:sldId r:id="main"/><p:sldId r:id="appendix"/></p:sldIdLst>
</p:presentation>'''
    relationships = '''
<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">
 <Relationship Id="appendix" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/slide"
 Target="/ppt/slides/slide2.xml"/>
 <Relationship Id="main" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/slide"
 Target="slides/slide9.xml"/>
</Relationships>'''
    slide = '''
<p:sld xmlns:p="http://schemas.openxmlformats.org/presentationml/2006/main"
 xmlns:a="http://schemas.openxmlformats.org/drawingml/2006/main"
 xmlns:mc="http://schemas.openxmlformats.org/markup-compatibility/2006"
 xmlns:a14="http://schemas.microsoft.com/office/drawing/2010/main"
 xmlns:m="http://schemas.openxmlformats.org/officeDocument/2006/math">
 <p:cSld><p:spTree><p:sp><p:txBody><a:p>
  <a:r><a:t>Sample a </a:t></a:r>
  <mc:AlternateContent><mc:Choice Requires="a14"><a14:m><m:oMath><m:r><m:t>4</m:t></m:r></m:oMath></a14:m>
  </mc:Choice><mc:Fallback><a:r><a:t>fallback duplicate</a:t></a:r></mc:Fallback></mc:AlternateContent>
  <a:r><a:t>-bit word.</a:t></a:r>
 </a:p></p:txBody></p:sp><p:graphicFrame><a:graphic><a:graphicData><a:tbl><a:tr>
  <a:tc><a:txBody><a:p><a:r><a:t>Capacity</a:t></a:r></a:p></a:txBody></a:tc>
  <a:tc><a:txBody><a:p><a14:m><m:oMath><m:sSup>
   <m:e><m:r><m:t>2</m:t></m:r></m:e><m:sup><m:r><m:t>4</m:t></m:r></m:sup>
  </m:sSup></m:oMath></a14:m></a:p></a:txBody></a:tc>
 </a:tr></a:tbl></a:graphicData></a:graphic></p:graphicFrame><p:pic/></p:spTree></p:cSld>
</p:sld>'''
    with ZipFile(path, 'w') as archive:
        archive.writestr('ppt/presentation.xml', presentation)
        archive.writestr('ppt/_rels/presentation.xml.rels', relationships)
        archive.writestr('ppt/slides/slide9.xml', slide)
        archive.writestr('ppt/slides/slide2.xml', slide.replace('Sample a ', 'Appendix for a '))


def smoke(root, jar, java):
    def run(*args, errors=()):
        cmd = [sys.executable, str(CLI), *args]
        if args[0] in ('inspect', 'verify'):
            cmd.extend(['--jar', str(jar), '--java', java])
        result = subprocess.run(cmd, cwd=root, capture_output=True, text=True, errors='replace', timeout=90)
        log = result.stdout + result.stderr
        assert bool(result.returncode) == bool(errors) and all(message in log for message in errors), (args, log)
        return log

    specification(root/'spec.pptx')
    run('read-spec', 'spec.pptx', '--out', 'spec.md')
    spec = (root/'spec.md').read_text(encoding='utf-8')
    assert spec.startswith('## Slide 1\nSample a 4-bit word.\n')
    assert 'Row 1 | Capacity | (2)^(4) |' in spec and 'fallback duplicate' not in spec
    assert '[Image:' in spec and '## Slide 2\nAppendix for a 4-bit word.' in spec

    # The register holds a non-zero word while the driver is disabled and re-enabled.
    parts = [('In', 'data-in', 80, 100, 4), ('In', 'clk', 80, 180, 1),
             ('In', 'write', 80, 260, 1), ('Register', None, 300, 160, 4),
             ('In', 'enable', 400, 80, 1), ('Driver', None, 500, 160, 4),
             ('Out', 'status-out', 680, 160, 4)]
    layout(root/'placed.dig', parts)
    (root/'ports.json').write_text(json.dumps({'ports': [
        {'name': label, 'direction': {'In': 'input', 'Out': 'output'}[kind], 'bits': bits,
         'source': 'project specification'} for kind, label, _, _, bits in parts if label
    ]}), encoding='utf-8')
    rows = [
        'z 9 0 1 0',
        'z 9 1 1 0',
        '9 5 1 1 1',
        '9 5 0 1 1',
        '5 5 1 1 1',
        'X 5 0 0 0',
    ]
    header = 'status-out data-in clk write enable'
    table = '\n'.join(['# original sequence', header, *rows[:2], '', *rows[2:]]) + '\n'
    (root/'vectors.txt').write_text(table, encoding='utf-8-sig')
    run('check-interface', 'placed.dig', '--interface', 'ports.json', '--tests', 'vectors.txt')
    layout(root/'other.dig', [parts[0][:4] + (2,), *parts[1:4], ('In', 'mode', 400, 80, 3), *parts[5:]])
    run('check-interface', 'other.dig', '--interface', 'ports.json', '--tests', 'vectors.txt',
        errors=("'data-in' (project specification): expected input, 4 bit(s), found input, 2 bit(s)",
                "test column 'enable' matches 0", "test header is missing input 'mode'"))

    nets = [
        [(0, 'out'), (3, 'D')], [(1, 'out'), (3, 'C')], [(2, 'out'), (3, 'en')],
        [(3, 'Q'), (5, 'in')], [(4, 'out'), (5, 'sel')], [(5, 'out'), (6, 'in')],
    ]
    plan = [{'element': index, 'pin': pin, 'net': f'net{number}'} for number, group in enumerate(nets)
            for index, pin in group]
    next(item for item in plan if item['element'] == 5 and item['pin'] == 'sel')['exit'] = 'up'
    (root/'plan.json').write_text(json.dumps({'main.dig': plan}), encoding='utf-8')
    run('inspect', 'placed.dig', '--out', 'pins.json')
    run('route', 'placed.dig', '--pins', 'pins.json', '--plan', 'plan.json', '--out', 'main.dig')
    assert '6 test rows passed' in run('verify', 'main.dig', '--tests', 'vectors.txt', '--expect-tests', '1')
    csv_rows = [header, *rows, '0xE 0b1110 C 1 1']
    (root/'vectors.csv').write_text('\n'.join(csv_rows).replace(' ', ','), encoding='utf-8')
    run('verify', 'main.dig', '--tests', 'vectors.csv')
    (root/'bad.tsv').write_text(table.replace('9 5 1 1 1', 'z 5 1 1 1').replace(' ', '\t'), encoding='utf-8')
    run('verify', 'main.dig', '--tests', 'bad.tsv', errors=('bad.tsv:6: status-out expected Z, observed 9',))
    (root/'bad.tsv').write_text(table.replace('z 9 0 1 0', '0 9 0 1 0').replace(' ', '\t'), encoding='utf-8')
    run('verify', 'main.dig', '--tests', 'bad.tsv', errors=('bad.tsv:3: status-out expected 0, observed Z',))

    # Fixed-width decimal exports can contain both octal-looking digits and 8 or 9.
    fixed = ['Z 000012 0 1 0', 'Z 000012 1 1 0', '12 000008 0 1 1', '000008 8 1 1 1']
    for suffix, sep in [('txt', ' '), ('tsv', '\t'), ('csv', ',')]:
        path = root/('fixed.' + suffix)
        path.write_text('\n'.join(sep.join(row.split()) for row in [header, *fixed]), encoding='utf-8')
        run('verify', 'main.dig', '--tests', path.name)
    (root/'wrong.txt').write_text('\n'.join([header, *fixed[:2], '10 0 0 1 1']), encoding='utf-8')
    run('verify', 'main.dig', '--tests', 'wrong.txt', errors=('wrong.txt:4: status-out expected 10, observed',))

    cycles = {'clock': 'clk', 'inputs': ['data-in', 'write', 'enable'], 'outputs': ['status-out'],
              'cycles': [{'drive': {'data-in': 9, 'write': 1, 'enable': 0}, 'rising': {'status-out': 'z'}},
                         {'drive': {'write': 0, 'enable': 1}, 'before': {'status-out': 9}}]}
    (root/'cycles.json').write_text(json.dumps(cycles), encoding='utf-8')
    run('verify', 'main.dig', '--cycles', 'cycles.json')
    print('Verified specification extraction, interface conflicts, clock ordering, high impedance and source lines.')


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--jar', required=True, type=Path)
    parser.add_argument('--java', default='java')
    args = parser.parse_args()
    with TemporaryDirectory(prefix='digital-requirements-') as directory:
        smoke(Path(directory), args.jar.resolve(), args.java)
