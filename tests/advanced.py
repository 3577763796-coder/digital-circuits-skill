"""Native regressions for functional partitions, transaction replay and resolved buses."""

import argparse
from copy import deepcopy
import json
from pathlib import Path
from random import Random
import sys
from tempfile import TemporaryDirectory
from xml.etree import ElementTree as ET

from complex import write
from projects import runner


def queue_model(root):
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]/'digital-circuits'/'scripts'))
    from reference_model import compile_reference

    pins = {'reset': 'rst', 'write': 'we', 'read': 're', 'din': 'd', 'dout': 'q', 'empty': 'e', 'full': 'f'}
    ops = [{'reset': True}, {'pop': True, 'push': 1}, {'push': 2}, {'push': 3, 'pop': True},
           {'pop': True}, {'pop': True}, {'push': 7}, {'reset': True, 'push': 8, 'pop': True}]
    spec = {'model': 'fifo', 'clock': 'clk', 'signals': pins, 'depth': 2, 'operations': ops}
    for exchange, words, flags in [
            (False, [1, 2], [(1,0), (0,0), (0,1), (0,0), (1,0), (1,0), (0,0), (1,0)]),
            (True, [1, 2, 3], [(1,0), (0,0), (0,1), (0,1), (0,0), (1,0), (0,0), (1,0)])]:
        spec['accept_write_on_full_read'] = exchange
        write(root/'fifo.json', spec)
        steps = compile_reference(root/'fifo.json')['cases'][0]['steps']
        assert [s['phases']['before']['q'] for s in steps if 'phases' in s] == words
        assert [(s['signals']['e'], s['signals']['f']) for s in steps] == flags
    pins['read_valid'] = 'response'
    write(root/'fifo.json', spec)
    rule, = compile_reference(root/'fifo.json')['cases'][0]['events']
    assert rule['when'] == {'response': 1} and rule['expect'] == [{'q': 1}, {'q': 2}, {'q': 3}]


def automatic_groups():
    from partition import split
    parts = {name: part('Not') for name in ['alpha', 'beta', 'gamma', 'delta']}
    parts.update(A=part('In'), Y=part('Out'), Z=part('Out'))
    nets = {'A': ['A.out', 'alpha.in', 'gamma.in'], 'first': ['alpha.out', 'beta.in'],
            'second': ['gamma.out', 'delta.in'], 'Y': ['beta.out', 'Y.in'], 'Z': ['delta.out', 'Z.in']}
    pins = {'in': {'name': 'in', 'direction': 'input'}, 'out': {'name': 'out', 'direction': 'output'}}
    native = [{'pins': list(pins.values())} for _ in parts]
    sheets = split('main.dig', {'partition': {}, 'components': parts, 'nets': nets}, native, {'main.dig'})
    assert set(sheets) == {'main.dig', 'block_alpha.dig', 'block_delta.dig'}
    assert sheets['main.dig']['nets']['A'] == ['A.out', 'block_alpha.A', 'block_delta.A']


def part(kind, bits=None):
    return {'type': kind, **({'attributes': {'Bits': bits}} if bits is not None else {})}


