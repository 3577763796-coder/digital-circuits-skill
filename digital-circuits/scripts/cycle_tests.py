"""Compile single-clock assertions to a native Digital test and locate its first failing edge."""

from pathlib import Path
import re
import subprocess
from tempfile import TemporaryDirectory
from xml.etree import ElementTree as ET


PHASES = [('before', 0), ('rising', 1), ('falling', 0)]
CASE = 'Clock sequence'


def test_ports(circuit):
    ports = {}
    for element in ET.parse(circuit).findall('./visualElements/visualElement'):
        kind = element.findtext('elementName')
        if kind not in ('In', 'Clock', 'Out'):
            continue
        attrs = {entry[0].text: entry[1].text for entry in element.findall('elementAttributes/entry') if len(entry) == 2}
        label = attrs.get('Label')
        if label:
            ports.setdefault(label, []).append((kind, int(attrs.get('Bits', 1))))
    return ports


def names(values, field):
    if not isinstance(values, list) or any(not isinstance(n, str) or not re.fullmatch(r'[^\W\d]\w*', n)
                                           for n in values):
        raise ValueError(f'{field} must list signal labels using letters, digits and underscores.')
    return values


def checked_values(values, allowed, widths, context):
    if not isinstance(values, dict) or set(values) - set(allowed):
        raise ValueError(f'{context}: expected values for signals in {allowed}.')
    for name, value in values.items():
        if type(value) is not int or value < 0 or value.bit_length() > widths[name]:
            raise ValueError(f'{context}: {name}={value!r} does not fit its unsigned {widths[name]}-bit port.')
    return values


def compile_rows(spec, circuit):
    if not isinstance(spec, dict) or set(spec) != {'clock', 'inputs', 'outputs', 'cycles'}:
        raise ValueError('Cycle JSON needs clock, inputs, outputs, and cycles.')
    clock, = names([spec['clock']], 'clock')
    inputs = names(spec['inputs'], 'inputs')
    outputs = names(spec['outputs'], 'outputs')
    columns = [clock, *inputs, *outputs]
    if not outputs or len(set(columns)) != len(columns):
        raise ValueError('Cycle assertions require distinct port names and at least one output.')
    ports = test_ports(circuit)
    widths = {}
    for name in columns:
        matches = ports.get(name, [])
        kinds = ('Out',) if name in outputs else ('In', 'Clock') if name == clock else ('In',)
        if len(matches) != 1 or matches[0][0] not in kinds:
            raise ValueError(f'{name}: expected one labelled top-level port of type {kinds}.')
        widths[name] = matches[0][1]
    if widths[clock] != 1:
        raise ValueError(f'Clock {clock} must be one bit.')
    if not isinstance(spec['cycles'], list) or not spec['cycles']:
        raise ValueError('Provide at least one clock cycle.')
    state = {}
    rows = []
    for cycle, item in enumerate(spec['cycles'], 1):
        if not isinstance(item, dict) or set(item) - {'drive', 'before', 'rising', 'falling'}:
            raise ValueError(f'Cycle {cycle}: unknown field or malformed cycle.')
        state.update(checked_values(item.get('drive', {}), inputs, widths, f'Cycle {cycle} drive'))
        if set(state) != set(inputs):
            raise ValueError('Set every data input on cycle 1. Later cycles hold omitted inputs.')
        if not any(item.get(phase) for phase, _ in PHASES):
            raise ValueError(f'Cycle {cycle}: supply at least one expected output.')
        for phase, level in PHASES:
            expected = checked_values(item.get(phase, {}), outputs, widths, f'Cycle {cycle} {phase}')
            rows.append([level, *(state[n] for n in inputs), *(expected.get(n, 'X') for n in outputs)])
    return columns, rows


def write_test(path, columns, rows):
    circuit = ET.Element('circuit')
    ET.SubElement(circuit, 'version').text = '1'
    ET.SubElement(circuit, 'attributes')
    element = ET.SubElement(ET.SubElement(circuit, 'visualElements'), 'visualElement')
    ET.SubElement(element, 'elementName').text = 'Testcase'
    attrs = ET.SubElement(element, 'elementAttributes')
    label = ET.SubElement(attrs, 'entry')
    ET.SubElement(label, 'string').text = 'Label'
    ET.SubElement(label, 'string').text = CASE
    test = ET.SubElement(attrs, 'entry')
    ET.SubElement(test, 'string').text = 'Testdata'
    ET.SubElement(ET.SubElement(test, 'testData'), 'dataString').text = '\n'.join(
        [' '.join(columns), *(' '.join(map(str, row)) for row in rows)]) + '\n'
    ET.SubElement(element, 'pos', x='0', y='0')
    ET.SubElement(circuit, 'wires')
    ET.ElementTree(circuit).write(path, encoding='utf-8', xml_declaration=True)


def first_failure(output, columns, rows):
    lines = iter(output.splitlines())
    for line in lines:
        if line.split() == columns:
            break
    for index, (row, line) in enumerate(zip(rows, lines)):
        cells = list(re.finditer(r'E:\s*(\S+)\s*/\s*F:\s*(\S+)|(\S+)', line))
        if len(cells) != len(columns):
            break
        for column, cell in enumerate(cells):
            if cell[1] is not None:
                phase = PHASES[index % 3][0]
                return (f'Cycle {index // 3 + 1} {phase}: {columns[column]} expected {row[column]}, '
                        f'observed {cell[2]} (Digital hex).')
    return 'Digital could not complete the cycle assertions.\n' + output.strip()


def run_cycles(java, main, spec, timeout):
    columns, rows = compile_rows(spec, main)
    with TemporaryDirectory(prefix='digital-cycles-') as folder:
        test = Path(folder) / 'cycles.dig'
        write_test(test, columns, rows)
        cmd = [java[0], '-Dfile.encoding=UTF-8', '-Duser.language=en', *java[1:], 'test', str(main),
               '-tests', str(test), '-verbose']
        result = subprocess.run(cmd, cwd=main.parent, stdin=subprocess.DEVNULL, capture_output=True,
                                text=True, encoding='utf-8', errors='replace', timeout=timeout)
    output = result.stdout + '\n' + result.stderr
    if result.returncode or f'{CASE}: passed' not in output.splitlines():
        raise ValueError(first_failure(output, columns, rows))
    output_count = len(spec['outputs'])
    assertions = sum(value != 'X' for row in rows for value in row[-output_count:])
    print(f'Cycle assertions passed: {len(rows) // 3} cycles, {assertions} checked output values.')
