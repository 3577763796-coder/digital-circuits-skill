"""Native regression for a hierarchical write pointer, routing diagnostics and injected faults."""

import argparse
from copy import deepcopy
import json
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory
from xml.etree import ElementTree as ET


CLI = Path(__file__).resolve().parents[1] / 'digital-circuits' / 'scripts' / 'digital_project.py'


def layout(path, parts):
    tree = ET.Element('circuit')
    ET.SubElement(tree, 'version').text = '2'
    ET.SubElement(tree, 'attributes')
    elements = ET.SubElement(tree, 'visualElements')
    for kind, label, x, y, bits in parts:
        element = ET.SubElement(elements, 'visualElement')
        ET.SubElement(element, 'elementName').text = kind
        attrs = ET.SubElement(element, 'elementAttributes')
        for key, tag, value in [('Label', 'string', label), ('Bits', 'int', bits)]:
            if value is not None:
                entry = ET.SubElement(attrs, 'entry')
                ET.SubElement(entry, 'string').text = key
                ET.SubElement(entry, tag).text = str(value)
        ET.SubElement(element, 'pos', x=str(x), y=str(y))
    ET.SubElement(tree, 'wires')
    ET.ElementTree(tree).write(path, encoding='utf-8', xml_declaration=True)


def write(path, value):
    path.write_text(json.dumps(value), encoding='utf-8')


