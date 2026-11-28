"""Keep unselected wire elements intact and confirm the resulting native netlist."""

from collections import defaultdict


def wire_key(a, b):
    return tuple(sorted((tuple(a), tuple(b))))


def wires_in_xml(wires):
    return [] if wires is None else wires.findall('wire')


def xml_key(wire):
    return wire_key(*(tuple(int(wire.find(tag).get(axis)) for axis in ('x', 'y')) for tag in ('p1', 'p2')))


def named_pins(snapshot):
    return {
        (index, pin['name'], tuple(pin['pos'])): (pin['direction'], pin['net'])
        for index, record in enumerate(snapshot['elements']) for pin in record['pins']
    }


def groups(pins, wires):
    connected = defaultdict(set)
    open_pins = set()
    for key, (_, net) in pins.items():
        if net is None:
            open_pins.add(key)
        else:
            connected[net].add(key)
    for shape, net in wires.items():
        connected[net].add(('wire', shape))
    return connected, open_pins


def native_wires(snapshot):
    if any(wire['net'] < 0 for wire in snapshot['wires']):
        raise ValueError('Digital could not identify an existing wire network.')
    return {wire_key(wire['a'], wire['b']): wire['net'] for wire in snapshot['wires']}


def pin_label(snapshot, key):
    index, name, position = key
    element = snapshot['elements'][index]
    return f'{index}:{element["label"] or element["kind"]}.{name} at {position}'


class IncrementalPatch:
    def __init__(self, snapshot, xml_wires, checked, selected, replace):
        self.snapshot = snapshot
        self.pins = named_pins(snapshot)
        wire_nets = native_wires(snapshot)
        xml_pairs = [(wire, xml_key(wire)) for wire in wires_in_xml(xml_wires)]
        if set(key for _, key in xml_pairs) != set(wire_nets):
            raise ValueError('XML and Digital disagree on the existing wire coordinates. Resave the circuit in Digital.')
        old_groups, self.open_pins = groups(self.pins, {})
        planned = {}
        targets = defaultdict(list)
        for entry in checked:
            port, _, pin, _ = entry
            key = port['element'], pin['name'], tuple(pin['pos'])
            planned[key] = port['net']
            if port['net'] in selected:
                targets[port['net']].append((key, entry))
        unknown = selected - targets.keys()
        if unknown:
            raise ValueError('Selected nets missing from the plan: ' + ', '.join(sorted(unknown)))

        self.expected = {}
        self.terminals = []
        self.report_terminals = []
        self.locked = []
        self.removed = []
        self.retained = {}
        rerouted = {}
        for name, items in targets.items():
            keys = {key for key, _ in items}
            if len(keys) < 2:
                raise ValueError(f'{name}: provide at least two connected terminals.')
            occupied = {self.pins[key][1] for key in keys} - {None}
            if len(occupied) > 1:
                raise ValueError(f'{name}: the requested pins already belong to separate nets.')
            old = next(iter(occupied), None)
            omitted = old_groups.get(old, set()) - keys
            for key in sorted(omitted):
                if name not in replace or key not in planned or planned[key] is not None:
                    raise ValueError(f'{name}: existing net also includes {pin_label(snapshot, key)}. '
                                     'Include it in the plan before modifying this net.')

            pending = [entry for key, entry in items if self.pins[key][1] is None or name in replace]
            if not pending:
                continue
            if old is not None:
                if any(snapshot['elements'][key[0]]['kind'] == 'Tunnel' for key in old_groups[old]):
                    raise ValueError(f'{name}: the existing network contains a Tunnel. Edit its ordinary wires in Digital.')
                if old not in wire_nets.values():
                    raise ValueError(f'{name}: the existing connection has coincident pins and no editable wire.')
                rerouted[old] = name
            self.expected[name] = keys
            self.open_pins = (self.open_pins - keys) | omitted
            self.terminals.extend(pending)
            self.report_terminals.extend(entry for _, entry in items)

        for wire, key in xml_pairs:
            old = wire_nets[key]
            name = rerouted.get(old)
            if name is not None:
                self.removed.append(wire)
                if name not in replace:
                    self.locked.append((name, *key))
            else:
                self.retained[key] = old
                self.locked.append((old, *key))
        unchanged, _ = groups(self.pins, self.retained)
        self.expected_groups = {frozenset(group) for net, group in unchanged.items() if net not in rerouted}
        self.expected_groups.update(frozenset(keys) for keys in self.expected.values())

    def verify(self, after):
        pins = named_pins(after)
        if pins.keys() != self.pins.keys() or any(value[0] != self.pins[key][0] for key, value in pins.items()):
            raise ValueError('Native verification found changed pin geometry or directions.')
        wires = native_wires(after)
        if self.retained.keys() - wires.keys():
            raise ValueError('Native verification found a changed unselected wire segment.')
        actual, open_pins = groups(pins, {key: wires[key] for key in self.retained})
        if open_pins != self.open_pins:
            pin = min(open_pins ^ self.open_pins)
            raise ValueError(f'Native verification found an unexpected open or connected pin: {pin_label(after, pin)}.')
        actual_groups = {frozenset(keys) for keys in actual.values()}
        if actual_groups != self.expected_groups:
            differences = self.expected_groups - actual_groups
            keys = set().union(*differences)
            pins = [pin_label(after, key) for key in sorted(k for k in keys if k[0] != 'wire')]
            detail = ', '.join(pins[:5]) or 'existing wire segments without a pin'
            raise ValueError('Native verification found an unexpected split or short at ' + detail + '.')
        return len(self.expected_groups) - len(self.expected)
