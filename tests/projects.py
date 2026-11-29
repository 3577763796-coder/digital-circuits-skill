"""Exercise nested project delivery and native peripheral scenarios with original fixtures."""

import argparse
import json
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory
from xml.etree import ElementTree as ET
from zipfile import ZipFile

from complex import CLI, layout, write


def attributes(tree, index, **fields):
    element = tree.findall('./visualElements/visualElement')[index]
    target = element.find('elementAttributes')
    for key, (tag, value) in fields.items():
        entry = ET.SubElement(target, 'entry')
        ET.SubElement(entry, 'string').text = key
        ET.SubElement(entry, tag).text = str(value)


def runner(root, jar, java):
    def run(*args, error=None):
        cmd = [sys.executable, str(CLI), *args]
        if args[0] != 'route':
            cmd.extend(['--jar', str(jar), '--java', java])
        result = subprocess.run(cmd, cwd=root, capture_output=True, text=True, errors='replace', timeout=90)
        log = result.stdout + result.stderr
        assert (result.returncode and error in log) if error else not result.returncode, (args, log)
        return log
    return run


def packages(root, run):
    for dir_name in ('circuits', 'blocks', 'code', 'firmware'):
        (root/dir_name).mkdir()
    layout(root/'main.dig', [('core.dig', 'core', 200, 200, None)])
    layout(root/'circuits/core.dig', [('leaf.dig', 'nested', 220, 140, None),
                                     ('ExternalFile', 'HDL block', 400, 260, None)])
    tree = ET.parse(root/'circuits/core.dig')
    attributes(tree, 1, CodeFile=('file', 'logic.v'), Inputs=('string', 'a:1'), Outputs=('string', 'q:1'))
    tree.write(root/'circuits/core.dig', encoding='utf-8')
    layout(root/'blocks/leaf.dig', [('ROM', 'program', 220, 180, 8),
                                    ('ROM', 'embedded', 400, 260, 8)])
    tree = ET.parse(root/'blocks/leaf.dig')
    attributes(tree, 0, autoReload=('boolean', 'true'), lastDataFile=('file', 'firmware/image.hex'))
    attributes(tree, 1, lastDataFile=('file', 'old-import.hex'))
    tree.write(root/'blocks/leaf.dig', encoding='utf-8')
    (root/'code/logic.v').write_text('module logic(input a, output q); assign q = a; endmodule\n', encoding='utf-8')
    image = root/'firmware/image.hex'
    image.write_text('v2.0 raw\n12 34\n', encoding='utf-8')
    (root/'notes.txt').write_text('Project notes.\n', encoding='utf-8')
    (root/'unreferenced.txt').write_text('Unrelated file.\n', encoding='utf-8')
    run('inspect', 'main.dig', '--out', 'before.json')
    snapshot = json.loads((root/'before.json').read_text())
    assert set(snapshot['dependencies']) == {'circuits/core.dig', 'blocks/leaf.dig'}
    assert set(snapshot['assets']) == {'code/logic.v', 'firmware/image.hex'}
    assert snapshot['assets']['firmware/image.hex']['uses'][0]['sheet'] == 'blocks/leaf.dig'
    assert not snapshot['unresolved_assets']
    assert '3 reachable .dig file(s), 2 external file(s)' in run('verify', 'main.dig', '--local-project')
    run('package', 'main.dig', '--out', 'project.zip', '--include', 'notes.txt')
    with ZipFile(root/'project.zip') as archive:
        assert set(archive.namelist()) == {'main.dig', 'circuits/core.dig', 'blocks/leaf.dig',
                                           'code/logic.v', 'firmware/image.hex', 'notes.txt'}
        archive.extractall(root.parent/'delivery')
    run('verify', '../delivery/main.dig', '--local-project')
    image.write_text('v2.0 raw\n56 78\n', encoding='utf-8')
    log = run('verify', 'main.dig', '--baseline', 'before.json', error='firmware/image.hex: external dependency changed')
    assert 'blocks/leaf.dig: program' in log and 'core #' in log
    image.unlink()
    run('verify', 'main.dig', '--local-project', error="ROM data 'firmware/image.hex': File is missing")
    run('package', 'main.dig', '--out', 'missing.zip', error='firmware/image.hex')
    assert not (root/'missing.zip').exists()
    image.write_text('v2.0 raw\n12 34\n', encoding='utf-8')
    (root/'logic.v').write_text('// New root file.\n', encoding='utf-8')
    # A directly referenced file beats a library search for the same basename.
    run('inspect', 'main.dig', '--out', 'root-hdl.json')
    assert 'logic.v' in json.loads((root/'root-hdl.json').read_text())['assets']
    print('Verified relocated child sheets, HDL and ROM data, clean extraction, and missing or changed files.')


