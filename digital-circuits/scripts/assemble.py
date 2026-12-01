"""Assemble Digital program images with customasm and verify their word boundaries."""

from hashlib import sha256
from pathlib import Path
import re
import shutil
import subprocess
from tempfile import TemporaryDirectory

from project_baseline import scoped_path


def word_size(bits):
    if type(bits) is not int or bits not in range(8, 65, 8):
        raise ValueError('Program word width must be 8, 16, 24, 32, 40, 48, 56 or 64 bits.')
    return bits // 8


def intel_hex(path, bits):
    size = word_size(bits)
    data = {}
    base = 0
    ended = False
    for i, line in enumerate(path.read_text(encoding='ascii').splitlines(), 1):
        row = line.strip()
        if not row:
            continue
        if ended or not re.fullmatch(r':[0-9a-fA-F]+', row) or len(row) % 2 != 1:
            raise ValueError(f'{path.name}:{i}: invalid Intel HEX record.')
        record = bytes.fromhex(row[1:])
        if len(record) < 5 or len(record) != record[0] + 5 or sum(record) % 256:
            raise ValueError(f'{path.name}:{i}: invalid record length or checksum.')
        address = int.from_bytes(record[1:3], 'big')
        kind, payload = record[3], record[4:-1]
        if kind == 0 and address + len(payload) <= 65536:
            for offset, byte in enumerate(payload, base + address):
                if offset in data:
                    raise ValueError(f'{path.name}:{i}: overlapping data at byte 0x{offset:X}.')
                data[offset] = byte
        elif kind == 1 and address == 0 and not payload:
            ended = True
        elif kind in (2, 4) and address == 0 and len(payload) == 2:
            base = int.from_bytes(payload, 'big') << (4 if kind == 2 else 16)
        else:
            raise ValueError(f'{path.name}:{i}: unsupported Intel HEX record type or address ({kind}).')
    if not ended or not data:
        raise ValueError(f'{path.name}: expected program data followed by an Intel HEX EOF record.')
    starts = {offset - offset % size for offset in data}
    for start in sorted(starts):
        if any(start + offset not in data for offset in range(size)):
            raise ValueError(f'{path.name}: incomplete {bits}-bit word at byte 0x{start:X}.')
    return data


def compare_image(image, reference, bits):
    actual, expected = intel_hex(image, bits), intel_hex(reference, bits)
    if actual != expected:
        address = min(i for i in actual.keys() | expected.keys() if actual.get(i) != expected.get(i))
        raise ValueError(f'Program differs from {reference.name} at byte 0x{address:X}: '
                         f'expected {expected.get(address)!r}, observed {actual.get(address)!r}.')


def assemble(sources, output, assembler, bits, timeout, reference=None, legacy=False, cwd=None):
    size = word_size(bits)
    executable = shutil.which(assembler)
    if executable is None:
        raise ValueError('customasm executable not found. Install customasm or set --customasm to its path.')
    if output.suffix.lower() != '.hex' or output.exists() or not output.parent.is_dir():
        raise ValueError('Use a new .hex output path in an existing directory.')
    with TemporaryDirectory(prefix='digital-assemble-') as directory:
        image = Path(directory)/'program.hex'
        command = [executable, *(str(path) for path in sources), '--color=off',
                   '-f', 'intelhex,addr_unit:8', '-o', str(image)]
        if legacy:
            command.append('--legacy=on')
        result = subprocess.run(command, cwd=cwd, stdin=subprocess.DEVNULL, capture_output=True,
                                text=True, encoding='utf-8', errors='replace', timeout=timeout)
        if result.returncode or not image.is_file():
            diagnostic = (result.stdout + '\n' + result.stderr).strip()
            raise ValueError(f'customasm failed ({result.returncode}) for {sources[-1].name}.\n{diagnostic}')
        data = intel_hex(image, bits)
        if reference is not None:
            compare_image(image, reference, bits)
        contents = image.read_bytes()
        with output.open('xb') as stream:
            stream.write(contents)
    print(f'Assembled {sources[-1].name}: {len(data) // size} {bits}-bit words, SHA-256 {sha256(contents).hexdigest()}.')
    return max(data) // size


def project_files(root, values):
    if not isinstance(values, list) or not values or any(not isinstance(v, str) or not v for v in values):
        raise ValueError('List one or more project-relative assembly source files.')
    paths = [scoped_path(root, value) for value in values]
    for path in paths:
        if not path.is_file():
            raise ValueError(f'Assembly input is missing: {path.relative_to(root).as_posix()}')
    return paths


def assemble_cases(root, request, stage, assembler, timeout):
    if not isinstance(request, dict):
        raise ValueError('Assembly scenarios must be a JSON object.')
    fields = {'rules', 'rom', 'word_bits', 'big_endian', 'legacy'}
    suite = {key: value for key, value in request.items() if key not in fields}
    rules = project_files(root, request['rules']) if 'rules' in request else []
    rom, bits = request.get('rom'), request.get('word_bits', 16)
    big, legacy = request.get('big_endian', True), request.get('legacy', False)
    word_size(bits)
    if not isinstance(rom, str) or not rom or type(big) is not bool or type(legacy) is not bool:
        raise ValueError('Specify the top-level ROM label and boolean big_endian or legacy options.')
    cases = suite.get('cases')
    if not isinstance(cases, list) or not cases:
        raise ValueError('Provide at least one assembly case.')
    generated = []
    for index, case in enumerate(cases, 1):
        if not isinstance(case, dict) or set(case) - {'name', 'steps', 'sources', 'expected_hex', 'events', 'drivers'}:
            raise ValueError(f'Assembly case {index}: expected name, sources, steps and optional expected_hex or events.')
        sources = project_files(root, case.get('sources'))
        ref = project_files(root, [case['expected_hex']])[0] if 'expected_hex' in case else None
        image = stage/f'case-{index}.hex'
        try:
            highest_word = assemble([*rules, *sources], image, assembler, bits, timeout,
                                    reference=ref, legacy=legacy, cwd=root)
        except ValueError as error:
            raise ValueError(f'Assembly case {case.get("name", index)!r}: {error}') from error
        result = {key: value for key, value in case.items() if key not in {'sources', 'expected_hex'}}
        result['program'] = {'file': image.name, 'rom': rom, 'word_bits': bits,
                             'big_endian': big, 'highest_word': highest_word}
        generated.append(result)
    suite['cases'] = generated
    return suite
