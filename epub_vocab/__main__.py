"""Command entry point for EPUB vocabulary preparation and reading."""

from __future__ import annotations

import argparse
from dataclasses import asdict
from pathlib import Path
import sys
import traceback
from uuid import uuid4

from . import __version__
from .annotations import validate_response
from .contracts import check_record
from .diagnostics import diagnostics, phase
from .epub import extract_book
from .output import output_path, protect_private_output
from .prepare import build_package
from .prepared_source import json_bytes
from .response_store import ResponseError, snapshot_response
from .source import EXTRACTION_VERSION, make_manifest


def _port(value: str) -> int:
    try:
        number = int(value)
        if 0 <= number <= 65535:
            return number
    except ValueError:
        pass
    raise argparse.ArgumentTypeError('port must be an integer between 0 and 65535')


def _parser():
    parser = argparse.ArgumentParser(prog='python -m epub_vocab', description=__doc__)

    def common(target, sub=False):
        default = argparse.SUPPRESS if sub else False
        target.add_argument('-V','--version',action='version',version=f'epub_vocab {__version__} ({EXTRACTION_VERSION})')
        target.add_argument('-v','--verbose',action='store_true',default=default,help='Show progress, active phases and timings on stderr.')
        target.add_argument('-d','--debug',action='store_true',default=default,help='Include verbose progress, technical details and tracebacks.')

    common(parser)
    commands = parser.add_subparsers(dest='command')
    prepare = commands.add_parser('prepare',help='Build a portable Codex task package.')
    prepare.add_argument('-b','--book',type=Path,required=True)
    prepare.add_argument('-s','--source-language')
    prepare.add_argument('-t','--base-language',required=True)
    prepare.add_argument('-o','--output',type=Path,required=True)
    prepare.add_argument('-f','--force',action='store_true')
    validate = commands.add_parser('validate',help='Validate a returned response against the EPUB.')
    validate.add_argument('-b','--book',type=Path,required=True)
    validation_input = validate.add_mutually_exclusive_group(required=True)
    validation_input.add_argument('-r','--response',type=Path)
    validation_input.add_argument('-i','--index',type=Path)
    validate.add_argument('-o','--output',type=Path)
    validate.add_argument('-H', '--response-fingerprint', action='store_true',
                          help='Include the validated response fingerprint in JSON.')
    ingest = commands.add_parser('ingest', help='Compile a complete response into a local index.')
    ingest.add_argument('-b','--book',type=Path,required=True)
    ingest.add_argument('-r','--response',type=Path,required=True)
    ingest.add_argument('-o','--output',type=Path,required=True)
    ingest.add_argument('-f','--force',action='store_true')
    promotion = commands.add_parser('promote-practice', help='Compile reviewed practice additions for an existing response.')
    promotion.add_argument('-b','--book',type=Path,required=True)
    promotion.add_argument('-r','--response',type=Path,required=True)
    promotion.add_argument('-m','--review',type=Path,required=True,help='JSON file with reviewed senses and practice intents.')
    promotion.add_argument('-o','--output',type=Path,required=True,help='New response ZIP.')
    preview = commands.add_parser('preview', help='Read a validated partial draft on localhost.')
    preview.add_argument('-b','--book',type=Path,required=True)
    preview.add_argument('-s','--source-dir',type=Path,required=True)
    preview.add_argument('-w','--work-dir',type=Path,required=True)
    preview.add_argument('-p','--port',type=_port,default=8765)
    serve = commands.add_parser('serve', help='Open an indexed EPUB and its local study progress.')
    serving = serve.add_mutually_exclusive_group(required=True)
    serving.add_argument('-b','--book',type=Path)
    serving.add_argument('-l','--library',type=Path,help='Discover prepared EPUBs and indexes in this folder.')
    serve.add_argument('-i','--index',type=Path)
    serve.add_argument('-u','--user-data',type=Path)
    serve.add_argument('-p','--port',type=_port,default=8765)
    serve.add_argument('-F','--full-verify',action='store_true',
                       help='Run full index verification when opening each book.')
    correction = commands.add_parser('reconcile', help='Review progress compatibility and optionally write a new copy.')
    correction.add_argument('-i','--index',type=Path,required=True)
    correction.add_argument('-n','--new-index',type=Path,required=True)
    correction.add_argument('-u','--user-data',type=Path,required=True)
    correction.add_argument('-m','--mapping',type=Path)
    correction.add_argument('-o','--output',type=Path)
    correction.add_argument('-a','--accept-learning-resets',action='store_true')
    for command in (prepare,validate,ingest,promotion,preview,serve,correction):
        common(command,sub=True)
    return parser


def main(argv: list[str] | None = None) -> int:
    parser = _parser()
    args = parser.parse_args(argv)
    if args.command is None:
        parser.print_help()
        return 0
    with diagnostics(args.verbose, args.debug):
        return _run(args, parser)