def datapath(root, run):
    sheet = {'components': {'clk': part('In'), 'reset': part('In'), 'valid': part('In'),
                            'payload': part('In', 4), 'store_op': part('In'), 'count': part('Counter', 4),
                            'writegate': part('And'), 'writing': part('Out'),
                            'store__reg': part('Register', 4), 'display__inv': part('Not', 4),
                            'pc': part('Out', 4), 'result': part('Out', 4), 'displayed': part('Out', 4)},
             'nets': {'clock': ['clk.out', 'count.C', 'store__reg.C'], 'reset': ['reset.out', 'count.clr'],
                      'valid': ['valid.out', 'count.en', 'store__reg.en', 'writegate.In_1'],
                      'store_op': ['store_op.out', 'writegate.In_2'], 'writing': ['writegate.out', 'writing.in'],
                      'payload': ['payload.out', 'store__reg.D'],
                      'pc': ['count.out', 'pc.in'], 'result': ['store__reg.Q', 'result.in', 'display__inv.in'],
                      'displayed': ['display__inv.out', 'displayed.in']}, 'open': ['count.ovf']}
    design = {'main': 'main.dig', 'sheets': {'main.dig': sheet}}
    write(root/'design.json', design)
    run('build', 'design.json', '--out', 'flat')
    sheet['partition'] = {'groups': {'control': ['count', 'writegate']}}
    write(root/'design.json', design)
    run('build', 'design.json', '--out', 'hier')
    assert {p.name for p in (root/'hier').glob('*.dig')} == {'main.dig', 'control.dig', 'store.dig', 'display.dig'}
    run('inspect', 'hier/main.dig', '--out', 'hier-pins.json')
    symbols = json.loads((root/'hier-pins.json').read_text())['elements']
    control = next(elem for elem in symbols if elem['kind'] == 'control.dig')
    xs = [pin['pos'][0] for pin in control['pins']]
    assert max(xs) - min(xs) >= 160, control
    tree = ET.parse(root/'hier/main.dig')
    assert not tree.findall(".//elementName[.='Tunnel']") and tree.findall('./wires/wire')
    steps = [{'inputs': {'reset': 1, 'valid': 0, 'payload': 0}, 'ticks': 1}]
    commits = []
    for index, data in enumerate([2, 5, 1, 9]):
        steps.append({'inputs': {'reset': 0, 'valid': 0}, 'ticks': index + 1})
        steps.append({'inputs': {'valid': 1, 'payload': data, 'store_op': index % 2}, 'ticks': 1})
        commits.append({'pc': index + 1, 'result': data, 'displayed': 15 ^ data})
    write(root/'records.json', commits)
    spec = {'model': 'transactions', 'clock': 'clk', 'steps': steps,
            'streams': [{'name': 'commit', 'phase': 'rising', 'when': {'valid': 1}, 'expected': 'records.json'},
                        {'name': 'device writes', 'phase': 'before', 'when': {'writing': 1},
                         'expected': [{'pc': 1, 'payload': 5}, {'pc': 3, 'payload': 9}]}]}
    write(root/'model.json', spec)
    for folder in ('flat', 'hier'):
        log = run('verify', folder + '/main.dig', '--reference', 'model.json', '--replay-out', folder + '.json')
        assert '4 matches' in log
    assert (root/'flat.json').read_bytes() == (root/'hier.json').read_bytes()
    # Corrupt the second transaction and replay without the external reference file.
    wrong = deepcopy(spec)
    wrong['steps'][6]['inputs']['payload'] = 7
    write(root/'bad.json', wrong)
    log = run('verify', 'hier/main.dig', '--reference', 'bad.json', '--replay-out', 'bad-replay.json', error="event 'commit' #3")
    assert 'expected' in log and 'observed' in log
    (root/'records.json').unlink()
    run('verify', 'hier/main.dig', '--peripherals', 'bad-replay.json', error="event 'commit' #3")
    # Each generated interface is independently callable.
    for name, table in {'display': 'result displayed\n2 13\n5 10\n', 'store': 'clock valid payload result\n0 1 7 X\n1 1 7 7\n',
                        'control': 'clock reset valid store_op pc writing\n0 1 0 0 X 0\n1 1 0 1 0 0\n0 0 1 1 0 1\n1 0 1 0 1 0\n'}.items():
        (root/'vectors.txt').write_text(table, encoding='utf-8')
        run('verify', f'hier/{name}.dig', '--tests', 'vectors.txt')
    print('Flat and three-child designs agree at four commits with stalls. First divergence and replay verified.')


def buses(root, run):
    parts = {'data': part('In', 4), 'enable_a': part('In'), 'enable_b_n': part('In'), 'off': part('Ground'),
             'left': part('Driver', 4), 'right': part('DriverInvSel', 4), 'upper': part('Driver', 4),
             'join': part('Splitter'), 'bus': part('Out', 8)}
    nets = {'data': ['data.out', 'left.in', 'right.in', 'upper.in'], 'en_a': ['enable_a.out', 'left.sel'],
            'en_b': ['enable_b_n.out', 'right.sel'], 'off': ['off.out', 'upper.sel'],
            'low': ['left.out', 'right.out', 'join.0-3'], 'high': ['upper.out', 'join.4-7'],
            'bus': ['join.0-7', 'bus.in']}
    write(root/'bus-design.json', {'main': 'main.dig', 'sheets': {'main.dig': {'components': parts, 'nets': nets}}})
    run('build', 'bus-design.json', '--out', 'bus-project')
    steps = [{'inputs': {'data': 10, 'enable_a': 0, 'enable_b_n': 1}, 'signals': {'bus': 'z'}},
             {'inputs': {'enable_a': 1}, 'signals': {'bus': {'bits': 'zzzz1010'}}},
             {'inputs': {'enable_a': 0, 'enable_b_n': 0}, 'signals': {'bus': {'bits': 'z???10?0'}}}]
    case = {'name': 'Shared bus', 'steps': steps, 'drivers': [{'name': 'data bus', 'enables': {'enable_a': 1, 'enable_b_n': 0}}]}
    spec = {'cases': [case]}
    def verify(error=None):
        write(root/'bus.json', spec)
        return run('verify', 'bus-project/main.dig', '--peripherals', 'bus.json', error=error)
    verify()
    case['drivers'][0]['phases'] = ['rising']
    verify('zero samples')
    del case['drivers'][0]['phases']
    steps[-1]['signals']['bus'] = {'bits': '11111010'}
    verify('observed zzzz1010')
    steps[-1]['signals']['bus'] = {'bits': 'zzzz1010'}
    steps[-1]['inputs']['enable_a'] = 1
    log = verify('overlapping drivers')
    assert 'enable_a' in log and 'enable_b_n' in log
    # A shared multi-driver net must stay in the same electrical domain.
    bus_spec = json.loads((root/'bus-design.json').read_text())
    bus_spec['sheets']['main.dig']['partition'] = {'groups': {'one_driver': ['left']}, 'auto': False}
    write(root/'cut-bus.json', bus_spec)
    run('build', 'cut-bus.json', '--out', 'unsafe-cut', error='one directional driver')
    assert not (root/'unsafe-cut').exists()
    print('Verified all-Z, mixed high-Z/data, masked expectations and equal-data driver overlap.')


