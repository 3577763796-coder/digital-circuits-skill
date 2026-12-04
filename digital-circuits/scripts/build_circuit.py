"""Turn named components and endpoints into editable Digital sheets."""

from collections import defaultdict
from contextlib import ExitStack
from pathlib import Path
from statistics import median
from tempfile import TemporaryDirectory
from unicodedata import combining, east_asian_width
from xml.etree import ElementTree as ET
import re

from wire_router import route_plan


ID = re.compile(r'[A-Za-z_][A-Za-z_0-9-]*')
SHEET = re.compile(r'[A-Za-z_0-9][A-Za-z_0-9.-]*\.dig', re.IGNORECASE)
DIRECTIONS = {'left', 'right', 'up', 'down'}
GRID = 20


def attribute(entries, key, value):
    entry = ET.SubElement(entries, 'entry')
    ET.SubElement(entry, 'string').text = key
    if type(value) is bool:
        ET.SubElement(entry, 'boolean').text = str(value).lower()
    elif type(value) is int:
        ET.SubElement(entry, 'long' if key == 'Value' else 'int').text = str(value)
    elif isinstance(value, str):
        ET.SubElement(entry, 'string').text = value
    elif isinstance(value, dict) and set(value) == {'file'} and isinstance(value['file'], str):
        ET.SubElement(entry, 'file').text = value['file']
    elif isinstance(value, dict) and set(value) == {'rotation'} and type(value['rotation']) is int:
        if value['rotation'] not in range(4):
            raise ValueError('Rotation must be 0, 1, 2 or 3 quarter turns.')
        ET.SubElement(entry, 'rotation', rotation=str(value['rotation']))
    elif (isinstance(value, dict) and set(value) <= {'value', 'z'} and type(value.get('value')) is int
          and type(value.get('z', False)) is bool):
        ET.SubElement(entry, 'value', v=str(value['value']), z=str(value.get('z', False)).lower())
    else:
        raise ValueError(f'Unsupported Digital attribute {key!r}: {value!r}.')


def circuit_tree(parts, symbol_width=None):
    root = ET.Element('circuit')
    ET.SubElement(root, 'version').text = '2'
    settings = ET.SubElement(root, 'attributes')
    if symbol_width is not None:
        attribute(settings, 'Width', symbol_width)
    elements = ET.SubElement(root, 'visualElements')
    positions = []
    for index, (name, part) in enumerate(parts.items()):
        element = ET.SubElement(elements, 'visualElement')
        ET.SubElement(element, 'elementName').text = part['type']
        entries = ET.SubElement(element, 'elementAttributes')
        for key, value in {'Label': name, **part.get('attributes', {})}.items():
            attribute(entries, key, value)
        coordinate = str(100 + index * 120)
        positions.append(ET.SubElement(element, 'pos', x=coordinate, y=coordinate))
    wires = ET.SubElement(root, 'wires')
    return ET.ElementTree(root), positions, wires


