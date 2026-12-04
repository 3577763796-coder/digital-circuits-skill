"""Orthogonal wiring for placed Digital circuits."""

from collections import defaultdict, deque
from functools import cache
from heapq import heappop, heappush
from itertools import count


SIDES = {'right': (1, 0), 'down': (0, 1), 'left': (-1, 0), 'up': (0, -1)}


def offset(point, vector):
    return point[0] + vector[0], point[1] + vector[1]


def distance(a, b):
    return abs(a[0] - b[0]) + abs(a[1] - b[1])


def opposed(vector):
    return -vector[0], -vector[1]


def is_corner(point, neighbors):
    return any(sum(other[i] for other in neighbors) != 2 * point[i] for i in (0, 1))


class Unroutable(ValueError):
    def __init__(self, net, pin):
        super().__init__(f'Unable to route {net} to {pin}. Leave more space or adjust pin exit and net priority.')
        self.net = net


class RouteGuides:
    def __init__(self, spec, records, nets, grid):
        if not isinstance(spec, dict) or set(spec) - {'zones', 'channels'}:
            raise ValueError('Routing guides accept zones and channels.')
        self.zones = {}
        zones = spec.get('zones', {})
        if not isinstance(zones, dict):
            raise ValueError('zones must map zone names to element indices.')
        for zone, indices in zones.items():
            if not zone.strip() or not isinstance(indices, list) or not indices:
                raise ValueError(f'Expected element indices for zone {zone!r}.')
            for i in indices:
                if type(i) is not int or not 0 <= i < len(records) or i in self.zones:
                    raise ValueError(f'Invalid or repeated element {i!r} in zone {zone}.')
                self.zones[i] = zone
        self.channels = []
        self.ends = []
        channels = spec.get('channels', [])
        if not isinstance(channels, list):
            raise ValueError('channels must be an array.')
        for ch in channels:
            if not isinstance(ch, dict) or set(ch) != {'net', 'axis', 'at', 'from', 'to'}:
                raise ValueError('Each channel needs net, axis, at, from, and to.')
            axis, net = ch['axis'], ch['net']
            if axis not in ('horizontal', 'vertical') or not isinstance(net, str) or net not in nets:
                raise ValueError(f'Invalid channel axis or net: {ch}.')
            values = [ch[k] for k in ('at', 'from', 'to')]
            if any(type(v) is not int or v % grid for v in values) or values[1] >= values[2]:
                raise ValueError(f'Channel coordinates must be on the grid with from < to: {ch}.')
            at, start, stop = (v // grid for v in values)
            along = 0 if axis == 'horizontal' else 1
            self.channels.append((net, along, at, start, stop))
            self.ends.extend((v, at) if along == 0 else (at, v) for v in (start, stop))

    def cost(self, net, point, direction):
        own = []
        other_lane = False
        for owner, along, at, start, stop in self.channels:
            if not direction[along] or not start <= min(point[along], point[along] + direction[along]) < stop:
                continue
            on_lane = point[1 - along] == at
            if net == owner:
                own.append(on_lane)
            elif on_lane:
                other_lane = True
        return (4 if own and not any(own) else 0) + (8 if other_lane else 0)


class Router:
    def __init__(self, records, terminals, grid, guides, locked):
        self.grid = grid
        self.guides = guides
        self.occupied = defaultdict(dict)
        self.graphs = defaultdict(lambda: defaultdict(set))
        self.groups = defaultdict(list)
        self.anchor_ends = defaultdict(set)
        self.anchors = defaultdict(set)
        self.locked_ends = set()
        self.pins = {self.cell(pin['pos']) for item in records for pin in item['pins']}
        self.blocks = set()
        self.label_area = set()
        self.child_captions = set()
        for record in records:
            x1, y1 = record['min']
            x2, y2 = record['max']
            for x in range(-(-x1 // grid), x2 // grid + 1):
                for y in range(-(-y1 // grid), y2 // grid + 1):
                    self.blocks.add((x, y))
            visible = record.get('visual_bounds')
            if visible and visible != [record['min'], record['max']]:
                (left, top), (right, bottom) = visible
                # The native SVG junction dot and its outline extend six units.
                # Prefer clearance but allow a route through a crowded label area.
                margin = 6
                axis = 0 if record.get('rotate', 0) % 2 else 1
                custom = record.get('kind', '').lower().endswith('.dig')
                body_start, body_end = record['min'][axis], record['max'][axis]
                for x in range(-(-(left - margin) // grid), (right + margin) // grid + 1):
                    for y in range(-(-(top - margin) // grid), (bottom + margin) // grid + 1):
                        cell = (x, y)
                        self.label_area.add(cell)
                        # Captions can extend across the adjacent routing channel. Pin leads
                        # can travel parallel to a caption and turn after clearing its end.
                        if custom and not body_start <= cell[axis] * grid <= body_end:
                            self.child_captions.add(cell)
        for net, a, b in locked:
            self.lock_wire(net, a, b)
        for plan, record, pin, reference in terminals:
            self.reserve(plan, record, pin, reference)
        xs, ys = zip(*(self.blocks | self.pins | self.occupied.keys() | set(guides.ends)))
        self.area = min(xs) - 7, max(xs) + 8, min(ys) - 7, max(ys) + 8

    def cell(self, point):
        if any(coordinate % self.grid for coordinate in point):
            raise ValueError(f'Pin {point} is outside the routing grid of {self.grid}.')
        return tuple(int(coordinate // self.grid) for coordinate in point)

    def point(self, cell):
        return tuple(coordinate * self.grid for coordinate in cell)

    def lock_wire(self, net, a, b):
        aligned = all(value % self.grid == 0 for value in (*a, *b))
        orthogonal = a[0] == b[0] or a[1] == b[1]
        if not aligned or not orthogonal:
            if isinstance(net, str):
                raise ValueError(f'{net}: existing segment {a} to {b} is diagonal or off the routing grid.')
            # Keep the search outside the conservative grid envelope of an irregular locked wire.
            xs, ys = (range(min(x, y) // self.grid, -(-max(x, y) // self.grid) + 1) for x, y in zip(a, b))
            self.blocks.update((x, y) for x in xs for y in ys)
            return
        start, end = sorted((self.cell(a), self.cell(b)))
        positions = [(x, y) for x in range(start[0], end[0] + 1) for y in range(start[1], end[1] + 1)]
        if not isinstance(net, str):
            self.locked_ends.update((start, end))
        else:
            self.anchor_ends[net].update((start, end))
            self.anchors[net].update(positions)
        if start == end:
            self.occupied[start][net] = set()
        for first, second in zip(positions, positions[1:]):
            self.add_edge(net, first, second)

    def reserve(self, plan, record, pin, reference):
        if 'exit' in plan:
            side = plan['exit']
        elif record['rotate']:
            raise ValueError(f'{reference}: set exit for this rotated element.')
        elif pin['name'] == 'sel' and record['kind'] in ('Decoder', 'Multiplexer'):
            side = 'down'
        else:
            side = 'right' if pin['direction'] == 'output' else 'left'
        if side not in SIDES:
            raise ValueError(f'{reference}: invalid exit direction {side!r}.')
        origin = self.cell(pin['pos'])
        if origin in self.occupied:
            raise ValueError(f'{reference}: overlaps another planned pin at {pin["pos"]}.')
        escape = offset(origin, SIDES[side])
        net = plan['net']
        occupants = self.occupied.get(escape, {})
        # Pin stubs on the same net may meet in a single grid cell.
        if escape in self.blocks or escape in self.pins or (occupants and set(occupants) != {net}):
            raise ValueError(f'{reference}: the pin exit is blocked at {self.point(escape)}.')
        self.add_edge(net, origin, escape)
        self.groups[net].append((origin, escape, pin['direction'] == 'output'))

    def add_edge(self, net, a, b):
        for start, end in ((a, b), (b, a)):
            adjacent = self.graphs[net][start]
            adjacent.add(end)
            self.occupied[start][net] = adjacent

    def crossing_cost(self, point, movement, net):
        x, y = point
        min_x, max_x, min_y, max_y = self.area
        if not (min_x <= x <= max_x and min_y <= y <= max_y) or point in self.blocks or point in self.pins:
            return None
        occupants = self.occupied.get(point, {})
        if not occupants:
            return 0
        if len(occupants) > 1:
            return None
        if net in occupants:
            return 0
        if point in self.locked_ends or any(point in self.anchor_ends.get(owner, ()) for owner in occupants):
            return None
        adjacent = next(iter(occupants.values()))
        vertical_to_path = -movement[1], movement[0]
        if adjacent == {offset(point, vertical_to_path), offset(point, opposed(vertical_to_path))}:
            return 10
        return None

    def find_path(self, net, start, previous_step, tree, unused_escapes):
        goals = {point for point in tree if point not in self.pins and point not in self.blocks
                 and len(self.occupied[point]) == 1}
        if not goals:
            raise Unroutable(net, self.point(start))

        @cache
        def estimated_cost(point):
            return min(distance(point, goal) for goal in goals)

        order = count()
        start_state = start, previous_step
        queue = [(estimated_cost(start), 0, next(order), start_state)]
        best = {start_state: 0}
        parent = {}
        while queue:
            _, cost, _, state = heappop(queue)
            if cost != best[state]:
                continue
            point, heading = state
            if point in goals:
                path = [point]
                while state in parent:
                    state = parent[state]
                    path.append(state[0])
                return path[::-1]
            crossing = bool(self.occupied.get(point)) and net not in self.occupied[point]
            for direction in (heading,) if crossing else SIDES.values():
                if direction == opposed(heading):
                    continue
                following = offset(point, direction)
                penalty = self.crossing_cost(following, direction, net)
                if penalty is None or following in unused_escapes:
                    continue
                candidate = following, direction
                new_cost = cost + 1 + penalty + 5 * (direction != heading)
                if following in self.label_area:
                    new_cost += 20
                if following in self.child_captions:
                    new_cost += 100
                if self.guides.channels:
                    new_cost += self.guides.cost(net, point, direction)
                if new_cost < best.get(candidate, float('inf')):
                    best[candidate] = new_cost
                    parent[candidate] = state
                    heappush(queue, (new_cost + estimated_cost(following), new_cost, next(order), candidate))
        raise Unroutable(net, self.point(start))

    def connect(self, priority):
        def weight(net):
            points = [escape for _, escape, _ in self.groups[net]]
            xs, ys = zip(*points)
            return len(points), max(xs) - min(xs) + max(ys) - min(ys)

        order = [net for net in priority if net in self.groups]
        order.extend(sorted(self.groups.keys() - set(priority), key=lambda n: (weight(n), n), reverse=True))
        for net in order:
            terminals = self.groups[net]
            if net in self.anchors:
                tree = self.anchors[net].copy()
                destinations = list(terminals)
            else:
                if len(terminals) < 2:
                    raise ValueError(f'{net}: a planned wire needs at least two terminals.')
                source = next((port for port in terminals if port[2]), terminals[0])
                destinations = [port for port in terminals if port != source]
                tree = set(source[:2])
            # Keep the original terminal order for ties and only compare to new tree points.
            remaining = {port: min(distance(port[1], point) for point in tree) for port in destinations}
            while remaining:
                nearest = min(remaining, key=remaining.__getitem__)
                del remaining[nearest]
                origin, escape, _ = nearest
                direction = escape[0] - origin[0], escape[1] - origin[1]
                path = self.find_path(net, escape, direction, tree, {p[1] for p in remaining})
                for start, end in zip(path, path[1:]):
                    self.add_edge(net, start, end)
                added = set(path) - tree
                added.add(origin)
                tree.update(added)
                for port, closest in remaining.items():
                    remaining[port] = min(closest, min(distance(port[1], point) for point in added))

    def segments(self):
        result = []
        bends = 0
        for net, graph in self.graphs.items():
            if not isinstance(net, str):
                continue
            ends = {point for point, neighbors in graph.items() if len(neighbors) != 2 or is_corner(point, neighbors)}
            bends += sum(len(graph[point]) == 2 for point in ends)
            ends.update(self.anchor_ends.get(net, ()))
            emitted = set()
            for start in sorted(ends):
                for next_cell in sorted(graph[start]):
                    previous, current = start, next_cell
                    while current not in ends:
                        previous, current = current, next(iter(graph[current] - {previous}))
                    segment = tuple(sorted((start, current)))
                    if segment not in emitted:
                        emitted.add(segment)
                        result.append((self.point(start), self.point(current)))
        crossings = sum(len(nets) > 1 and any(isinstance(net, str) for net in nets)
                        for nets in self.occupied.values())
        return result, crossings, bends, sum(distance(a, b) for a, b in result)

    def report(self, terminals):
        details = defaultdict(list)
        for port, _, pin, reference in terminals:
            details[port['net']].append((self.cell(pin['pos']), reference, self.guides.zones.get(port['element']),
                                         pin['direction'] == 'output'))
        nets = {}
        for net, graph in self.graphs.items():
            if net not in details:
                continue
            # Incremental routes reserve only new terminals; the driver may be on locked wiring.
            origin, source, _, _ = min(details[net], key=lambda item: (not item[3], item[1]))
            # Grid edges have equal length. Measure the actual shortest routed path to each pin.
            steps = {origin: 0}
            queue = deque([origin])
            while queue:
                point = queue.popleft()
                for neighbor in graph[point]:
                    if neighbor not in steps:
                        steps[neighbor] = steps[point] + 1
                        queue.append(neighbor)
            zones = sorted({zone for _, _, zone, _ in details[net] if zone})
            excess, worst = max(((steps[p] - distance(p, origin)) * self.grid, ref)
                                for p, ref, _, _ in details[net] if p != origin)
            nets[net] = {'length': sum(map(len, graph.values())) * self.grid // 2,
                         'bends': sum(len(peers) == 2 and is_corner(p, peers) for p, peers in graph.items()),
                         'crossings': sum(len(self.occupied[p]) > 1 for p in graph),
                         'zones': zones, 'zone_count': len(zones), 'max_detour': excess,
                         'path': [source, worst]}
        rankings = {key: sorted((net for net in nets if nets[net][key] > threshold),
                                key=lambda net: (-nets[net][key], net))
                    for key, threshold in [('zone_count', 1), ('max_detour', 0), ('crossings', 0)]}
        return {'nets': nets, 'rankings': rankings}


def route_plan(records, terminals, grid, priority, guides=None, report=None, locked=(), report_terminals=None):
    if grid < 1:
        raise ValueError('Grid spacing must be positive.')
    priorities = list(dict.fromkeys(priority))
    nets = {plan['net'] for plan, *_ in terminals} | {net for net, _, _ in locked if isinstance(net, str)}
    guides = RouteGuides({} if guides is None else guides, records, nets, grid)
    unknown = set(priorities) - nets
    if unknown:
        raise ValueError('Unknown priority net(s): ' + ', '.join(sorted(unknown)))
    attempted = set()
    while len(attempted) < 12:
        attempted.add(tuple(priorities))
        router = Router(records, terminals, grid, guides, locked)
        try:
            router.connect(priorities)
            if report is not None:
                report.update(router.report(terminals if report_terminals is None else report_terminals))
            return router.segments()
        except Unroutable as error:
            priorities = [error.net, *(net for net in priorities if net != error.net)]
            if tuple(priorities) in attempted or len(attempted) == 12:
                raise
