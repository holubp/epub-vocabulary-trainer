"""Generate compact tables from the public Unicode 16.0.0 character database."""

import argparse
from hashlib import sha256
import json
from pathlib import Path
import sys
import traceback

# Called as a script from an uninstalled source checkout.
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from epub_vocab.diagnostics import diagnostics, phase


VERSION = '16.0.0'
HASHES = {
    'GraphemeBreakProperty.txt': 'c29360bd6f7132811d701d29069541e827eb44bfc4c8fbde8c370d6982689dc1',
    'emoji-data.txt': 'f1365a5173eee18e1f98b240cdc492e84a25f1ce7e0c9d1094eb29c41a22696a',
    'DerivedCoreProperties.txt': '39d35161f2954497f69e08bdb9e701493f476a3d30222de20028feda36c1dabd',
    'UnicodeData.txt': 'ff58e5823bd095166564a006e47d111130813dcf8bf234ef79fa51a870edb48f',
    'CompositionExclusions.txt': '89e83cf9cc8bef6c1f8bf77e42cf6f0341dfa42e66261f4dbe9b492e7a23c8ee',
    'PropList.txt': '53d614508e2a0b2305a8aa21cd60d993de9326cdf65993660dfcce4503548583',
}


def records(text):
    for line in text.splitlines():
        content = line.partition('#')[0].strip()
        if content:
            yield [item.strip() for item in content.split(';')]


def bounds(value):
    left, _, right = value.partition('..')
    return int(left, 16), int(right or left, 16)


def build(folder: Path) -> dict:
    texts = {}
    for name, expected in HASHES.items():
        data = (folder / name).read_bytes()
        if sha256(data).hexdigest() != expected:
            raise ValueError(f'{name}: SHA-256 does not match Unicode {VERSION}')
        texts[name] = data.decode('utf-8')

    classes, decomposition, lexical = {}, {}, []
    beginning = None
    for row in records(texts['UnicodeData.txt']):
        cp = int(row[0], 16)
        if row[3] != '0':
            classes[cp] = int(row[3])
        if row[5] and not row[5].startswith('<'):
            decomposition[cp] = [int(value, 16) for value in row[5].split()]
        if row[2][0] in 'LN':
            if row[1].endswith(', First>'):
                beginning = cp
                continue
            left, beginning = cp if beginning is None else beginning, None
            if lexical and lexical[-1][1] + 1 == left:
                lexical[-1][1] = cp
            else:
                lexical.append([left, cp])
    exclusions = {int(row[0], 16) for row in records(texts['CompositionExclusions.txt'])}
    composition = [
        [parts[0], parts[1], cp] for cp, parts in decomposition.items()
        if len(parts) == 2 and cp not in exclusions and parts[0] not in classes
    ]
    return {
        'version': VERSION,
        'gcb': sorted([*bounds(r[0]), r[1]] for r in records(texts['GraphemeBreakProperty.txt'])),
        'incb': sorted([*bounds(r[0]), r[2]] for r in records(texts['DerivedCoreProperties.txt']) if r[1] == 'InCB'),
        'emoji': sorted(bounds(r[0]) for r in records(texts['emoji-data.txt']) if r[1] == 'Extended_Pictographic'),
        'white': sorted(bounds(r[0]) for r in records(texts['PropList.txt']) if r[1] == 'White_Space'),
        'lexical': lexical,
        'ccc': list(classes.items()),
        'decompose': list(decomposition.items()),
        'compose': composition,
    }


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('-i', '--input-dir', type=Path, required=True)
    parser.add_argument('-o', '--output', type=Path, required=True)
    parser.add_argument('-v', '--verbose', action='store_true')
    parser.add_argument('-d', '--debug', action='store_true')
    args = parser.parse_args(argv)
    try:
        with diagnostics(args.verbose, args.debug), phase('Generate the Unicode data tables'):
            data = build(args.input_dir)
            args.output.write_text(json.dumps(data, separators=(',', ':')) + '\n', encoding='ascii')
    except (OSError, ValueError) as error:
        parser.exit(4, traceback.format_exc() if args.debug else f'{error}\n')
    if args.verbose or args.debug:
        print(f'Generated Unicode {VERSION} data at {args.output}', file=sys.stderr)
    return 0


if __name__ == '__main__':
    sys.exit(main())