def design(data):
    sheets = data.get('sheets') if isinstance(data, dict) else None
    main = data.get('main') if isinstance(data, dict) else None
    if not isinstance(sheets, dict) or not isinstance(main, str) or main not in sheets or set(data) != {'main', 'sheets'}:
        raise ValueError('Build spec needs a main filename and a sheets map.')
    if any(not SHEET.fullmatch(name) for name in sheets) or len({n.casefold() for n in sheets}) != len(sheets):
        raise ValueError('Use distinct .dig basenames for sheets.')
    sheets = dict(sheets)
    for name, sheet in sheets.items():
        if isinstance(sheet, dict) and 'behavior' in sheet:
            from behavior import synthesize
            if sheet.keys() - {'behavior', 'partition', 'symbol_width', 'allowed_types'}:
                raise ValueError(f'{name}: behavior defines the components, nets and open pins.')
            try:
                generated = synthesize(sheet['behavior'])
            except ValueError as error:
                raise ValueError(f'{name}: {error}') from error
            sheet = sheets[name] = {**generated, **{k: v for k, v in sheet.items() if k != 'behavior'}}
        required = {'components', 'nets'}
        if (not isinstance(sheet, dict) or not required <= sheet.keys()
                or sheet.keys() - required - {'open', 'allowed_types', 'partition', 'symbol_width'}):
            raise ValueError(f'{name}: expected components and nets, with optional open and allowed_types.')
        if 'symbol_width' in sheet and (type(sheet['symbol_width']) is not int or sheet['symbol_width'] < 1):
            raise ValueError(f'{name}: symbol_width must be a positive number of grid units.')
        parts = sheet['components']
        if not isinstance(parts, dict) or not parts or any(not ID.fullmatch(i) for i in parts):
            raise ValueError(f'{name}: use nonempty components with identifier-like instance names.')
        allowed = sheet.get('allowed_types')
        if allowed is not None and (not isinstance(allowed, list) or any(not isinstance(t, str) for t in allowed)):
            raise ValueError(f'{name}: allowed_types must be a list of Digital type names.')
        for instance, part in parts.items():
            if (not isinstance(part, dict) or part.keys() - {'type', 'attributes', 'at'}
                    or not isinstance(part.get('type'), str) or not part['type']
                    or not isinstance(part.get('attributes', {}), dict)
                    or not isinstance(part.get('attributes', {}).get('Label', instance), str)):
                raise ValueError(f'{name}: {instance} needs a Digital type and optional attributes and position.')
            if part['type'] == 'Tunnel' or (allowed is not None and part['type'] not in allowed):
                raise ValueError(f'{name}: {instance} uses a disallowed type {part["type"]!r}.')
            at = part.get('at')
            if 'at' in part and (not isinstance(at, list) or len(at) != 2
                                 or any(type(v) is not int or v % GRID for v in at)):
                raise ValueError(f'{name}: {instance}.at needs two multiples of {GRID}.')
    return main, sheets


def terminals(sheet, names, elements, file):
    lookup = {name: index for index, name in enumerate(names)}
    data = sheet['nets']
    if not isinstance(data, dict) or any(not name.strip() for name in data):
        raise ValueError(f'{file}: nets must map names to endpoint lists.')
    groups, used, opens = [], set(), []
    for net, endpoints in [*data.items(), (None, sheet.get('open', []))]:
        if not isinstance(endpoints, list) or (net is not None and len(endpoints) < 2):
            raise ValueError(f'{file}: net {net!r} needs at least two endpoints.')
        group = []
        for endpoint in endpoints:
            exit_side = None
            if isinstance(endpoint, dict) and set(endpoint) == {'pin', 'exit'}:
                endpoint, exit_side = endpoint['pin'], endpoint['exit']
                if not isinstance(exit_side, str) or exit_side not in DIRECTIONS:
                    raise ValueError(f'{file}: invalid pin exit {exit_side!r}.')
            if not isinstance(endpoint, str):
                raise ValueError(f'{file}: expected an instance.pin endpoint.')
            instance, _, pin_name = endpoint.partition('.')
            index = lookup.get(instance)
            if index is None:
                raise ValueError(f'{file}: unknown instance in endpoint {endpoint!r}.')
            record = elements[index]
            pins = [p for p in record['pins'] if p['name'] == pin_name]
            if len(pins) != 1:
                options = ', '.join(p['name'] for p in record['pins'])
                raise ValueError(f'{file}: {endpoint} matches {len(pins)} pins. Available: {options}.')
            if (index, pin_name) in used:
                raise ValueError(f'{file}: endpoint appears twice: {endpoint}.')
            used.add((index, pin_name))
            spec = {'element': index, 'pin': pin_name, 'net': net}
            if exit_side:
                spec['exit'] = exit_side
            group.append((spec, record, pins[0]))
        if net is None:
            opens = group
        else:
            groups.append(group)
    missing = [f'{names[i]}.{pin["name"]}' for i, part in enumerate(elements) for pin in part['pins']
               if (i, pin['name']) not in used]
    if missing:
        raise ValueError(f'{file}: unassigned pins: {", ".join(missing)}. Declare intentionally unused pins in open.')
    return groups, opens


def feedback_edge(parents, pending, layers, names):
    # When no node is ready, following unresolved parents must revisit a node.
    node = min(pending, key=names.__getitem__)
    path = {}
    while node not in path:
        path[node] = len(path)
        node = min(parents[node] - layers.keys(), key=names.__getitem__)
    cycle = list(path)[path[node]:]
    cut = min(range(len(cycle)), key=lambda i: names[cycle[i]])
    return cycle[cut], cycle[(cut + 1) % len(cycle)]


