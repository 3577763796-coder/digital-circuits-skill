#!/usr/bin/env python3
"""Inspect, route and verify hneemann/Digital project files."""

import argparse
from functools import lru_cache
import hashlib
import json
import locale
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
from tempfile import TemporaryDirectory
from xml.etree import ElementTree as ET


SCRIPTS = Path(__file__).resolve().parent


def absolute_path(value):
    return Path(value).expanduser().absolute().resolve()


def existing_file(value):
    path = absolute_path(value)
    if not path.is_file():
        raise ValueError(f'File not found: {path}')
    return path


def load_circuit(path):
    tree = ET.parse(path)
    if tree.getroot().tag != 'circuit' or tree.find('visualElements') is None:
        raise ValueError(f'Expected a Digital circuit: {path}')
    return tree


def document(path):
    return json.loads(path.read_text(encoding='utf-8-sig'))


def digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def write_json(path, value):
    path.write_text(json.dumps(value, indent=2, ensure_ascii=False) + '\n', encoding='utf-8')


def command(args, argv, cwd):
    result = subprocess.run(argv, cwd=cwd, stdin=subprocess.DEVNULL, capture_output=True, text=True,
                            encoding=locale.getpreferredencoding(False), errors='replace', timeout=args.timeout)
    if result.stdout:
        print(result.stdout, end='' if result.stdout.endswith('\n') else '\n')
    if result.stderr:
        print(result.stderr, end='' if result.stderr.endswith('\n') else '\n', file=sys.stderr)
    if result.returncode:
        raise ValueError(f'Digital command failed with exit code {result.returncode}.')
    return result.stdout


def java_bin(args):
    located = shutil.which(args.java)
    return str(existing_file(located or args.java))


@lru_cache(maxsize=4)
def java_major(java, timeout):
    version = subprocess.run([java, '-version'], stdin=subprocess.DEVNULL, capture_output=True,
                             text=True, errors='replace', timeout=timeout)
    output = version.stderr + version.stdout
    match = re.search(r'\bversion\s+"(?:1\.)?(\d+)', output)
    if version.returncode or not match:
        raise ValueError(f'Could not determine the version of {java}: {output.strip()}')
    return int(match[1])


def nashorn_path(args, java):
    if args.nashorn:
        return existing_file(args.nashorn)
    home = Path(java).parent.parent
    for path in (home/'lib'/'ext'/'nashorn.jar', home/'jre'/'lib'/'ext'/'nashorn.jar'):
        if path.is_file():
            return path
    raise ValueError('Supply the real JRE 8 executable via --java, or point --nashorn to its lib/ext/nashorn.jar.')


def inspect_native(args, circuit):
    java = java_bin(args)
    jar = existing_file(args.jar)
    major = java_major(java, args.timeout)
    if args.nashorn or major == 8:
        nashorn = nashorn_path(args, java)
        classpath = os.pathsep.join([str(jar), str(nashorn)])
        entry = ['jdk.nashorn.tools.Shell', str(SCRIPTS/'inspect_pins.js'), '--']
    elif major >= 11:
        classpath = str(jar)
        entry = [str(SCRIPTS/'InspectPins.java')]
    else:
        raise ValueError('Native inspection requires Java 8 with Nashorn or a JDK 11+.')
    with TemporaryDirectory(prefix='digital-pins-') as temporary:
        output = Path(temporary)/'pins.json'
        command(args, [java, '-Djava.awt.headless=true', '-cp', classpath,
                       *entry, str(circuit), str(output)], circuit.parent)
        return document(output)


def inspect(args):
    circuit = existing_file(args.circuit)
    load_circuit(circuit)
    output = absolute_path(args.out)
    if output.suffix.lower() != '.json':
        raise ValueError('Pin output must have a .json extension.')
    write_json(output, {'sha256': digest(circuit), 'elements': inspect_native(args, circuit)})
    print(f'Pin coordinates and net IDs saved to {output}')


