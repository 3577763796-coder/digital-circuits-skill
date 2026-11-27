"""Orthogonal wiring for a placed Digital circuit with an empty wire list."""

from collections import defaultdict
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


class Router:
    def __init__(self, records, terminals, grid):
        self.grid = grid
        self.occupied = defaultdict(dict)
        self.graphs = defaultdict(lambda: defaultdict(set))
        self.groups = defaultdict(list)
        self.pins = {self.cell(pin['pos']) for item in records for pin in item['pins']}
        self.blocks = set()
        for record in records:
            x1, y1 = record['min']
            x2, y2 = record['max']
            for x in range(-(-x1 // grid), x2 // grid + 1):
                for y in range(-(-y1 // grid), y2 // grid + 1):
                    self.blocks.add((x, y))
        for plan, record, pin, reference in terminals:
            self.reserve(plan, record, pin, reference)
        xs, ys = zip(*(self.blocks | self.pins | self.occupied.keys()))
        self.area = min(xs) - 7, max(xs) + 8, min(ys) - 7, max(ys) + 8

    def cell(self, point):
        if any(coordinate % self.grid for coordinate in point):
            raise ValueError(f'Pin {point} is outside the routing grid of {self.grid}.')
        return tuple(int(coordinate // self.grid) for coordinate in point)

    def point(self, cell):
        return tuple(coordinate * self.grid for coordinate in cell)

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
        if escape in self.blocks or escape in self.pins or escape in self.occupied:
            raise ValueError(f'{reference}: the pin exit is blocked at {self.point(escape)}.')
        net = plan['net']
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
        adjacent = next(iter(occupants.values()))
        vertical_to_path = -movement[1], movement[0]
        if adjacent == {offset(point, vertical_to_path), offset(point, opposed(vertical_to_path))}:
            return 10
        return None

    def find_path(self, net, start, previous_step, tree, unused_escapes):
        goals = {point for point in tree if point not in self.pins and len(self.occupied[point]) == 1}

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

        for net in priority + sorted(self.groups.keys() - set(priority), key=lambda n: (weight(n), n), reverse=True):
            terminals = self.groups[net]
            if len(terminals) < 2:
                raise ValueError(f'{net}: a planned wire needs at least two terminals.')
            source = next((port for port in terminals if port[2]), terminals[0])
            destinations = [port for port in terminals if port != source]
            tree = set(source[:2])
            while destinations:
                nearest = min(destinations, key=lambda port: min(distance(port[1], point) for point in tree))
                destinations.remove(nearest)
                origin, escape, _ = nearest
                direction = escape[0] - origin[0], escape[1] - origin[1]
                path = self.find_path(net, escape, direction, tree, {p[1] for p in destinations})
                for start, end in zip(path, path[1:]):
                    self.add_edge(net, start, end)
                tree.update(path)
                tree.add(origin)

    def segments(self):
        result = []
        bends = 0
        for graph in self.graphs.values():
            ends = {point for point, neighbors in graph.items() if len(neighbors) != 2 or is_corner(point, neighbors)}
            bends += sum(len(graph[point]) == 2 for point in ends)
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
        crossings = sum(len(nets) > 1 for nets in self.occupied.values())
        return result, crossings, bends, sum(distance(a, b) for a, b in result)


def route_plan(records, terminals, grid, priority):
    if grid < 1:
        raise ValueError('Grid spacing must be positive.')
    priorities = list(dict.fromkeys(priority))
    unknown = set(priorities) - {plan['net'] for plan, *_ in terminals}
    if unknown:
        raise ValueError('Unknown priority net(s): ' + ', '.join(sorted(unknown)))
    attempted = set()
    while len(attempted) < 12:
        attempted.add(tuple(priorities))
        router = Router(records, terminals, grid)
        try:
            router.connect(priorities)
            return router.segments()
        except Unroutable as error:
            priorities = [error.net, *(net for net in priorities if net != error.net)]
            if tuple(priorities) in attempted or len(attempted) == 12:
                raise
