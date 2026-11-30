"""Serve one versioned EPUB index and its separately stored study progress."""

from contextlib import ExitStack, contextmanager
from pathlib import Path
import os
import re
import sys
from threading import RLock

from .correction_view import PassageCorrections
from .diagnostics import note, phase
from .epub import extract_book
from .index import open_index
from .output import private_input_root, protect_private_output
from .practice import PracticeManager
from .practice_records import _hash
from .reader_cards import ReaderCards, available, single_answer
from .preview import Preview, serve_preview
from .progress import Position, ProgressError, ProgressMismatch, ProgressStore


class IndexedView(Preview):
    """Render from the checked EPUB and query indexed annotations on demand."""

    def __init__(self, book, index, progress):
        self._bind_book(book, index.generation, ())
        self.index = index
        self.progress = progress
        self._reads = RLock()
        self.correction_view = PassageCorrections(self)
        self.reader_cards = ReaderCards(self)

    def _words(self, block_id):
        return self.index.surface_rows(block_id)

    def metadata(self):
        return {**super().metadata(), 'study_enabled': True, 'practice_enabled': True}

    def chapter(self, chapter_id):
        chapter = self.chapters[chapter_id]
        with self._reads:
            blocks = [self._block(span, offsets=True) for span in chapter.spans]
        return {'id': chapter.id, 'label': chapter.label, 'blocks': blocks}

    def _present_entry(self, kind, row, lemma, **fields):
        selection = self.progress.selection(kind, row['id'])
        related = row.get('related_phrase')
        if related:
            fields['related_phrase'] = self.index.entry('phrase', related)['lemma']
        result = {**self._definition(row, lemma), **fields, 'kind': kind,
                'state': selection.state, 'revision': selection.revision,
                  'trainable': row['eligibility'] == 'practice', 'reason': row['reason']}
        token = result.pop('occurrence_token', None)
        correction = result.get('correction')
        if correction is not None and correction['status'] == 'corrected':
            result['translation'] = correction['translation']
        personal = kind == 'sense' and available(row, fields.get('pos'))
        if selection.state == 'to_practise' and row['eligibility'] == 'lookup_only' and not personal:
            result['practice_unavailable'] = True
        if personal:
            choice = self.progress.reader_card(self.reader_cards.namespace, row['id'])
            in_passage = 'location' not in fields and 'occurrence_id' in fields
            if choice and selection.state == 'to_practise':
                result['needs_confirmation'] = self.reader_cards.active(
                    row['id'], choice, 'source_to_base') is None
            if choice and not result.get('needs_confirmation'):
                if not in_passage:
                    result['translation'] = choice[2]
                elif choice[0] == fields['occurrence_id']:
                    result['practice_answer'] = choice[2]
            if in_passage and (not correction or correction['status'] != 'flagged'):
                result['trainable'] = True
                result['choose_answer'] = not single_answer(result['translation'])
                result['practice_offer'] = self.reader_cards.offer(
                    token, correction['revision'] if correction else 0)
        return result

    def lookup(self, surface_id):
        with self._reads:
            surface = self.index.surface(surface_id)
            if surface['kind'] != 'lexical':
                raise KeyError(surface_id)
            lookup = self.index.lookup(surface_id)
            block = self.blocks[surface['block']]
            analyses = [
                self._present_entry(
                    'sense', row['sense'], row['lexeme']['lemma'], pos=row['lexeme']['pos'],
                    language=row['lexeme']['language'], features=row['component']['features'],
                    note=row['component']['note'], grammar=row['grammar'],
                    surfaces=list(row['component']['surface_roles']),
                    **self.correction_view.lookup_fields('sense', row['sense'], row['component']['id']),
                )
                for row in lookup['components']
            ]
            phrases = [
                self._present_entry('phrase', row, row['lemma'], surfaces=row['surfaces'],
                                    **self.correction_view.lookup_fields('phrase', row, row['occurrence_id']))
                for row in lookup['phrases']
            ]
            return self._present_lookup(block, surface_id, analyses, phrases)

    def vocabulary(self, chapter_id, *, corrected_only=False):
        scope = None if chapter_id == 'all' else chapter_id
        rows = []
        with self.progress.study_lock, self._reads:
            saved = [key for key, selection in self.progress.selection_snapshot().items()
                     if selection.state == 'to_practise']
            if corrected_only:
                corrections = self.progress.corrections.replacement_anchors(self.correction_view.source)
                saved = [key for key in saved if key in corrections]
            else:
                corrections = self.correction_view.snapshot()
            for entry in self.index.selected_vocabulary(scope, saved):
                kind = entry['kind']
                key = kind, entry['id']
                if corrected_only:
                    example = self.correction_view.corrected_example(kind, entry, scope, corrections[key])
                    if example is None:
                        continue
                    surface, edited = example
                else:
                    surface = self.index.surface(entry['surface'])
                    edited = {}
                    if key in corrections:
                        matches = self.index.lookup(surface['id'])
                        if kind == 'sense':
                            occurrence = next(row['component']['id'] for row in matches['components']
                                              if row['sense']['id'] == entry['id'])
                        else:
                            occurrence = next(row['occurrence_id'] for row in matches['phrases']
                                              if row['id'] == entry['id'])
                        edited = self.correction_view.lookup_fields(kind, entry, occurrence)
                owners = [owner for span, owner in self.chapter_owners.get(surface['block'], ())
                          if span.end > surface['start'] and span.start < surface['end']]
                destination = scope if scope in owners else next(iter(owners), None)
                location = {'chapter': destination, 'surface': surface['id']} if destination else None
                if kind == 'sense':
                    lexeme = self.index.lexeme(entry['lexeme'])
                    row = self._present_entry(kind, entry, lexeme['lemma'], language=lexeme['language'], pos=lexeme['pos'],
                                              article=lexeme['grammar']['article'], location=location, **edited)
                else:
                    row = self._present_entry(kind, entry, entry['lemma'],
                                              language=self.source.source_language, location=location, **edited)
                if corrected_only:
                    # A personal practice answer can belong to a different passage.
                    row['translation'] = edited['correction']['translation']
                if row['state'] == 'to_practise':
                    rows.append(row)
        return {'chapter': scope, 'entries': rows}

    def update_position(self, data):
        if not isinstance(data, dict) or set(data) != {'chapter', 'block', 'offset'}:
            raise ValueError('Invalid reading position')
        position = Position(**data)
        if type(position.offset) is not int or not isinstance(position.chapter, str) or not isinstance(position.block, str):
            raise ValueError('Invalid reading position')
        block = self.blocks[position.block]
        if position.offset not in block.grapheme_boundaries or not any(
            chapter == position.chapter and span.start <= position.offset <= span.end
            for span, chapter in self.chapter_owners.get(block.id, ())
        ):
            raise ValueError('Reading position is outside the chapter')
        self.progress.set_position(position)
        return position

    def update_selection(self, data):
        fields = {'kind', 'id', 'state', 'operation'}
        if (not isinstance(data, dict) or set(data) not in (fields, fields | {'occurrence', 'answer', 'offer', 'revision'})
                or not all(isinstance(value, str) for key, value in data.items() if key != 'revision')
                or ('revision' in data and type(data['revision']) is not int)):
            raise ValueError('Invalid selection')
        kind, identity, state = data['kind'], data['id'], data['state']
        with self.progress.study_lock, self._reads:
            entry = self.index.entry(kind, identity)
            card, digest = None, None
            if 'occurrence' in data:
                if kind != 'sense' or state != 'to_practise':
                    raise ValueError('Invalid personal practice selection')
                digest = _hash([data['occurrence'], data['answer'], data['offer'], data['revision']])
                replay = self.progress.replay_selection(kind, identity, state, data['operation'], digest)
                if replay:
                    return replay
                choice = self.reader_cards.choice(entry, data['occurrence'], data['answer'], data['offer'], data['revision'])
                card = (self.reader_cards.namespace, choice)
            elif state == 'to_practise' and entry['eligibility'] != 'practice':
                raise ValueError('Select a grammatical meaning and answer in the passage.')
            return self.progress.set_selection(kind, identity, state, data['operation'], card=card, digest=digest)