def pipeline(root, run):
    fixture = Path(__file__).resolve().parent/'fixtures'/'pipeline8.json'
    run('build', str(fixture), '--out', 'pipeline')
    verify = ('verify', 'pipeline/Pipeline.dig', '--peripherals', 'pipeline.json')
    rng = Random(72519)
    cycles = [(0x81, 1, 0, 1), (0x42, 1, 1, 2), (0x24, 0, 1, 0), (0x18, 0, 0, 2)]
    cycles.extend((rng.randrange(256), rng.randrange(2), rng.randrange(2), rng.randrange(3)) for _ in range(92))
    first = last = 0
    steps, transfers = [], []
    for data, load, forward, owner in cycles:
        before = {'first_q': first, 'last_q': last, 'bus': ('z', first, last)[owner]}
        if forward:
            transfers.append({'last_q': first})
        first, last = data if load else first, first if forward else last
        after = {'first_q': first, 'last_q': last, 'bus': ('z', first, last)[owner]}
        steps.append({'inputs': {'din': data, 'load': load, 'forward': forward,
                                 'first_oe': int(owner == 1), 'last_oe': int(owner == 2)}, 'ticks': 1,
                      'phases': {'before': before, 'rising': after, 'falling': after}})

    transfer = {'name': 'advance', 'phase': 'rising', 'when': {'forward': 1}, 'expect': transfers}
    forbidden = {'name': 'simultaneous reads', 'when': {'first_oe': 1, 'last_oe': 1}, 'expect': []}
    case = {'name': 'Two-stage pipeline', 'steps': steps, 'events': [transfer, forbidden],
            'drivers': [{'name': 'read bus', 'enables': {'first_oe': 1, 'last_oe': 1}}]}
    write(root/'pipeline.json', {'clock': 'clk', 'cases': [case]})
    assert '96 samples, 47 matches' in run(*verify)

    # Keep a passing assertion so a skipped event rule would produce a false pass.
    released = {'name': 'Released bus', 'steps': [{'inputs': steps[2]['inputs'], 'ticks': 1, 'signals': {'bus': 'z'}}]}
    bad_rules = [
        ({'events': [dict(forbidden, when={'forward': 2})]}, "exceeds its 1-bit width"),
        ({'events': [dict(forbidden, when={'bus': 'invalid'})]}, 'unsigned JSON integer'),
        ({'events': [dict(forbidden, when={'first_oe': 1, 'last_oe': {'bits': '??'}})]}, "Signal 'last_oe'"),
        ({'events': {'forbidden': forbidden}}, 'JSONArray'),
        ({'events': [dict(forbidden, phase=None)]}, 'phase'),
        ({'program': 'image.hex'}, 'JSONObject'),
    ]
    for change, message in bad_rules:
        write(root/'pipeline.json', {'clock': 'clk', 'cases': [dict(released, **change)]})
        run(*verify, error=message)
    write(root/'pipeline.json', {'clock': 'clk', 'cases': [released], 'trace': 'bus'})
    run(*verify, error='JSONArray')
    # Negative transaction streams must still sample the requested phase and detect the first match.
    stream = {'name': 'no reads', 'phase': 'rising', 'when': {'first_oe': 1}, 'expected': []}
    idle = {'model': 'transactions', 'clock': 'clk', 'streams': [stream],
            'steps': [{'inputs': {'first_oe': 0}, 'ticks': 1}]}
    reference = ('verify', 'pipeline/Pipeline.dig', '--reference', 'idle.json')
    write(root/'idle.json', idle)
    assert '1 samples, 0 matches' in run(*reference, '--replay-out', 'idle-replay.json')
    write(root/'empty-records.json', [])
    stream['expected'] = 'empty-records.json'
    idle['steps'][0]['inputs']['first_oe'] = 1
    write(root/'idle.json', idle)
    fault = "Tick 1 rising, event 'no reads' #1: unexpected extra event"
    run(*reference, '--replay-out', 'idle-fault.json', error=fault)
    run('verify', 'pipeline/Pipeline.dig', '--peripherals', 'idle-fault.json', error=fault)
    idle['steps'][0]['ticks'] = 0
    write(root/'idle.json', idle)
    run(*reference, error='0 samples')
    print('Two-stage pipeline passed 96 cycles. Invalid predicates and malformed scenario sections were rejected.')