def scoped_path(root, value):
    path = (root/value.replace('\\', '/')).resolve()
    if not path.is_relative_to(root):
        raise ValueError(f'Reference leaves the local project: {value}')
    return path


def local_project(main, no_tunnels):
    root = main.parent
    pending = [main]
    seen = set()
    while pending:
        circuit = pending.pop()
        if circuit in seen:
            continue
        seen.add(circuit)
        types = [n.text or '' for n in load_circuit(circuit).findall('./visualElements/visualElement/elementName')]
        if no_tunnels and 'Tunnel' in types:
            raise ValueError(f'{circuit.name}: found {types.count("Tunnel")} Tunnel element(s).')
        for reference in (name for name in types if name.lower().endswith('.dig')):
            candidates = {(parent/reference.replace('\\', '/')).resolve() for parent in (circuit.parent, root)}
            found = [file for file in candidates if file.is_relative_to(root) and file.is_file()]
            if len(found) != 1:
                raise ValueError(f'{circuit.name}: expected one local subcircuit for {reference}, found {len(found)}.')
            pending.append(found[0])
    print(f'Local project: {len(seen)} reachable .dig file(s)' + (', zero tunnels.' if no_tunnels else '.'))


def read_plan(path):
    plan = document(existing_file(path))
    if not isinstance(plan, dict) or not plan:
        raise ValueError('The wiring plan must map circuit names to non-empty arrays of terminals.')
    for name, terminals in plan.items():
        if not isinstance(terminals, list) or not terminals:
            raise ValueError(f'{name}: expected a non-empty terminal array.')
        seen = set()
        for port in terminals:
            if (not isinstance(port, dict) or type(port.get('element')) is not int or port['element'] < 0 or
                    not all(isinstance(port.get(key), str) and port[key].strip() for key in ('pin', 'net'))):
                raise ValueError(f'{name}: invalid element, pin or net in terminal {port!r}.')
            key = (port['element'], port['pin'])
            if key in seen:
                raise ValueError(f'{name}: planned the same pin twice: {key}.')
            seen.add(key)
    return plan


def find_pin(records, port):
    index = port['element']
    if index >= len(records):
        raise ValueError(f'No element at index {index}.')
    record = records[index]
    reference = f'{index}:{record["label"] or record["kind"]}.{port["pin"]}'
    if 'kind' in port and record['kind'] != port['kind']:
        raise ValueError(f'{reference}: expected element type {port["kind"]}.')
    pins = [pin for pin in record['pins'] if pin['name'] == port['pin']]
    if len(pins) != 1:
        raise ValueError(f'{reference}: expected one exact pin, found {len(pins)}.')
    pin = pins[0]
    if 'position' in port and port['position'] != pin['pos']:
        raise ValueError(f'{reference}: expected pin at {port["position"]}, found {pin["pos"]}.')
    return record, pin, reference


def check_nets(args, main):
    for file, terminals in read_plan(args.plan).items():
        circuit = existing_file(scoped_path(main.parent, file))
        records = inspect_native(args, circuit)
        expected_to_actual = {}
        actual_to_expected = {}
        for port in terminals:
            _, pin, reference = find_pin(records, port)
            expected, actual = port['net'], pin['net']
            if actual is None:
                raise ValueError(f'{file}: open pin {reference} on {expected}.')
            if expected_to_actual.setdefault(expected, actual) != actual:
                raise ValueError(f'{file}: net {expected} is split at {reference}.')
            other = actual_to_expected.setdefault(actual, expected)
            if other != expected:
                raise ValueError(f'{file}: {other} and {expected} are shorted at {reference}.')
        print(f'{file}: {len(terminals)} planned pins on {len(expected_to_actual)} verified nets.')


