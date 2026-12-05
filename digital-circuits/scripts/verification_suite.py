"""Run independent per-sheet regressions and reuse successful content-addressed checks."""

import hashlib
import json
import os
from pathlib import Path
import platform
import subprocess
import sys
from tempfile import NamedTemporaryFile
from time import monotonic
from xml.etree import ElementTree as ET
from zipfile import BadZipFile

from compare_circuits import COMBINATIONAL, SEQUENTIAL
from project_baseline import digest, scoped_path
from project_files import LIBRARY_MANIFEST, require_assets
from test_tables import TABLE_SUFFIXES


def signature(value):
    return hashlib.sha256(json.dumps(value, sort_keys=True).encode('utf-8')).hexdigest()


def file_hash(path):
    hashed = hashlib.sha256()
    with path.open('rb') as stream:
        for block in iter(lambda: stream.read(1024*1024), b''):
            hashed.update(block)
    return hashed.hexdigest()


def runtime_key(scripts, java, jar, timeout):
    info = subprocess.run([str(java), '-version'], capture_output=True, check=True, timeout=timeout)
    files = [jar, java, *sorted(scripts.glob('*.py')), *sorted(scripts.glob('*.java'))]
    for relative in ['release', 'lib/modules']:
        file = java.parent.parent/relative
        if file.is_file():
            files.append(file)
    return signature([sys.version, platform.platform(), str(jar), str(java),
                      (info.stdout+info.stderr).decode(errors='replace'), [(p.name, file_hash(p)) for p in files]])


def fingerprint(main, test, files, engine, job):
    # Digital also resolves by basename. A newly shadowing file invalidates the old resolution.
    root = main.parent
    names = {Path(name).name.casefold() for name in files}
    candidates = sorted(p.relative_to(root).as_posix() for p in root.rglob('*')
                        if p.name.casefold() in names and p.is_file())
    if len({Path(p).name.casefold() for p in candidates}) != len(candidates):
        return None
    manifest = root/LIBRARY_MANIFEST
    contents = {}
    for name in files:
        path = scoped_path(root, name)
        if not path.is_file():
            return None
        contents[name] = digest(path)
    return signature([engine, job, str(main), str(test), digest(test), contents, candidates,
                      digest(manifest) if manifest.is_file() else None])


def safe_closure(main, snapshot):
    require_assets(snapshot)
    if snapshot['library_dependencies'] or any(use['kind'] == 'HDL' for asset in snapshot['assets'].values()
                                               for use in asset['uses']):
        return None
    files = [main.name, *snapshot['dependencies']]
    for name in files:
        tree = ET.parse(scoped_path(main.parent, name))
        kinds = [node.text for node in tree.findall('./visualElements/visualElement/elementName')]
        allowed = COMBINATIONAL | SEQUENTIAL | {'ROM', 'RAMSinglePort', 'RAMDualPort'}
        if any(k not in allowed and not k.lower().endswith('.dig') for k in kinds):
            return None
        # Embedded test programs may import other stimuli not declared by the suite.
        if 'Testcase' in kinds:
            return None
    return sorted(set(files) | set(snapshot['assets']))


def cached_record(path):
    if path is not None and path.is_file():
        try:
            row = json.loads(path.read_text(encoding='utf-8'))
            if isinstance(row, dict) and isinstance(row.get('files'), list) and all(isinstance(n, str) for n in row['files']):
                return row
        except (ValueError, UnicodeError):
            pass
    return {}


def store_record(path, files, key):
    with NamedTemporaryFile('w', encoding='utf-8', dir=path.parent, delete=False) as handle:
        temp = Path(handle.name)
        try:
            json.dump({'files': files, 'key': key}, handle)
        except BaseException:
            handle.close()
            temp.unlink()
            raise
    try:
        os.replace(temp, path)
    finally:
        temp.unlink(missing_ok=True)


def run_suite(spec, suite, cache, full, engine, inspect, verify):
    if not isinstance(spec, dict) or set(spec) != {'checks'} or not isinstance(spec['checks'], list) or not spec['checks']:
        raise ValueError('Suite needs a nonempty checks array.')
    jobs = []
    for job in spec['checks']:
        if not isinstance(job, dict) or set(job) not in ({'sheet', 'tests'}, {'sheet', 'cycles'}):
            raise ValueError('Each suite check requires sheet and either tests or cycles.')
        if any(not isinstance(value, str) or not value for value in job.values()):
            raise ValueError('Suite paths must be nonempty strings.')
        mode = 'cycles' if 'cycles' in job else 'tests'
        main, test = [scoped_path(suite.parent, job[k]) for k in ('sheet', mode)]
        if main.suffix.lower() != '.dig' or (mode == 'tests' and test.suffix.lower() not in TABLE_SUFFIXES):
            raise ValueError('Suite checks take .dig sheets and literal vector tables or JSON cycles.')
        jobs.append((job, mode, main, test))
    if cache:
        cache.mkdir(parents=True, exist_ok=True)
    start = monotonic()
    engine = engine() if cache else None
    ran = reused = 0
    failures = []
    for job, mode, main, test in jobs:
        label = job['sheet'] + ' / ' + job[mode]
        try:
            missing = next((path for path in (main, test) if not path.is_file()), None)
            record = cache/(signature([str(suite), job])+'.pass.json') if cache else None
            previous = cached_record(record) if missing is None and not full else {}
            if previous and main.name in previous['files'] and previous.get('key') and previous['key'] == fingerprint(
                    main, test, previous['files'], engine, job):
                reused += 1
                print(f'REUSED {label}')
                continue
            ran += 1
            print(f'RUN {label}', flush=True)
            if missing is not None:
                raise ValueError(f'Missing suite input: {missing}')
            files = None
            if cache:
                before = digest(main)
                snapshot = inspect(main)
                files = safe_closure(main, snapshot)
                if files:
                    hashes = {name: item['sha256'] for group in ('dependencies', 'assets')
                              for name, item in snapshot[group].items()}
                    if before != digest(main) or any(digest(scoped_path(main.parent, n)) != h for n, h in hashes.items()):
                        raise ValueError('Project changed during dependency inspection. Retry.')
                    key = fingerprint(main, test, files, engine, job)
            verify(main, mode, test, snapshot if cache else None)
            if files and key:
                if key != fingerprint(main, test, files, engine, job):
                    raise ValueError('Project changed during verification. Retry.')
                store_record(record, files, key)
        except (OSError, ValueError, KeyError, ET.ParseError, BadZipFile, subprocess.TimeoutExpired) as error:
            failures.append(f'{label}: {error}')
            print(f'FAILED {failures[-1]}')
    print(f'Suite: ran {ran}, reused {reused}, failed {len(failures)}, elapsed {monotonic()-start:.2f}s.')
    if failures:
        raise ValueError('\n'.join(failures))
