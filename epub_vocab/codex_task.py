"""Inspect, assemble or validate the private output of a Codex annotation job."""

import argparse
from collections import defaultdict
from contextlib import contextmanager
from pathlib import Path
import shutil
import sys
from tempfile import TemporaryDirectory
import traceback
from zipfile import ZIP_DEFLATED, ZipFile

from . import __version__
from .annotations import Problems, validate_response
from .candidates import german_candidates
from .contracts import check_record
from .diagnostics import diagnostics, note, phase
from .output import output_path, protect_private_output
from .practice_records import assemble_practice
from .prepared_source import json_bytes, load_prepared_source
from .record_store import indexed_records
from .response_store import (
    RESPONSE_FILES, STREAMS, ResponseError, _scratch_parent, decode_json, file_rows,
    snapshot_directory, snapshot_response,
)

DRAFT_FILES = tuple(sorted((
    'profiles.json','provenance.json','candidate-blocks.jsonl','practice-intents.jsonl',
    *(stream+'.jsonl' for stream in STREAMS if stream != 'practice'),
)))


def _bound_rows(path, fixture_stream):
    for line, row in file_rows(path):
        problems = check_record(fixture_stream, row)
        if problems:
            field, reason = problems[0]
            raise ResponseError(f'{path.name}:{line}{field}: {reason}')
        yield row


def _selections(source, snapshot):
    known = {block.id: block for block in source.blocks}
    use_suggestions = set()
    for select in _bound_rows(snapshot/'candidate-blocks.jsonl','reviewed-blocks'):
        block = known.get(select['block'])
        if block is None or not block.text or (block.language or source.source_language).split('-')[0] != 'de':
            raise ResponseError('Prepared candidates can be selected only for a known German text paragraph.')
        if block.id in use_suggestions:
            raise ResponseError('Duplicate prepared candidate selection for one paragraph.')
        use_suggestions.add(block.id)
    return use_suggestions


@phase('Check editable draft coverage')
def status(source, snapshot):
    """Report unfinished lookup and phrase review in source order."""
    chosen = _selections(source, snapshot)
    ranges = defaultdict(list)
    lexical = defaultdict(set)
    for entry in _bound_rows(snapshot/'surfaces.jsonl','surfaces'):
        if entry['block'] in chosen:
            raise ResponseError('A paragraph uses prepared candidates and custom ranges simultaneously.')
        ranges[entry['block']].append((int(entry['start']),int(entry['end'])))
        if entry['kind'] == 'lexical':
            lexical[entry['block']].add(entry['id'])
    senses = {row['id']:row['lexeme'] for row in _bound_rows(snapshot/'senses.jsonl','senses')}
    lexemes = {row['id']:row['grammar'] for row in _bound_rows(snapshot/'lexemes.jsonl','lexemes')}
    grammar = {row['id'] for row in _bound_rows(snapshot/'grammar.jsonl','grammar')}
    roles = {}
    for row in _bound_rows(snapshot/'components.jsonl','components'):
        lexeme = row['lexeme']
        if senses.get(row['sense']) == lexeme and lexemes.get(lexeme) in grammar:
            roles[row['id']] = set(row['surface_roles'])
    linked = set()
    for row in _bound_rows(snapshot/'groups.jsonl','groups'):
        if all(key in roles for key in row['components']):
            surfaces = set(row['surfaces'])
            if set().union(*(roles[key] for key in row['components'])) == surfaces:
                linked.update(surfaces)
    reviewed = {row['block'] for row in _bound_rows(snapshot/'reviewed-blocks.jsonl','reviewed-blocks')}
    pending = []
    for block in source.blocks:
        if not block.text:
            continue
        if block.id not in reviewed:
            pending.append(block.id)
            continue
        if block.id in chosen:
            lexical[block.id].update(row['id'] for row in german_candidates(block)
                                     if row['kind'] == 'lexical')
        end = 0
        for left,right in sorted(ranges.get(block.id, [])):
            if left != end or left >= right:
                end = -1
                break
            end = right
        if (block.id not in chosen and end != len(block.text)) or not lexical[block.id] <= linked:
            pending.append(block.id)
    return {'pending_blocks':pending, 'total_text_blocks':sum(bool(block.text) for block in source.blocks)}