def _run(args, parser):
    try:
        if args.command == 'promote-practice':
            from .annotations import AnnotationError
            from .practice_promotion import promote_practice

            try:
                count = promote_practice(args.book, args.response, args.review, args.output)
            except AnnotationError as error:
                sys.stdout.buffer.write(json_bytes(error.report.to_dict()))
                raise
            sys.stdout.buffer.write(json_bytes({'response': str(args.output), 'practice_directions_added': count}))
            return 0
        if args.command == 'reconcile':
            from .reconcile import StaleReportError, compare_progress, reconcile

            if args.accept_learning_resets and args.output is None:
                parser.error('--accept-learning-resets requires --output')
            with phase('Compare progress against both index generations'):
                report = compare_progress(args.index, args.new_index, args.user_data, args.mapping)
            if not report.problems and args.output is not None:
                if report.requires_reset_acceptance and not args.accept_learning_resets:
                    sys.stdout.buffer.write(json_bytes(report.as_dict()))
                    raise ValueError('Review the learning resets before accepting them.')
                try:
                    with phase('Write and verify a reconciled progress copy'):
                        reconcile(report, args.output, accept_resets=args.accept_learning_resets)
                except StaleReportError as error:
                    sys.stdout.buffer.write(json_bytes(error.updated_report.as_dict()))
                    raise
            sys.stdout.buffer.write(json_bytes(report.as_dict()))
            return 3 if report.problems else 0
        if args.command == 'serve':
            if args.library is not None:
                if args.index is not None or args.user_data is not None:
                    parser.error('--library uses discovered indexes and each book’s default progress')
                from .library import serve_library

                serve_library(args.library, args.port, verbose=args.verbose or args.debug,
                              debug=args.debug, full_verify=args.full_verify)
                return 0
            if args.index is None:
                parser.error('--book requires --index')
            from .server import serve

            serve(args.book, args.index, args.user_data, args.port,
                  debug=args.debug, full_verify=args.full_verify)
            return 0
        if args.command == 'ingest':
            from .index import ingest

            with phase('Import a complete annotation response'):
                generation = asdict(ingest(args.book, args.response, args.output, force=args.force))
            if generation['retained'] is not None:
                generation['retained'] = str(generation['retained'])
            sys.stdout.buffer.write(json_bytes(generation))
            return 0
        if args.command != 'preview' and args.output:
            if args.output.resolve() == args.book.resolve():
                raise ValueError('Output must not replace the input book.')
            protect_private_output((args.book,), args.output)
        book = extract_book(args.book)
        if args.command == 'preview':
            from .preview import load_preview, serve_preview
            with phase('Load and validate the annotation draft'):
                reader = load_preview(book, args.source_dir, args.work_dir)
            serve_preview(args.book, reader, args.port, verbose=args.debug)
            return 0
        if args.command == 'prepare':
            source = args.source_language or (book.languages[0] if len(book.languages)==1 else None)
            if source is None:
                parser.error('specify --source-language when the EPUB metadata is missing or ambiguous')
            if args.output.suffix.lower() != '.zip':
                parser.error('preparation output must have a .zip extension')
            manifest = make_manifest(book,source,args.base_language,'l'+uuid4().hex)
            with phase('Write the Codex task package'):
                build_package(book,manifest,args.output,force=args.force)
            result = {'package':str(args.output),'source_language':manifest.source_language,
                      'base_language':manifest.base_language,'blocks':len(book.blocks),'chapters':len(book.chapters)}
            sys.stdout.buffer.write(json_bytes(result))
            return 0
        if args.index is not None:
            if args.response_fingerprint:
                parser.error('--response-fingerprint requires --response')
            from .index import open_index
            from .server import verification_cache_directory

            if args.output:
                if args.output.resolve() == args.index.resolve():
                    raise ValueError('Output must not replace the index')
                protect_private_output((args.index,), args.output)
            with phase('Validate the installed index'):
                with open_index(book, args.index, full_verify=True,
                                verification_cache=verification_cache_directory(args.book, args.index),
                                protected_paths=(args.book,) if args.output is None else
                                (args.book, args.output)) as reader:
                    data = {**asdict(reader.generation), 'complete': True}
            payload = json_bytes(data)
            sys.stdout.buffer.write(payload)
            if args.output:
                with output_path(args.output) as temporary:
                    temporary.write_bytes(payload)
            return 0
        if args.output is not None:
            protect_private_output((args.response,), args.output)
        with snapshot_response(args.response) as response:
            document = response.read_json('manifest.json')
            if problems := check_record('manifest',document):
                field, description = problems[0]
                raise ResponseError(f'manifest.json{field}: {description}')
            manifest = make_manifest(book,document['source_language'],document['base_language'],document['lineage'])
            report = validate_response(manifest,response)
            result = report.to_dict()
            if args.response_fingerprint:
                result['response_fingerprint'] = response.fingerprint
        payload = json_bytes(result)
        sys.stdout.buffer.write(payload)
        if args.output:
            with output_path(args.output) as temporary:
                temporary.write_bytes(payload)
        return 0 if report.complete else 3
    except ValueError as error:
        print(traceback.format_exc() if args.debug else str(error),file=sys.stderr)
        return 3
    except OSError as error:
        print(traceback.format_exc() if args.debug else str(error),file=sys.stderr)
        return 4


if __name__ == '__main__':
    raise SystemExit(main())
