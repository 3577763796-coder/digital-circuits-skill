"""Compare an explicit interface and a test header with the top-level Digital ports."""

from test_tables import PORT_TYPES, read_table, table_interface, test_ports


def expected_ports(spec):
    if not isinstance(spec, dict) or not isinstance(spec.get('ports'), list):
        raise ValueError('Interface JSON needs a ports list.')
    expected = {}
    for port in spec['ports']:
        if not isinstance(port, dict):
            raise ValueError('Each expected port needs a name, direction and positive bit width.')
        name, direction, bits, source = (port.get(key) for key in ('name', 'direction', 'bits', 'source'))
        if (not isinstance(name, str) or not name.strip() or direction not in ('input', 'output')
                or type(bits) is not int or bits < 1 or (source is not None and not isinstance(source, str))):
            raise ValueError(f'Invalid expected port: {port!r}.')
        if name in expected:
            raise ValueError(f'Interface JSON repeats port {name!r}.')
        expected[name] = direction, bits, source
    return expected


def interface_issues(ports, spec):
    expected = expected_ports(spec)
    issues = []
    for name, (direction, bits, source) in expected.items():
        context = f' ({source})' if source else ''
        target = f'{direction}, {bits} bit(s)'
        actual = ports.get(name, [])
        if len(actual) != 1:
            issues.append(f'{name!r}{context}: expected {target}, found {len(actual)} matching ports.')
        else:
            kind, found_bits = actual[0]
            found_direction = PORT_TYPES[kind]
            if (found_direction, found_bits) != (direction, bits):
                issues.append(f'{name!r}{context}: expected {target}, found {found_direction}, {found_bits} bit(s).')
    issues.extend(f'Unexpected circuit port {name!r}.' for name in ports if name not in expected)
    return issues


def check_interface(circuit, spec=None, tests=None):
    ports = test_ports(circuit)
    print(f'Top-level ports in {circuit.name}:')
    for name, matches in ports.items():
        for kind, bits in matches:
            print(f'  {name!r}: {PORT_TYPES[kind]}, {bits} bit(s) ({kind})')
    issues = []
    if spec is not None:
        issues.extend(interface_issues(ports, spec))
    if tests is not None:
        header, columns, _ = read_table(tests)
        issues.extend(f'{tests.name}:{header}: {issue}' for issue in table_interface(ports, columns))
    if issues:
        raise ValueError('\n'.join(issues))
    if spec is not None or tests is not None:
        print('Interface checks passed.')