def _write_manifest(target, source, provenance, counts):
    document = {'version':'epub-vocab-response-1',**source.binding,'counts':counts,'provenance':provenance}
    (target/'manifest.json').write_bytes(json_bytes(document))


@contextmanager
def assemble(source, draft, work_dir):
    """Compile one immutable draft snapshot, with the final response available for validation."""
    chosen = _selections(source, draft)
    with TemporaryDirectory(prefix='.epub-vocab-assembly-', dir=_scratch_parent(work_dir/'draft')) as scratch:
        target = Path(scratch)
        for stream in STREAMS:
            if stream != 'practice':
                shutil.copyfile(draft/(stream+'.jsonl'),target/(stream+'.jsonl'))
        shutil.copyfile(draft/'profiles.json',target/'profiles.json')
        with (target/'surfaces.jsonl').open('ab') as surfaces:
            for manual in _bound_rows(draft/'surfaces.jsonl', 'surfaces'):
                if manual['block'] in chosen:
                    raise ResponseError('A paragraph uses prepared candidates and custom ranges simultaneously.')
            for block in source.blocks:
                if block.id in chosen:
                    for record in german_candidates(block):
                        surfaces.write(json_bytes(record))
        derived = target/'practice.jsonl'
        derived.touch()
        with (draft/'provenance.json').open('rb') as stream:
            data = stream.read(4097)
        if len(data) > 4096:
            raise ResponseError('provenance.json exceeds the byte limit')
        provenance = decode_json(data,'provenance.json')
        # Supply the manifest member for the intermediate snapshot. The
        # schema-checked record pass below provides the authoritative counts.
        _write_manifest(target,source,provenance,dict.fromkeys(STREAMS, 0))
        with snapshot_response(target) as snapshot:
            problems = Problems()
            with indexed_records(snapshot,problems) as (store,counts):
                if problems.count:
                    issue = problems.issues[0]
                    raise ResponseError(f'{issue.location}: {issue.message}')
                if check_record('manifest', snapshot.read_json('manifest.json')):
                    raise ResponseError('Draft provenance has invalid fields.')
                intents = (row for _, row in file_rows(draft/'practice-intents.jsonl'))
                with derived.open('wb') as stream:
                    for count, practice in enumerate(assemble_practice(source,store,intents), 1):
                        stream.write(json_bytes(practice))
                        counts['practice'] = count
        _write_manifest(target,source,provenance,counts)
        # Export exactly the bytes that passed validation. The original draft
        # directory is still editable independently of this scratch snapshot.
        with snapshot_response(target) as validated:
            yield validated


def _parse(argv, package_root):
    parser = argparse.ArgumentParser(description=__doc__)
    def common(p, sub=False):
        default = argparse.SUPPRESS if sub else False
        p.add_argument('-V','--version',action='version',version=f'epub-vocab task {__version__}')
        p.add_argument('-v','--verbose',action='store_true',default=default,help='Show progress and timings on stderr.')
        p.add_argument('-d','--debug',action='store_true',default=default,help='Include verbose progress and technical diagnostics.')
    common(parser)
    commands = parser.add_subparsers(dest='command',required=True)
    for command in ('status','next','assemble','validate'):
        current = commands.add_parser(command)
        common(current, sub=True)
        current.add_argument('-s','--source-dir',type=Path,default=package_root/'source')
        if command=='validate':
            current.add_argument('-r','--response',type=Path,required=True)
            current.add_argument('-o','--output',type=Path)
        else:
            current.add_argument('-w','--work-dir',type=Path,required=True)
        if command=='assemble':
            current.add_argument('-o','--output',type=Path,required=True)
            current.add_argument('-f','--force',action='store_true')
        if command=='next':
            current.add_argument('-k','--block-limit',type=int,default=5)
            current.add_argument('-c','--codepoint-limit',type=int,default=16000)
    args = parser.parse_args(argv)
    if args.command=='next' and (not 1 <= args.block_limit <= 32 or not 1 <= args.codepoint_limit <= 100000):
        parser.error('next requires a paragraph limit of 1–32 and a code-point limit of 1–100000')
    return args


