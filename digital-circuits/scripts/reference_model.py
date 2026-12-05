"""Compile independent transaction expectations into a self-contained Digital scenario."""

from collections import deque
import json
from pathlib import Path
from tempfile import NamedTemporaryFile

from project_baseline import scoped_path


def fields(obj, required, optional=()):
    if not isinstance(obj, dict) or not set(required) <= obj.keys() or obj.keys() - set(required) - set(optional):
        raise ValueError(f'Expected fields {sorted(required)} and optional fields {sorted(optional)}.')


def fifo(spec):
    fields(spec, ('model', 'clock', 'depth', 'signals', 'operations'),
           ('name', 'trace', 'read_phase', 'accept_write_on_full_read'))
    pins = spec['signals']
    fields(pins, ('reset', 'write', 'read', 'din', 'dout'), ('empty', 'full', 'read_valid'))
    if (not all(isinstance(p, str) and p for p in pins.values())
            or len(set([spec['clock'], *pins.values()])) != len(pins) + 1):
        raise ValueError('Use distinct FIFO signal and clock names.')
    depth, ops = spec['depth'], spec['operations']
    phase = spec.get('read_phase', 'before')
    exchange = spec.get('accept_write_on_full_read', False)
    if type(depth) is not int or depth < 1 or phase not in ('before', 'rising', 'falling') or type(exchange) is not bool:
        raise ValueError('Invalid FIFO depth, read phase or full-queue exchange policy.')
    if not isinstance(ops, list) or not ops or not isinstance(ops[0], dict) or ops[0].get('reset') is not True:
        raise ValueError('Start the FIFO sequence with a synchronous reset.')
    queue, steps, reads = deque(), [], []
    for index, op in enumerate(ops, 1):
        fields(op, (), ('reset', 'push', 'pop'))
        reset, pop, write = op.get('reset', False), op.get('pop', False), 'push' in op
        data = op.get('push', 0)
        if type(reset) is not bool or type(pop) is not bool or type(data) is not int or not 0 <= data < 2**64:
            raise ValueError(f'FIFO operation {index}: use boolean reset/pop and unsigned integer push data.')
        step = {'inputs': {pins['reset']: int(reset), pins['write']: int(write),
                           pins['read']: int(pop), pins['din']: data}, 'ticks': 1}
        if reset:
            queue.clear()
        else:
            accepting_read = pop and bool(queue)
            accepting_write = write and (len(queue) < depth or (accepting_read and exchange))
            if accepting_read:
                value = {pins['dout']: queue.popleft()}
                reads.append(value)
                if 'read_valid' not in pins:
                    step.update(name=f'FIFO read #{len(reads)}', phases={phase: value})
            if accepting_write:
                queue.append(data)
        flags = {pins[key]: int(value) for key, value in [('empty', not queue), ('full', len(queue) == depth)] if key in pins}
        if flags:
            step['signals'] = flags
        steps.append(step)
    if not reads:
        raise ValueError('Exercise at least one accepted FIFO read.')
    case = {'name': spec.get('name', 'FIFO reference'), 'steps': steps}
    if 'read_valid' in pins:
        case['events'] = [{'name': 'FIFO read', 'phase': phase, 'when': {pins['read_valid']: 1}, 'expect': reads}]
    return case


def compile_reference(source):
    spec = json.loads(source.read_text(encoding='utf-8-sig'))
    if not isinstance(spec, dict) or not isinstance(spec.get('clock'), str) or not spec['clock']:
        raise ValueError('Reference models require a named clock.')
    if spec.get('model') == 'fifo':
        case = fifo(spec)
    elif spec.get('model') == 'transactions':
        fields(spec, ('model', 'clock', 'steps', 'streams'), ('name', 'trace'))
        if not isinstance(spec['streams'], list) or not spec['streams']:
            raise ValueError('Provide at least one independent reference stream.')
        events = []
        for stream in spec['streams']:
            fields(stream, ('name', 'phase', 'when', 'expected'))
            records = stream['expected']
            if isinstance(records, str):
                records = json.loads(scoped_path(source.parent, records).read_text(encoding='utf-8-sig'))
            if not isinstance(records, list) or not all(isinstance(row, dict) and row for row in records):
                raise ValueError('Use an array of nonempty signal records, or [] to expect no transactions.')
            events.append({'name': stream['name'], 'phase': stream['phase'], 'when': stream['when'], 'expect': records})
        case = {'name': spec.get('name', 'Transaction reference'), 'steps': spec['steps'], 'events': events}
    else:
        raise ValueError("Reference model must be 'fifo' or 'transactions'.")
    return {'clock': spec['clock'], 'cases': [case], **({'trace': spec['trace']} if 'trace' in spec else {})}


def save_replay(main, suite, output):
    contents = json.dumps(suite, indent=2, ensure_ascii=False) + '\n'
    if output is None:
        stream = NamedTemporaryFile(mode='w', encoding='utf-8', prefix=main.stem + '-replay-',
                                    suffix='.json', dir=main.parent, delete=False)
    else:
        if output.suffix.lower() != '.json':
            raise ValueError('Use a new .json file for --replay-out.')
        stream = output.open('x', encoding='utf-8')
    with stream:
        stream.write(contents)
    print(f'Replay saved to {stream.name}', flush=True)
    return Path(stream.name).resolve()
