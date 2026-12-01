"""Extract Digital sheets along explicit functional boundaries or independent logic cones."""

from collections import defaultdict
import re


PORTS = {'In', 'Out', 'Clock'}
IDENTIFIER = re.compile(r'[A-Za-z_][A-Za-z_0-9-]*')


def owners(parts, nets, options):
    groups = options.get('groups', {})
    if not isinstance(groups, dict) or type(options.get('auto', True)) is not bool:
        raise ValueError('partition.groups must be a map and auto must be boolean.')
    result = {}
    for group, names in groups.items():
        if not IDENTIFIER.fullmatch(group) or not isinstance(names, list) or not names:
            raise ValueError(f'Invalid partition group {group!r}.')
        for name in names:
            if not isinstance(name, str) or name not in parts or name in result or parts[name]['type'] in PORTS:
                raise ValueError(f'Invalid or repeated group member {name!r} in {group}.')
            result[name] = group
    if options.get('auto', True):
        for name, part in parts.items():
            if name not in result and part['type'] not in PORTS and '__' in name:
                prefix = name.split('__', 1)[0]
                if IDENTIFIER.fullmatch(prefix):
                    result[name] = prefix
        # Independent islands separated by interface or shared control nets make testable blocks.
        remaining = {name for name, part in parts.items() if name not in result and part['type'] not in PORTS}
        links = {n: set() for n in remaining}
        for net in nets:
            members = {n for n, _, _ in net}
            if members <= remaining:
                for name in members:
                    links[name].update(members)
        clusters = []
        while remaining:
            pending = [min(remaining)]
            cluster = set()
            while pending:
                node = pending.pop()
                if node not in cluster:
                    cluster.add(node)
                    pending.extend(links[node] - cluster)
            remaining -= cluster
            if len(cluster) >= 2:
                clusters.append(cluster)
        if result or len(clusters) > 1:
            for cluster in clusters:
                group = 'block_' + min(cluster)
                if group in result.values():
                    raise ValueError(f'Automatic group name {group} is already used. Specify groups explicitly.')
                result.update(dict.fromkeys(cluster, group))
    return result


def boundary_width(net, endpoints, parts, widths):
    candidates = set()
    for name, _, _ in endpoints:
        part = parts[name]
        if part['type'] in PORTS:
            candidates.add(1 if part['type'] == 'Clock' else part.get('attributes', {}).get('Bits', 1))
    if net in widths:
        candidates.add(widths[net])
    if len(candidates) != 1:
        raise ValueError(f'Crossing net {net!r} needs a consistent partition.widths entry.')
    return candidates.pop()


def symbol_width(group, child):
    # Cut-net labels are ASCII identifiers. Reserve space on both sides of the native 20-unit grid.
    def text_width(label):
        return sum(19 if c in 'WMwm' else 14 if c.isupper() or c.isdigit() else 12 for c in label)

    ports = child['components'].values()
    sides = [max((text_width(p['attributes']['Label']) for p in ports if p['type'] == kind), default=0)
             for kind in ('In', 'Out')]
    span = max(sum(sides) + 24, text_width(group) + 12)
    return max(3, (span + 19) // 20)


def split(sheet_name, sheet, native, existing):
    options = sheet['partition']
    if not isinstance(options, dict) or options.keys() - {'groups', 'widths', 'auto'}:
        raise ValueError('partition accepts groups, widths and auto.')
    parts, nets = sheet['components'], sheet['nets']
    widths = options.get('widths', {})
    if (not isinstance(widths, dict) or widths.keys() - nets.keys()
            or any(type(w) is not int or not 1 <= w <= 64 for w in widths.values())):
        raise ValueError('partition.widths needs existing net names and widths from 1 to 64.')
    names = list(parts)
    pin_info = {(name, p['name']): p['direction'] for name, element in zip(names, native) for p in element['pins']}

    def parse(endpoint):
        text = endpoint['pin'] if isinstance(endpoint, dict) else endpoint
        name, _, pin = text.partition('.')
        return name, pin, endpoint

    parsed = {key: list(map(parse, value)) for key, value in nets.items()}
    owner = owners(parts, parsed.values(), options)
    groups = sorted(set(owner.values()))
    if not groups:
        return {sheet_name: {k: v for k, v in sheet.items() if k != 'partition'}}
    parent = {'components': {n: p for n, p in parts.items() if n not in owner}, 'nets': {}}
    if 'symbol_width' in sheet:
        parent['symbol_width'] = sheet['symbol_width']
    children = {}
    labels = {p.get('attributes', {}).get('Label', n) for n, p in parent['components'].items()}
    for g in groups:
        if g in parent['components'] or g in labels or (g + '.dig').casefold() in existing:
            raise ValueError(f'Partition group {g!r} collides with a sheet, component or label.')
        existing.add((g + '.dig').casefold())
        parent['components'][g] = {'type': g + '.dig'}
        children[g] = {'components': {n: p for n, p in parts.items() if owner.get(n) == g}, 'nets': {}}
    for net, endpoints in parsed.items():
        blocks = defaultdict(list)
        for endpoint in endpoints:
            blocks[owner.get(endpoint[0])].append(endpoint)
        if len(blocks) == 1:
            g, = blocks
            target = parent if g is None else children[g]
            target['nets'][net] = nets[net]
            continue
        outputs = [n for n, pin, _ in endpoints if pin_info[n, pin] == 'output']
        if (len(outputs) != 1 or not IDENTIFIER.fullmatch(net)
                or any(pin_info[n, pin] not in ('input', 'output') for n, pin, _ in endpoints)):
            raise ValueError(f'Crossing net {net!r} needs an identifier and one directional driver; keep shared buses together.')
        bits = boundary_width(net, endpoints, parts, widths)
        wires = [e for _, _, e in blocks.get(None, [])]
        for g, local in blocks.items():
            if g is None:
                continue
            child = children[g]
            port = 'port__' + net
            if port in child['components']:
                raise ValueError(f'New port {port!r} collides with a component of {g}.')
            output = owner.get(outputs[0]) == g
            child['components'][port] = {'type': 'Out' if output else 'In', 'attributes': {'Label': net, 'Bits': bits}}
            child['nets'][net] = [*(e for _, _, e in local), port + ('.in' if output else '.out')]
            wires.append(g + '.' + net)
        parent['nets'][net] = wires
    for endpoint in sheet.get('open', []):
        name, _, _ = parse(endpoint)
        target = children[owner[name]] if name in owner else parent
        target.setdefault('open', []).append(endpoint)
    for group, child in children.items():
        child['symbol_width'] = symbol_width(group, child)
    return {**{g + '.dig': child for g, child in children.items()}, sheet_name: parent}