def fifo_hardware(root, run):
    fixture = Path(__file__).resolve().parent/'fixtures'/'fifo4.json'
    run('build', str(fixture), '--out', 'fifo-project')
    spec = {'model': 'fifo', 'clock': 'clk', 'depth': 4,
            'signals': {'reset': 'rst', 'write': 'wr', 'read': 'rd', 'din': 'din', 'dout': 'dout',
                        'empty': 'empty', 'full': 'full'},
            'operations': [{'reset': True}, {'push': 1}, {'push': 2}, {'push': 4}, {'push': 8},
                           {'push': 15}, {'pop': True, 'push': 14}, {'pop': True, 'push': 3},
                           {'pop': True}, {'pop': True}, {'pop': True}, {'reset': True}]}
    write(root/'fifo-reference.json', spec)
    base = ('verify', 'fifo-project/FIFO.dig')
    run(*base, '--reference', 'fifo-reference.json', '--replay-out', 'fifo-good.json')
    child_vectors = {
        'Readout': 'head empty dout\n10 0 10\n10 1 0\n5 0 5\n',
        'Control': ('clk rst wr rd empty full push pop\n0 1 0 0 X X 0 0\n1 1 0 0 1 0 0 0\n'
                    '0 0 1 0 1 0 1 0\n1 0 1 0 0 0 1 0\n0 0 0 1 0 0 0 1\n1 0 0 1 1 0 0 0\n'),
        'Storage': ('clk rst din push pop head\n0 1 0 0 0 X\n1 1 0 0 0 X\n0 0 3 1 0 X\n'
                    '1 0 3 1 0 3\n0 0 5 1 0 3\n1 0 5 1 0 3\n0 0 0 0 1 3\n1 0 0 0 1 5\n'),
    }
    for child, table in child_vectors.items():
        (root/'fifo-child.txt').write_text(table, encoding='utf-8')
        run('verify', 'fifo-project/' + child + '.dig', '--tests', 'fifo-child.txt')
    storage = root/'fifo-project/Storage.dig'
    tree = ET.parse(storage)
    pointer = next(e for e in tree.findall('visualElements/visualElement')
                   if e.findtext("elementAttributes/entry[string='Label']/string[2]") == 'writePtr')
    maximum = pointer.find("elementAttributes/entry[string='maxValue']/int")
    assert maximum.text == '3'
    maximum.text = '2'
    tree.write(storage, encoding='utf-8')
    fault = "FIFO read #1): Tick 7 before: signal 'dout' expected 1, observed 8"
    run(*base, '--reference', 'fifo-reference.json', '--replay-out', 'fifo-bad.json', error=fault)
    run(*base, '--peripherals', 'fifo-bad.json', error=fault)
    assert (root/'fifo-good.json').read_bytes() == (root/'fifo-bad.json').read_bytes()
    print('Four-slot FIFO passed. Early pointer wrap and its replay failed at read #1, expected 1, observed 8.')


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--jar', type=Path, required=True)
    parser.add_argument('--java', default='java')
    parser.add_argument('--fifo', action='store_true', help='Also build and fault a four-slot FIFO')
    args = parser.parse_args()
    with TemporaryDirectory(prefix='digital-advanced-') as folder:
        root = Path(folder)
        run = runner(root, args.jar.resolve(), args.java)
        queue_model(root)
        automatic_groups()
        datapath(root, run)
        buses(root, run)
        pipeline(root, run)
        if args.fifo:
            fifo_hardware(root, run)
