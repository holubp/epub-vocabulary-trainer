"""Generate the standalone v1 record validator from its trusted JSON schemas."""

import argparse
from pathlib import Path
from pprint import pformat
import sys
import traceback

# Called as a script from an uninstalled source checkout.
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from epub_vocab.contracts import schemas
from epub_vocab.contracts.schema_engine import verify
from epub_vocab.diagnostics import diagnostics, phase


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    default = Path(__file__).resolve().parents[1] / 'epub_vocab/contracts/_generated_v1.py'
    parser.add_argument('-o', '--output', type=Path, default=default)
    parser.add_argument('-v', '--verbose', action='store_true')
    parser.add_argument('-d', '--debug', action='store_true')
    args = parser.parse_args(argv)
    try:
        with diagnostics(args.verbose, args.debug), phase('Generate the annotation schema checks'):
            rules = schemas()
            for schema in rules.values():
                verify(schema, root=True)
            args.output.write_text(
                '"""Generated from contracts/v1.json by tools/build_annotation_checks.py."""\n\n'
                + f'SCHEMAS = {pformat(rules, compact=True, width=108)}\n',
                encoding='utf-8',
            )
    except (OSError, ValueError) as error:
        parser.exit(4, traceback.format_exc() if args.debug else f'{error}\n')
    if args.verbose or args.debug:
        print(f'Generated {len(rules)} schemas at {args.output}', file=sys.stderr)
    return 0


if __name__ == '__main__':
    sys.exit(main())
