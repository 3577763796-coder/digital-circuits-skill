"""Regression for selective wiring and stale interfaces in an actual Digital project."""

import argparse
from collections import Counter
import json
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory
from xml.etree import ElementTree as ET

from complex import CLI, layout, write


def smoke(root, jar, java):
    engine = ['--jar', str(jar), '--java', java]

    def run(*args, error=None):
        result = subprocess.run([sys.executable, str(CLI), *args], cwd=root, capture_output=True,
                                text=True, errors='replace', timeout=90)
        log = result.stdout + result.stderr
        assert (result.returncode and error in log) if error else result.returncode == 0, (args, log)
        return log

    def net(name, *pins):
        return [{'instance': label, 'pin': pin, 'net': name} for label, pin in pins]

    def wires(file):
        return Counter(tuple(sorted(tuple(int(part.get(axis)) for axis in ('x', 'y')) for part in wire))
                       for wire in ET.parse(root/file).findall('./wires/wire'))

    layout(root/'leaf.dig', [('In', 'a', 80, 100, 4), ('Out', 'q', 420, 100, 4)])
    sheet = ET.parse(root/'leaf.dig')
    wire = ET.SubElement(sheet.find('wires'), 'wire')
    ET.SubElement(wire, 'p1', x='80', y='100')
    ET.SubElement(wire, 'p2', x='420', y='100')
    sheet.write(root/'leaf.dig', encoding='utf-8')
    parts = [('In', 'D', 80, 140, 4), ('leaf.dig', 'first', 300, 140, None),
             ('leaf.dig', 'second', 540, 160, None), ('Out', 'Q', 860, 180, 4),
             ('In', 'CTRL', 80, 340, 1), ('Out', 'COPY', 860, 340, 1)]
    layout(root/'layout.dig', parts)
    plan = [*net('data', ('D', 'out'), ('first', 'a')), *net('link', ('first', 'q'), ('second', 'a')),
            *net('result', ('second', 'q'), ('Q', 'in')), *net('ctrl', ('CTRL', 'out'), ('COPY', 'in'))]
    write(root/'plan.json', {'parent.dig': plan})
    run('inspect', 'layout.dig', '--out', 'layout.json', *engine)
    run('route', 'layout.dig', '--pins', 'layout.json', '--plan', 'plan.json', '--out', 'parent.dig')
    run('inspect', 'parent.dig', '--out', 'accepted.json', *engine)
    baseline = json.loads((root/'accepted.json').read_text())
    assert baseline['dependencies']['leaf.dig']['ports'][0]['bits'] == 4
    original_wires = wires('parent.dig')
    link_id = next(pin['net'] for pin in baseline['elements'][1]['pins'] if pin['name'] == 'q')
    unrelated = Counter(tuple(sorted((tuple(w['a']), tuple(w['b'])))) for w in baseline['wires']
                        if w['net'] != link_id)

    # Add an unused same-kind instance before the original instances, plus a monitor below the locked control wire.
    layout(root/'placed.dig', [('leaf.dig', 'third', 240, 520, None), *parts, ('Out', 'MON', 700, 460, 4)])
    source = ET.parse(root/'parent.dig')
    placed = ET.parse(root/'placed.dig')
    placed.getroot().remove(placed.find('wires'))
    placed.getroot().append(source.find('wires'))
    placed.write(root/'placed.dig', encoding='utf-8')
    write(root/'reordered.json', {'placed.dig': plan})
    run('verify', 'placed.dig', '--baseline', 'accepted.json', '--plan', 'reordered.json', *engine)
    before = (root/'placed.dig').read_bytes()
    tapped = [*net('link', ('first', 'q'), ('second', 'a')), *net('link', ('MON', 'in'))]
    write(root/'tap.json', {'placed.dig': tapped})
    assert '1 edited nets and 3 unchanged nets' in run(
        'route', 'placed.dig', '--plan', 'tap.json', '--net', 'link', '--out', 'tapped.dig',
        '--report', 'report.json', *engine)
    write(root/'tap-reverse.json', {'placed.dig': tapped[::-1]})
    run('route', 'placed.dig', '--plan', 'tap-reverse.json', '--net', 'link', '--out', 'tapped-reverse.dig',
        '--report', 'report-reverse.json', *engine)
    assert wires('tapped.dig') == wires('tapped-reverse.dig')
    assert (root/'report.json').read_bytes() == (root/'report-reverse.json').read_bytes()
    report = json.loads((root/'report.json').read_text())['nets']['link']
    assert report['path'][0] == '2:first.q', report
    assert (root/'placed.dig').read_bytes() == before
    assert ((80, 340), (860, 340)) in wires('tapped.dig')
    assert not (unrelated - wires('tapped.dig'))
    write(root/'tap.json', {'tapped.dig': tapped})
    run('verify', 'tapped.dig', '--baseline', 'accepted.json', '--plan', 'tap.json', *engine)

    detached = [*net('link', ('first', 'q'), ('second', 'a')), *net(None, ('MON', 'in'))]
    write(root/'detach.json', {'tapped.dig': detached})
    run('route', 'tapped.dig', '--plan', 'detach.json', '--replace-net', 'link', '--out', 'detached.dig', *engine)
    write(root/'detach.json', {'detached.dig': detached})
    run('verify', 'detached.dig', '--baseline', 'accepted.json', '--plan', 'detach.json', *engine)
    assert wires('detached.dig') == original_wires
    write(root/'omission.json', {'tapped.dig': [*net('link', ('first', 'q'), ('second', 'a'))]})
    run('route', 'tapped.dig', '--plan', 'omission.json', '--replace-net', 'link', '--out', 'refused.dig',
        *engine, error='existing net also includes')
    assert not (root/'refused.dig').exists()

    layout(root/'top.dig', [('parent.dig', 'outer', 480, 140, None)])
    run('inspect', 'top.dig', '--out', 'tree.json', *engine)
    top_bytes = (root/'top.dig').read_bytes()
    child = ET.parse(root/'leaf.dig')
    child.find('./visualElements/visualElement/elementAttributes/entry[int]/int').text = '8'
    child.write(root/'leaf.dig', encoding='utf-8')
    assert (root/'top.dig').read_bytes() == top_bytes
    log = run('verify', 'top.dig', '--baseline', 'tree.json', *engine, error='a input 8-bit')
    for instance in ('top.dig: outer', 'parent.dig: first', 'parent.dig: second'):
        assert instance in log, log
    run('route', 'layout.dig', '--pins', 'layout.json', '--plan', 'plan.json', '--circuit-key', 'parent.dig',
        '--out', 'stale.dig', error='Dependency pins may be stale')
    assert not (root/'stale.dig').exists()
    layout(root/'coincident.dig', [('In', 'IN', 80, 100, 1), ('Out', 'OUT', 80, 100, 1)])
    run('inspect', 'coincident.dig', '--out', 'coincident.json', *engine)
    contact = json.loads((root/'coincident.json').read_text())
    source_pin, destination_pin = (item['pins'][0]['net'] for item in contact['elements'])
    assert source_pin is not None and source_pin == destination_pin and not contact['wires']
    print('Verified selective extension and replacement, locked geometry, label stability and nested interface diagnostics.')


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--jar', required=True, type=Path)
    parser.add_argument('--java', default='java')
    options = parser.parse_args()
    with TemporaryDirectory(prefix='digital-edits-') as folder:
        smoke(Path(folder), options.jar.resolve(), options.java)