def _study_data_directory(private_root):
    if private_root is not None:
        root = private_root
    elif os.name == 'nt':
        root = Path(os.environ.get('LOCALAPPDATA') or Path.home() / 'AppData' / 'Local')
    else:
        root = Path(os.environ.get('XDG_DATA_HOME') or Path.home() / '.local' / 'share')
    return root / 'epub-vocabulary-trainer'


def _default_progress(namespace, private_root=None):
    directory = _study_data_directory(private_root)
    directory.mkdir(mode=0o700, parents=True, exist_ok=True)
    return directory / f'{namespace}.sqlite3'


def verification_cache_directory(book, index):
    """Choose local verification storage, respecting repository-private inputs."""
    private_root = private_input_root(book) or private_input_root(index)
    directory = _study_data_directory(private_root) / 'index-verification'
    try:
        protect_private_output((book, index), directory)
    except (OSError, ValueError):
        note('Local index verification storage is unavailable.')
        return None
    return directory


def _retained_progress_index(book, index, generation, progress):
    revision = progress.revision
    if not revision or not re.fullmatch(r'[0-9a-f]{64}', revision):
        return None
    base = index.resolve()
    candidate = base.with_name(f"{base.name.removesuffix('.' + generation.revision)}.{revision}")
    if candidate == base or not candidate.is_file():
        return None
    try:
        with open_index(book, candidate) as reader:
            entries, fingerprints = reader.study_contract()
            if (
                reader.generation.revision == revision
                and reader.generation.namespace == progress.namespace
                and entries == progress.entries and fingerprints == progress.fingerprints
            ):
                return candidate
    except (ValueError, OSError):
        # A missing, busy or invalid candidate is not evidence of a usable fallback.
        return None
    return None