def align_columns(members, layers, parts, elements, groups, result, place_column):
    ports = {i for i, part in enumerate(parts) if part['type'] in {'In', 'Out', 'Clock'}}
    neighbors = defaultdict(list)
    for group in groups:
        if len(group) != 2:
            continue
        first, second = sorted(group, key=lambda item: item[2]['direction'] != 'output')
        source, target = first[0]['element'], second[0]['element']
        if (first[2]['direction'] != 'output' or second[2]['direction'] != 'input'
                or layers[source] >= layers[target]):
            continue
        source_offset = first[2]['pos'][1] - elements[source]['pos'][1]
        target_offset = second[2]['pos'][1] - elements[target]['pos'][1]
        neighbors[source].append((target, target_offset - source_offset))
        neighbors[target].append((source, source_offset - target_offset))

    columns = sorted(members)
    for sweep in (columns, reversed(columns)):
        for column in sweep:
            items = members[column]
            movable = [index for index, item in enumerate(items) if item in neighbors
                       and item not in ports and 'at' not in parts[item]]
            if len(movable) < 2:
                continue
            current = [items[index] for index in movable]
            ordered = sorted(current, key=lambda item: median(result[peer][1] + delta
                                                               for peer, delta in neighbors[item]))
            if ordered != current:
                port_positions = {item: result[item] for item in items if item in ports}
                for index, item in zip(movable, ordered):
                    items[index] = item
                place_column(column)
                # Different symbol heights can move a port into a different native pin order.
                if any(result[item] != position for item, position in port_positions.items()):
                    for index, item in zip(movable, current):
                        items[index] = item
                    place_column(column)


def layout(components, elements, groups):
    names, parts = list(components), list(components.values())
    parents = defaultdict(set)
    for group in groups:
        drivers = {spec['element'] for spec, _, pin in group if pin['direction'] == 'output'}
        for entry, _, pin in group:
            if pin['direction'] == 'input':
                parents[entry['element']].update(drivers - {entry['element']})
    layers = {}
    pending = list(range(len(parts)))
    while pending:
        index = next((i for i in pending if parents[i] <= layers.keys()), None)
        if index is None:
            node, feedback = feedback_edge(parents, pending, layers, names)
            parents[node].remove(feedback)
            continue
        layers[index] = 1 + max((layers[p] for p in parents[index] if p in layers), default=-1)
        pending.remove(index)

    members = defaultdict(list)
    for index in range(len(parts)):
        members[layers[index]].append(index)
    result = [None] * len(parts)
    fixed = []
    for part, element in zip(parts, elements):
        if 'at' in part:
            dx, dy = (a - p for a, p in zip(part['at'], element['pos']))
            fixed.append((element['min'][0] + dx, element['min'][1] + dy,
                          element['max'][0] + dx, element['max'][1] + dy))
    fixed.sort(key=lambda box: box[1])
    anchors = {}

    def place_column(column):
        anchor = anchors[column]
        y = 100
        for i in members[column]:
            element = elements[i]
            center = grid(y + element['pos'][1] - element['min'][1])
            if 'at' in parts[i]:
                result[i] = parts[i]['at']
            else:
                # Keep two cells for pin escapes between the fixed and automatic symbols.
                px, py = element['pos']
                xmin, ymin = element['min']
                xmax, ymax = element['max']
                for x1, top, x2, bottom in fixed:
                    if (anchor + xmax - px + GRID * 2 >= x1 and anchor + xmin - px - GRID * 2 <= x2
                            and center + ymax - py + GRID * 2 >= top and center + ymin - py - GRID * 2 <= bottom):
                        center = grid(bottom + GRID * 2 + 1 + py - ymin)
                result[i] = [anchor, center]
            y = center + element['max'][1] - element['pos'][1] + 80

    x = 100
    for column, items in sorted(members.items()):
        left = max(elements[i]['pos'][0] - elements[i]['min'][0] for i in items)
        right = max(elements[i]['max'][0] - elements[i]['pos'][0] for i in items)
        anchor = anchors[column] = grid(x + max(left, 0))
        place_column(column)
        x = anchor + max(right, 0) + 160
    # Use point-to-point signal flow to align components. Shared controls and
    # feedback should not pull otherwise independent data paths out of order.
    align_columns(members, layers, parts, elements, groups, result, place_column)
    return result