def peripherals(root, run):
    parts = [('In', 'clock', 100, 240, 1), ('In', 'capture', 100, 320, 1),
             ('In', 'show', 100, 680, 1), ('Keyboard', 'keys', 300, 260, None),
             ('RAMDualAccess', 'buffer', 640, 280, 16), ('Splitter', '', 860, 380, None),
             ('GraphicCard', 'display', 1120, 500, None), ('Const', '', 300, 520, 1),
             ('Const', '', 320, 580, 2), ('Const', '', 340, 640, 5), ('In', 'advance', 100, 160, 1)]
    layout(root/'placed.dig', parts)
    tree = ET.parse(root/'placed.dig')
    attributes(tree, 4, AddrBits=('int', 2))
    attributes(tree, 5, **{'Input Splitting': ('string', '16'), 'Output Splitting': ('string', '1,15')})
    attributes(tree, 6, graphicWidth=('int', 8), graphicHeight=('int', 2))
    for index in (7, 8, 9):
        attributes(tree, index, Value=('long', 0))
    tree.write(root/'placed.dig', encoding='utf-8')
    nets = [
        [(0, 'out'), (4, 'C'), (6, 'C')],
        [(10, 'out'), (3, 'C')],
        [(1, 'out'), (3, 'en'), (4, 'str')],
        [(2, 'out'), (6, 'str')],
        [(3, 'D'), (4, '1Din')],
        [(4, '2D'), (5, '0-15')],
        [(5, '0'), (6, 'D')],
        [(7, 'out'), (4, 'ld'), (6, 'ld'), (6, 'B')],
        [(8, 'out'), (4, '1A'), (4, '2A')],
        [(9, 'out'), (6, 'A')],
    ]
    plan = [{'element': index, 'pin': pin, 'net': f'signal{number}'} for number, group in enumerate(nets)
            for index, pin in group]
    next(item for item in plan if item['element'] == 6 and item['pin'] == 'D')['exit'] = 'right'
    write(root/'plan.json', {'peripheral.dig': plan})
    run('inspect', 'placed.dig', '--out', 'pins.json')
    run('route', 'placed.dig', '--pins', 'pins.json', '--plan', 'plan.json', '--out', 'peripheral.dig')
    blank = [[0]*8 for _ in range(2)]
    lit = [[1] + [0]*7, [0]*8]
    steps = [
        {'keys': 'A', 'inputs': {'capture': 0, 'show': 0, 'advance': 0},
         'ticks': 1, 'consumed': 0, 'pixels': blank},
        {'inputs': {'capture': 1}, 'ticks': 1, 'consumed': 0, 'ram': {'buffer': {'0': 65}}},
        {'inputs': {'advance': 1}, 'consumed': 1},
        {'inputs': {'capture': 0, 'show': 1}, 'ticks': 1, 'pixels': lit,
         'screen_zero': [{'start': 16, 'count': 16}]},
        {'keys': [66], 'inputs': {'capture': 1, 'show': 0, 'advance': 0},
         'ticks': 1, 'consumed': 1, 'ram': {'buffer': {'0': 66}}},
        {'inputs': {'advance': 1}, 'consumed': 2},
        {'inputs': {'capture': 0, 'show': 1}, 'ticks': 1, 'pixels': blank},
    ]
    spec = {'keyboard': 'keys', 'clock': 'clock', 'screen': {'label': 'display', 'width': 8, 'height': 2},
            'cases': [{'name': 'Two keys', 'steps': steps}, {'name': 'Fresh case', 'steps': [
                {'consumed': 0, 'ram': {'buffer': {'0': 0}}, 'pixels': blank}]}]}
    write(root/'io.json', spec)
    assert 'Peripheral scenarios passed: 2 cases' in run('verify', 'peripheral.dig', '--peripherals', 'io.json')
    steps[1]['ram']['buffer']['0'] = 64
    write(root/'io.json', spec)
    run('verify', 'peripheral.dig', '--peripherals', 'io.json',
        error="Two keys, step 2: RAM 'buffer' address 0: expected 64, observed 65.")
    steps[1]['ram']['buffer']['0'] = 65
    steps[3]['pixels'] = blank
    write(root/'io.json', spec)
    run('verify', 'peripheral.dig', '--peripherals', 'io.json',
        error="Two keys, step 4: Screen 'display' pixel (0, 0), address 0: expected 0, observed 1.")
    print('Verified real keyboard queue, RAM and framebuffer, including injected mismatches and fresh state.')


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--jar', required=True, type=Path)
    parser.add_argument('--java', default='java')
    parser.add_argument('--peripherals', action='store_true')
    options = parser.parse_args()
    with TemporaryDirectory(prefix='digital-projects-') as directory:
        root = Path(directory)
        project = root/'project'
        project.mkdir()
        packages(project, runner(project, options.jar.resolve(), options.java))
        if options.peripherals:
            io = root/'peripherals'
            io.mkdir()
            peripherals(io, runner(io, options.jar.resolve(), options.java))