def smoke(root, jar, java):
    def run(*args, error=None):
        command = [sys.executable, str(CLI), *args]
        if args[0] in ('verify', 'inspect'):
            command.extend(['--jar', str(jar), '--java', java])
        result = subprocess.run(command, cwd=root, capture_output=True, text=True, errors='replace', timeout=90)
        log = result.stdout + result.stderr
        if error:
            assert result.returncode and error in log, (args, log)
        else:
            assert result.returncode == 0, (args, log)
        return log

    ports = [('In', 'write', 80, 100, 1), ('In', 'clk', 80, 180, 1), ('In', 'reset', 80, 260, 1)]
    leaf = 'pointer.dig'
    top = 'main.dig'
    plan = {}
    for sheet, symbol, output, signals in [
            (leaf, 'Counter', 'out', ['en', 'C', 'clr']),
            (top, leaf, 'address', ['write', 'clk', 'reset'])]:
        parts = [*ports, (symbol, None, 320, 160, 2 if sheet == leaf else None), ('Out', 'address', 600, 180, 2)]
        layout(root/'layout.dig', parts)
        terminals = []
        for i, name in enumerate(['write', 'clk', 'reset']):
            terminals.extend([{'element': i, 'pin': 'out', 'net': name}, {'element': 3, 'pin': signals[i], 'net': name}])
        terminals.extend([{'element': 3, 'pin': output, 'net': 'address'}, {'element': 4, 'pin': 'in', 'net': 'address'}])
        if sheet == leaf:
            terminals.append({'element': 3, 'pin': 'ovf', 'net': None})
        plan[sheet] = terminals
        write(root/'plan.json', plan)
        run('inspect', 'layout.dig', '--out', 'pins.json')
        guides = {'zones': {'controls': [0, 1, 2], 'state': [3], 'display': [4]},
                  'channels': [{'net': 'write', 'axis': 'horizontal', 'at': 100, 'from': 100, 'to': 280}]}
        write(root/'guides.json', guides)
        run('route', 'layout.dig', '--pins', 'pins.json', '--plan', 'plan.json', '--out', sheet,
            '--guides', 'guides.json', '--report', sheet + '.json')
        report = json.loads((root/(sheet + '.json')).read_text())
        assert report['nets']['address']['zones'] == ['display', 'state']
        assert len(report['rankings']['zone_count']) == 4
        assert all(item['length'] > 0 and len(item['path']) == 2 for item in report['nets'].values())

    cycles = {'clock': 'clk', 'inputs': ['write', 'reset'], 'outputs': ['address'], 'cycles': []}
    previous = 0
    for enable, reset, expected in [(1, 1, 0), (1, 0, 1), (1, 0, 2), (1, 0, 3), (1, 0, 0),
                                    (1, 0, 1), (0, 0, 1), (1, 1, 0), (0, 0, 0)]:
        cycles['cycles'].append({'drive': {'write': enable, 'reset': reset}, 'before': {'address': previous},
                                 'rising': {'address': expected}, 'falling': {'address': expected}})
        previous = expected
    # Establish the initial state on the first synchronous reset edge.
    del cycles['cycles'][0]['before']
    write(root/'cycles.json', cycles)
    base = ['verify', top, '--strict', '--plan', 'plan.json', '--no-tunnels', '--cycles', 'cycles.json']
    assert '9 cycles' in run(*base)
    assert 'No functional test cases ran' in run('verify', top, '--strict', '--plan', 'plan.json')
    run('verify', top, '--strict', '--plan', 'plan.json', '--expect-tests', '1',
        error='Expected 1 passing test cases, found 0')

    # A connected pin disappears from the written spec. A partial comparison cannot see it.
    omitted = plan[leaf].pop(0)
    write(root/'plan.json', plan)
    run(*base, error='pointer.dig: unplanned pins: 0:write.out')
    plan[leaf].insert(0, omitted)
    omitted['net'] = None
    write(root/'plan.json', plan)
    run(*base, error='pointer.dig: expected open pin 0:write.out')
    omitted['net'] = 'write'
    write(root/'plan.json', {top: plan[top]})
    run(*base, error="Missing: ['pointer.dig']")
    write(root/'plan.json', plan)

    # Bypass the physical write input with a constant 1 on the same wire.
    damaged = ET.parse(root/leaf)
    part = damaged.findall('./visualElements/visualElement')[0]
    # Preserve the parent interface and its ordering when moving the write pin off the wire.
    spare = deepcopy(part)
    part.find('pos').set('x', '20')
    spare.find('elementName').text = 'Const'
    damaged.find('visualElements').append(spare)
    spare.find('elementAttributes').clear()
    entry = ET.SubElement(spare.find('elementAttributes'), 'entry')
    ET.SubElement(entry, 'string').text = 'Value'
    ET.SubElement(entry, 'long').text = '1'
    damaged.write(root/leaf, encoding='utf-8', xml_declaration=True)
    run('verify', top, '--cycles', 'cycles.json', error='Cycle 7 rising: address expected 1, observed 2')
    # Check guide geometry and detour units independently from the electrical round trip.
    layout(root/'bus-layout.dig', [('In', 'D', 80, 100, 4), ('Out', 'Q', 600, 100, 4)])
    write(root/'bus-plan.json', {'bus.dig': [{'element': 0, 'pin': 'out', 'net': 'data'},
                                            {'element': 1, 'pin': 'in', 'net': 'data'}]})
    write(root/'track.json', {'channels': [{'net': 'data', 'axis': 'horizontal', 'at': 160,
                                            'from': 120, 'to': 560}]})
    run('inspect', 'bus-layout.dig', '--out', 'bus-pins.json')
    for name, flags, extra in [('straight', [], 0), ('bus', ['--guides', 'track.json'], 120)]:
        run('route', 'bus-layout.dig', '--pins', 'bus-pins.json', '--plan', 'bus-plan.json',
            '--circuit-key', 'bus.dig', '--out', name + '.dig', '--report', name + '.json', *flags)
        data = json.loads((root/(name + '.json')).read_text())['nets']['data']
        assert data['max_detour'] == extra and data['length'] == 520 + extra
    spans = [list(wire) for wire in ET.parse(root/'bus.dig').findall('./wires/wire')]
    assert any(a.get('y') == b.get('y') == '160' and int(a.get('x')) <= 120 and int(b.get('x')) >= 560
               for a, b in spans)
    run('verify', 'bus.dig', '--plan', 'bus-plan.json', '--strict')
    print('Verified strict hierarchy, guided routes, nine pointer cycles and four injected faults.')


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--jar', required=True, type=Path)
    parser.add_argument('--java', default='java')
    args = parser.parse_args()
    with TemporaryDirectory(prefix='digital-complex-') as folder:
        smoke(Path(folder), args.jar.resolve(), args.java)