def grid(value):
    return ((value + GRID - 1) // GRID) * GRID


def escape(record, pin):
    x, y = pin['pos']
    left, top = record['min']
    right, bottom = record['max']
    preferred = 'right' if pin['direction'] == 'output' else 'left'
    distances = {'left': x - left, 'right': right - x, 'up': y - top, 'down': bottom - y}
    return min(distances, key=lambda side: (distances[side], side != preferred))


def symbol_width(name, components):
    def text_width(label):
        return sum(19 if c in 'WMwm' or east_asian_width(c) in ('W', 'F') else
                   14 if c.isupper() or c.isdigit() else 12
                   for c in label if not combining(c))

    sides = [max((text_width(p.get('attributes', {}).get('Label', instance))
                  for instance, p in components.items() if p['type'] in kinds), default=0)
             for kinds in ({'In', 'Clock'}, {'Out'})]
    span = max(sum(sides) + 24, text_width(Path(name).stem) + 12)
    return max(3, (span + GRID - 1) // GRID)


def write_layouts(stage, sheets):
    child_types = {p['type'].casefold() for sheet in sheets.values() for p in sheet['components'].values()
                   if p['type'].lower().endswith('.dig')}
    circuits = {}
    for name, sheet in sheets.items():
        parts = sheet['components']
        width = sheet.get('symbol_width')
        if width is None and name.casefold() in child_types:
            width = symbol_width(name, parts)
        circuits[name] = circuit_tree(parts, width)
    for name, (tree, _, _) in circuits.items():
        tree.write(stage/name, encoding='utf-8', xml_declaration=True)
    return circuits


def build_project(data, output, inspect, check_nets, preflight):
    main, sheets = design(data)
    if output.exists() or not output.parent.is_dir():
        raise ValueError('Use a new output directory under an existing parent directory.')
    with TemporaryDirectory(prefix='digital-build-', dir=output.parent) as directory:
        stage = Path(directory).resolve()
        circuits = write_layouts(stage, sheets)
        if any('partition' in sheet for sheet in sheets.values()):
            from partition import split
            expanded = {}
            existing = {name.casefold() for name in sheets}
            for name, sheet in sheets.items():
                if 'partition' in sheet:
                    native = inspect(stage/name, stage)['elements']
                    terminals(sheet, list(sheet['components']), native, name)
                    expanded.update(split(name, sheet, native, existing))
                else:
                    expanded[name] = sheet
            main, sheets = design({'main': main, 'sheets': expanded})
            circuits = write_layouts(stage, sheets)
        # Child port placement determines the parent's native pin order.
        plan = {}
        while len(plan) < len(sheets):
            name = next((n for n, s in sheets.items() if n not in plan and
                         all(p['type'] not in sheets or p['type'] in plan for p in s['components'].values())), None)
            if name is None:
                raise ValueError('Recursive sheet dependency in the build spec.')
            tree, positions, wires = circuits[name]
            sheet = sheets[name]
            names = list(sheet['components'])
            final = inspect(stage/name, stage)['elements']
            groups, opens = terminals(sheet, names, final, name)
            placement = layout(sheet['components'], final, groups)
            for record, position, (x, y) in zip(final, positions, placement):
                # Translation preserves native geometry, including rotated and child pins.
                dx, dy = x - record['pos'][0], y - record['pos'][1]
                for point in (record['pos'], record['min'], record['max'], *record.get('visual_bounds', ()),
                              *(p['pos'] for p in record['pins'])):
                    point[0] += dx
                    point[1] += dy
                position.attrib.update(x=str(x), y=str(y))
            connected = [item for group in groups for item in group]
            for spec, record, pin in connected:
                spec.setdefault('exit', escape(record, pin))
            routed = [(spec, part, pin, f'{names[spec["element"]]}.{pin["name"]}')
                      for spec, part, pin in connected]
            segments = route_plan(final, routed, GRID, [])[0] if routed else []
            for a, b in segments:
                wire = ET.SubElement(wires, 'wire')
                for tag, (x, y) in [('p1', a), ('p2', b)]:
                    ET.SubElement(wire, tag, x=str(x), y=str(y))
            ET.indent(tree, space='  ')
            tree.write(stage/name, encoding='utf-8', xml_declaration=True)
            plan[name] = [spec for spec, _, _ in connected + opens]
        check_nets(stage/main, plan)
        preflight(stage/main)
        with ExitStack() as rollback:
            output.mkdir()
            rollback.callback(output.rmdir)
            for name in sheets:
                target = output/name
                (stage/name).rename(target)
                rollback.callback(target.unlink)
            rollback.pop_all()
    return main