def verify(args):
    main = existing_file(args.circuit)
    load_circuit(main)
    if args.local_project or args.no_tunnels:
        local_project(main, args.no_tunnels)
    if args.plan:
        check_nets(args, main)
    java = [java_bin(args), '-Djava.awt.headless=true', '-cp', str(existing_file(args.jar)), 'CLI']
    tests = [*java, 'test', str(main), '-verbose']
    if args.tests:
        tests.extend(['-tests', str(existing_file(args.tests))])
    output = command(args, tests, main.parent)
    count = len(re.findall(r'^.+: passed\s*$', output, re.MULTILINE))
    if args.expect_tests is not None and count != args.expect_tests:
        raise ValueError(f'Expected {args.expect_tests} passing test cases, found {count}.')
    if args.svg:
        svg = absolute_path(args.svg)
        if svg.suffix.lower() != '.svg':
            raise ValueError('The drawing output must have a .svg extension.')
        command(args, [*java, 'svg', str(main), '-svg', str(svg)], main.parent)
        print(f'Schematic saved to {svg}')
    print(f'Digital validation passed ({count} test cases reported).')


def route(args):
    from wire_router import route_plan

    circuit = existing_file(args.circuit)
    output = absolute_path(args.out)
    if output.suffix.lower() != '.dig' or output.exists() or output.parent != circuit.parent:
        raise ValueError('Use a new .dig output in the same folder as the layout.')
    tree = load_circuit(circuit)
    wires = tree.find('wires')
    if wires is not None and len(wires):
        raise ValueError('The routing helper expects a placed layout with no existing wires.')
    records = document(existing_file(args.pins))
    if records['sha256'] != digest(circuit):
        raise ValueError('Pin geometry is stale. Inspect this exact layout file again.')
    plan = read_plan(args.plan)
    key = args.circuit_key or output.name
    if key not in plan:
        raise ValueError(f'No entry for {key} in the plan. Set --circuit-key if needed.')
    terminals = [(port, *find_pin(records['elements'], port)) for port in plan[key]]
    segments, crossings, bends, length = route_plan(records['elements'], terminals, args.grid, args.priority)
    if wires is None:
        wires = ET.SubElement(tree.getroot(), 'wires')
    for a, b in segments:
        wire = ET.SubElement(wires, 'wire')
        for tag, (x, y) in [('p1', a), ('p2', b)]:
            ET.SubElement(wire, tag, {'x': str(x), 'y': str(y)})
    ET.indent(tree, space='  ')
    tree.write(output, encoding='utf-8', xml_declaration=True)
    print(f'{output.name}: {len(segments)} ordinary wire segments, {crossings} crossings, {bends} bends, length {length}.')


def parser():
    root = argparse.ArgumentParser(description=__doc__)
    operations = root.add_subparsers(dest='operation', required=True)
    for task in (verify, inspect):
        sub = operations.add_parser(task.__name__)
        sub.add_argument('circuit')
        sub.add_argument('--jar', required=True)
        sub.add_argument('--java', default='java')
        sub.add_argument('--nashorn', help='Use the legacy Nashorn inspector with the given JAR')
        sub.add_argument('--timeout', default=30, type=float)
        sub.set_defaults(run=task)
        if task is inspect:
            sub.add_argument('--out', required=True)
        else:
            sub.add_argument('--local-project', action='store_true')
            sub.add_argument('--no-tunnels', action='store_true')
            sub.add_argument('--expect-tests', type=int)
            sub.add_argument('--plan')
            sub.add_argument('--tests', help='Optional separate Digital circuit file containing the test cases')
            sub.add_argument('--svg')
    sub = operations.add_parser('route')
    sub.add_argument('circuit')
    sub.add_argument('--pins', required=True)
    sub.add_argument('--plan', required=True)
    sub.add_argument('--out', required=True)
    sub.add_argument('--grid', type=int, default=20)
    sub.add_argument('--circuit-key')
    sub.add_argument('--priority', action='append', default=[])
    sub.set_defaults(run=route)
    return root


if __name__ == '__main__':
    options = parser().parse_args()
    try:
        options.run(options)
    except (ValueError, OSError, KeyError, ET.ParseError, subprocess.TimeoutExpired) as error:
        print(error, file=sys.stderr)
        sys.exit(1)
