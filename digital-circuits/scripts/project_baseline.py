"""Check dependency snapshots and report which subcircuit instances need review."""

from collections import Counter
import hashlib
import os


def digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def scoped_path(root, value):
    path = (root/value.replace('\\', '/')).resolve()
    if not path.is_relative_to(root):
        raise ValueError(f'Reference leaves the local project: {value}')
    return path


def require_baseline(snapshot):
    if not isinstance(snapshot.get('dependencies'), dict) or not isinstance(snapshot.get('instances'), list):
        raise ValueError('This snapshot has no dependency signatures. Rerun inspect with the current skill.')


def instance_name(instance, main):
    sheet = instance['sheet'] or main
    index = instance['element']
    label = instance['label']
    path = instance.get('instance_path', [])
    return (f'{sheet}: {label or instance["file"]} #{index} at {instance["pos"]}'
            + (f' ({"/".join(path)})' if len(path) > 1 else ''))


def affected(files, instances, main):
    pending = set(files)
    impacted = {}
    while pending:
        parents = set()
        for instance in instances:
            if instance['file'] in pending:
                key = (tuple(instance['instance_path']) if 'instance_path' in instance else
                       (instance['sheet'], instance['file'], instance['label'], tuple(instance['pos'])))
                if key not in impacted:
                    impacted[key] = instance_name(instance, main)
                    if instance['sheet']:
                        parents.add(instance['sheet'])
        pending = parents
    return sorted(impacted.values())


def changed_files(snapshot, root):
    require_baseline(snapshot)
    return {file for file, expected in snapshot['dependencies'].items()
            if not (path := scoped_path(root, file)).is_file() or digest(path) != expected['sha256']}


def check_route_snapshot(snapshot, circuit, hierarchical):
    if 'dependencies' not in snapshot and not hierarchical:
        return
    changes = changed_files(snapshot, circuit.parent)
    if changes:
        locations = affected(changes, snapshot['instances'], circuit.name)
        raise ValueError('Dependency pins may be stale. Changed files: ' + ', '.join(sorted(changes))
                         + '. Check instances: ' + '; '.join(locations) + '. Run verify --baseline or refresh inspect.')
    if snapshot['dependencies']:
        # Digital resolves .dig references by basename. A new duplicate may shadow a recorded file.
        names = {os.path.normcase(file.rsplit('/', 1)[-1]) for file in snapshot['dependencies']}
        counts = Counter(os.path.normcase(p.name) for p in circuit.parent.rglob('*')
                         if os.path.normcase(p.name) in names and p.is_file())
        duplicates = sorted(name for name in names if counts[name] > 1)
        if duplicates:
            raise ValueError('Ambiguous dependency filenames: ' + ', '.join(duplicates))


def port_summary(ports):
    return ', '.join(f'{p["name"]} {p["direction"]} {p["bits"]}-bit' + (' clock' if p['clock'] else '')
                     + (f' pin {p["number"]}' if p['number'] else '') for p in ports) or '(no ports)'


def instance_map(instances, hierarchical=False):
    if hierarchical:
        return {tuple(i['instance_path']): i for i in instances}
    labels = Counter((i['sheet'], i['label']) for i in instances if i['label'])
    return {(i['sheet'], i['label'] if labels[i['sheet'], i['label']] == 1 else tuple(i['pos'])): i
            for i in instances}


def asset_signature(record):
    if record is None:
        return None
    uses = Counter((use['sheet'], use['label'], use['kind'], use['reference']) for use in record['uses'])
    return record['sha256'], uses


def check_baseline(before, after, main):
    require_baseline(before)
    previous, current = before['dependencies'], after['dependencies']
    messages = []
    changed = set()
    for file in sorted(before.get('library_dependencies', {}).keys() | after.get('library_dependencies', {}).keys()):
        if before.get('library_dependencies', {}).get(file) != after.get('library_dependencies', {}).get(file):
            changed.add('@digital-lib/' + file)
            messages.append(f'{file}: Digital library dependency changed.')
    for file in sorted(previous.keys() | current.keys()):
        old, new = previous.get(file), current.get(file)
        if old == new:
            continue
        changed.add(file)
        if old is None or new is None:
            messages.append(f'{file}: dependency {"added" if old is None else "removed"}.')
        elif old['ports'] != new['ports']:
            messages.append(f'{file}: port declaration changed from [{port_summary(old["ports"])}]'
                            f' to [{port_summary(new["ports"])}].')
        else:
            messages.append(f'{file}: fingerprint changed. Declared ports match. Review the subcircuit changes.')
    if 'assets' in before:
        old_assets, new_assets = before['assets'], after['assets']
        for file in sorted(old_assets.keys() | new_assets.keys()):
            old, new = old_assets.get(file), new_assets.get(file)
            if asset_signature(old) == asset_signature(new):
                continue
            uses = [use for record in (old, new) if record for use in record['uses']]
            locations = sorted({f'{use["sheet"]}: {use["label"] or use["kind"]} #{use["element"]}' for use in uses})
            changed.update(use['sheet'] for use in uses)
            action = 'added' if old is None else 'removed' if new is None else 'changed'
            messages.append(f'{file}: external dependency {action}. Used by ' + '; '.join(locations) + '.')
    hierarchical = all('instance_path' in item for item in before['instances'] + after['instances'])
    old_instances = instance_map(before['instances'], hierarchical)
    new_instances = instance_map(after['instances'], hierarchical)
    for key in old_instances.keys() & new_instances.keys():
        old, new = old_instances[key], new_instances[key]
        parameters_changed = 'parameters' in old and old['parameters'] != new.get('parameters')
        if all(old[attr] == new[attr] for attr in ('file', 'ports', 'pins')) and not parameters_changed:
            continue
        where = instance_name(new, main)
        if old['file'] != new['file']:
            messages.append(f'{where}: resolved subcircuit changed from {old["file"]} to {new["file"]}.')
        if old['ports'] != new['ports']:
            messages.append(f'{where}: effective ports changed from [{port_summary(old["ports"])}]'
                            f' to [{port_summary(new["ports"])}].')
        if old['pins'] != new['pins']:
            messages.append(f'{where}: pin positions, order, names or directions changed.')
        if parameters_changed:
            messages.append(f'{where}: generic parameters changed.')
    if messages:
        instances = after['instances'] + before['instances']
        locations = affected(changed, instances, main)
        if locations:
            messages.append('Check affected instances: ' + '; '.join(locations))
        raise ValueError('\n'.join(messages))
    print(f'Dependency baseline matched ({len(current)} .dig files).')