def _print(value):
    # Work on native consoles with a legacy default encoding as well.
    sys.stdout.buffer.write(json_bytes(value))


def _report(report, output=None):
    _print(report.to_dict())
    if output:
        with output_path(output) as temporary:
            temporary.write_bytes(json_bytes(report.to_dict()))


def _next(source, progress, count, length):
    pending = set(progress['pending_blocks'])
    records = []
    for index,block in enumerate(source.blocks):
        if block.id not in pending:
            continue
        if len(block.text) > length:
            if records:
                break
            raise ResponseError(f'{block.id} exceeds the context limit. Read its frozen source record directly.')
        item = {'id':block.id, 'document':block.document, 'text':block.text}
        if (block.language or source.source_language).split('-')[0]=='de':
            item['words'] = [
                [candidate['id'], block.text[candidate['start']:candidate['end']]]
                for candidate in german_candidates(block) if candidate['kind'] == 'lexical'
            ]
        else:
            item['grapheme_boundaries'] = block.grapheme_boundaries
        earlier = source.blocks[index-1] if index else None
        later = source.blocks[index+1] if index+1 < len(source.blocks) else None
        item['preceding'] = earlier.text[-250:] if earlier and earlier.document==block.document else ''
        item['following'] = later.text[:250] if later and later.document==block.document else ''
        records.append(item)
        count -= 1
        length -= len(block.text)
        if count == 0:
            break
    return {'blocks':records,'pending_count':len(pending)}


def main(argv=None, *, package_root=None):
    args = _parse(argv, Path(package_root or Path.cwd()))
    with diagnostics(args.verbose, args.debug):
        return _run(args)


def _run(args):
    try:
        with phase('Load and verify the prepared source'):
            source = load_prepared_source(args.source_dir)
            note(f'Task has {len(source.blocks)} source blocks.')
        if args.command == 'assemble' or (args.command == 'validate' and args.output is not None):
            inputs = (args.source_dir, args.work_dir if args.command=='assemble' else args.response)
            protect_private_output(inputs, args.output)
        if args.command=='validate':
            with snapshot_response(args.response) as response:
                report=validate_response(source,response)
            _report(report,args.output)
            return 0 if report.complete else 3
        with snapshot_directory(args.work_dir,DRAFT_FILES) as draft:
            progress = status(source,draft)
            if args.command=='status':
                _print(progress)
                return 0
            if args.command=='next':
                _print(_next(source,progress,args.block_limit,args.codepoint_limit))
                return 0
            if progress['pending_blocks']:
                _print(progress)
                return 3
            result_path = args.output.resolve()
            if result_path.suffix.lower() != '.zip' or result_path.is_relative_to(args.work_dir.resolve()):
                raise ResponseError('Export a ZIP to a separate path outside the working directory.')
            with phase('Assemble the complete response'), assemble(source,draft,args.work_dir) as outcome:
                report = validate_response(source,outcome)
                if report.complete:
                    with phase('Publish the portable response ZIP'), output_path(args.output,force=args.force) as temporary:
                        with ZipFile(temporary,'w',ZIP_DEFLATED) as archive:
                            for name in RESPONSE_FILES:
                                archive.write(outcome.directory/name,name)
                _report(report)
                return 0 if report.complete else 3
    except ValueError as error:
        print(traceback.format_exc() if args.debug else str(error),file=sys.stderr)
        return 3
    except OSError as error:
        print(traceback.format_exc() if args.debug else str(error),file=sys.stderr)
        return 4