def _progress_mismatch_message(error, source, index, generation, selected):
    message = (
        f'Progress compatibility check failed for {selected.resolve()}. {error}.\n'
        f'Progress index revision: {error.revision or "unrecorded"}.\n'
        f'Selected index revision: {generation.revision}.'
    )
    retained = _retained_progress_index(source, index, generation, error)
    if retained:
        return (f'{message}\nRetained compatible index: {retained}\n'
                'Serve that index with the same progress file, or preview reconciliation first.')
    return (f'{message}\nUse an index matching the progress revision, '
            'or select a separate progress file to start a new study.')


@contextmanager
def open_study(book: Path, index: Path, progress: Path | None = None, *,
               expected_revision=None, shared_progress=None, full_verify=False):
    """Hold a validated index, its progress file and the practice session together."""
    with ExitStack() as resources:
        with phase('Open book study'):
            source = extract_book(book)
            cache = verification_cache_directory(book, index)
            reader = resources.enter_context(open_index(
                source, index, verification_cache=cache, full_verify=full_verify,
                protected_paths=(book,) if progress is None else (book, progress),
            ))
            if expected_revision is not None and reader.generation.revision != expected_revision:
                raise ValueError('Index revision changed after library discovery')
            private_root = private_input_root(book) or private_input_root(index)
            selected = (progress if progress is not None else
                        _default_progress(reader.generation.namespace, private_root))
            if selected.resolve() in (index.resolve(), book.resolve()):
                raise ValueError('Progress must be separate from the EPUB and index')
            protect_private_output((book, index), selected)
            with phase('Read the study contract'):
                entries, fingerprints = reader.study_contract()
                note(f'{len(entries)} vocabulary entries and {len(fingerprints)} practice directions.')
            try:
                with phase('Open and verify study progress'):
                    if shared_progress is not None:
                        shared_progress.check_compatibility(reader.generation, entries, fingerprints)
                        state = shared_progress
                    else:
                        storage = ProgressStore.open(selected, reader.generation, entries, fingerprints)
                        state = resources.enter_context(storage)
                        print(f'Progress database: {selected.resolve()}', file=sys.stderr, flush=True)
            except ProgressMismatch as error:
                with phase('Check for an index compatible with the saved progress'):
                    message = _progress_mismatch_message(error, source, index, reader.generation, selected)
                raise ProgressError(message) from error
            with phase('Initialize reading and practice'):
                view = IndexedView(source, reader, state)
                practice = PracticeManager(view, state.practice)
        yield book, view, state, practice


def serve(book: Path, index: Path, progress: Path | None, port: int, *, debug=False, full_verify=False):
    """Open the selected generation, check progress and serve on localhost."""
    if not 0 <= port <= 65535:
        raise ValueError('Port must be between 0 and 65535')
    with open_study(book, index, progress, full_verify=full_verify) as (book_path, view, state, practice):
        serve_preview(book_path, view, port, verbose=debug, progress=state, practice=practice)
