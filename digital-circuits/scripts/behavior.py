"""Lower a complete binary truth or transition table into ordinary build components."""

from itertools import product

from build_circuit import ID


def names(values, label):
    if (not isinstance(values, list) or not values
            or any(not isinstance(v, str) or not ID.fullmatch(v) for v in values)
            or len(set(values)) != len(values)):
        raise ValueError(f'{label} must list distinct identifier names.')
    return values


def expand(spec):
    if not isinstance(spec, dict) or spec.get('kind') not in ('truth', 'fsm'):
        raise ValueError('behavior.kind must be truth or fsm.')
    fsm = spec['kind'] == 'fsm'
    fields = {'kind', 'inputs', 'outputs', 'rows'} | ({'clock', 'reset', 'states'} if fsm else set())
    if set(spec) != fields:
        raise ValueError(f'{spec["kind"]} behavior requires exactly {sorted(fields)}.')
    inputs, outputs = (names(spec[key], key) for key in ('inputs', 'outputs'))
    states = names(spec['states'], 'states') if fsm else [None]
    ports = inputs + outputs
    if fsm:
        reset = spec['reset']
        if (not isinstance(reset, dict) or set(reset) != {'port', 'state', 'outputs'}
                or reset['state'] not in states or not binary(reset['outputs'], len(outputs))):
            raise ValueError('FSM reset must define its port, initial state and output bits.')
        ports += [spec['clock'], reset['port']]
    names(ports, 'All external ports together')
    if len(inputs) > 8 or len(states) > 32:
        raise ValueError('Small-table synthesis supports up to eight input bits and 32 states.')
    words = [''.join(bits) for bits in product('01', repeat=len(inputs))]
    table = {}
    if not isinstance(spec['rows'], list):
        raise ValueError('rows must be an ordered array.')
    for line, row in enumerate(spec['rows'], 1):
        required = {'when', 'out'} | ({'state', 'next'} if fsm else set())
        if not isinstance(row, dict) or set(row) != required:
            raise ValueError(f'Row {line} requires {sorted(required)}.')
        pattern = row['when']
        state = row.get('state')
        if (not binary(pattern, len(inputs), '01-') or not binary(row['out'], len(outputs))
                or state not in states or row.get('next') not in states):
            raise ValueError(f'Row {line}: invalid pattern, output or state.')
        for word in words:
            if all(a == '-' or a == b for a, b in zip(pattern, word)):
                key = state, word
                if key in table:
                    raise ValueError(f'Rows {table[key][0]} and {line} overlap at state={state}, inputs={word}.')
                table[key] = line, row
    for key in product(states, words):
        if key not in table:
            raise ValueError(f'Missing transition or truth row at state={key[0]}, inputs={key[1]}.')
    return inputs, outputs, states, words, table


def binary(value, size, alphabet='01'):
    return isinstance(value, str) and len(value) == size and all(bit in alphabet for bit in value)


def synthesize(spec):
    inputs, outputs, states, words, rows = expand(spec)
    parts, loads, shared = {}, {}, {}
    fsm = spec['kind'] == 'fsm'
    pins = inputs + ([spec['clock'], spec['reset']['port']] if fsm else [])
    for pin in pins:
        parts[pin] = {'type': 'In'}
    for pin in outputs:
        parts[pin] = {'type': 'Out'}

    def part(kind, attrs=None):
        name = f'g{len(parts)}'
        while name in parts:
            name += '_'
        parts[name] = {'type': kind, 'attributes': attrs or {}}
        return name

    def connect(source, sink):
        loads.setdefault(source, []).append(sink)

    def constant(bit):
        if bit not in shared:
            shared[bit] = part('Const', {'Value': int(bit)}) + '.out'
        return shared[bit]

    def select(control, low, high):
        if low == high:
            return low
        key = control, low, high
        if key not in shared:
            gate = part('Multiplexer')
            for source, pin in zip(key, ['sel', 'in_0', 'in_1']):
                connect(source, gate + '.' + pin)
            shared[key] = gate + '.out'
        return shared[key]

    def register():
        reg = part('Register', {'Bits': 1})
        connect(spec['clock'] + '.out', reg + '.C')
        connect(constant('1'), reg + '.en')
        return reg

    state_bits = (len(states) - 1).bit_length()
    regs = [register() for _ in range(state_bits)]
    selectors = [reg + '.Q' for reg in regs] + [pin + '.out' for pin in inputs]

    def decision(bits, level=0):
        if all(bit == bits[0] for bit in bits):
            return constant(bits[0])
        middle = len(bits) // 2
        if level == len(selectors) - 1 and bits == '01':
            return selectors[level]
        return select(selectors[level], decision(bits[:middle], level+1), decision(bits[middle:], level+1))

    reset_word = ''
    if fsm:
        reset = spec['reset']
        if state_bits:
            reset_word = format(states.index(reset['state']), f'0{state_bits}b')
        reset_word += reset['outputs']
    values = []
    for index in range(1 << state_bits):
        for word in words:
            if index >= len(states):
                values.append(reset_word)
                continue
            row = rows[states[index], word][1]
            next_bits = format(states.index(row['next']), f'0{state_bits}b') if state_bits else ''
            values.append(next_bits + row['out'])
    for index, column in enumerate(zip(*values)):
        signal = decision(''.join(column))
        if fsm:
            reg = regs[index] if index < state_bits else register()
            data = select(reset['port'] + '.out', signal, constant(reset_word[index]))
            connect(data, reg + '.D')
            signal = reg + '.Q'
        if index >= state_bits:
            connect(signal, outputs[index-state_bits] + '.in')
    drivers = [pin + '.out' for pin in pins] + [reg + '.Q' for reg in regs]
    return {'components': parts, 'nets': {f'net{i}': [source, *sinks]
            for i, (source, sinks) in enumerate(loads.items())},
            'open': [source for source in drivers if source not in loads]}
