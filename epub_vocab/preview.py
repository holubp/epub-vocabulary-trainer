"""Read-only browser view of a structurally validated annotation draft."""

from bisect import bisect_right
from collections import defaultdict
from contextlib import contextmanager
from dataclasses import asdict
from functools import wraps
from hashlib import sha256
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from importlib.resources import files
from itertools import accumulate
from pathlib import Path
import sys
from time import monotonic
from traceback import extract_tb
from urllib.parse import parse_qs, unquote

from .annotations import validate_response
from .archive import BookError, read_members
from .codex_task import DRAFT_FILES, assemble
from .corrections import CorrectionConflict, CorrectionError
from .diagnostics import DiagnosticLog, bind, current_log, note, phase
from .markup import RASTER_BYTES
from .prepared_source import json_bytes, load_prepared_source, prepare_source
from .response_store import ResponseError, decode_json, snapshot_directory
from .source import make_manifest


_ASSETS = {
    '/': ('index.html', 'text/html; charset=utf-8'),
    '/reader.css': ('reader.css', 'text/css; charset=utf-8'),
    '/reader.js': ('reader.js', 'text/javascript; charset=utf-8'),
    '/practice.js': ('practice.js', 'text/javascript; charset=utf-8'),
    '/overview.js': ('overview.js', 'text/javascript; charset=utf-8'),
}
_POLICY = (
    "default-src 'none'; script-src 'self'; style-src 'self'; "
    "connect-src 'self'; img-src 'self'; base-uri 'none'; "
    "form-action 'none'; frame-ancestors 'none'"
)


class Preview:
    """Keep verified source and annotation rows in one immutable session."""

    def __init__(self, book, source, response, pending):
        self._bind_book(book, source, pending)
        self.surfaces = defaultdict(list)
        for _, row in response.rows('surfaces'):
            if row['kind'] == 'lexical' and row['block'] not in self.pending:
                self.surfaces[row['block']].append(row)
        for rows in self.surfaces.values():
            rows.sort(key=lambda row: row['start'])
        self.surface_order = {
            word['id']: (index, word['start'])
            for index, block in enumerate(book.blocks)
            for word in self.surfaces.get(block.id, ())
        }
        self.analyses = defaultdict(list)
        records = {
            stream: {row['id']: row for _, row in response.rows(stream)}
            for stream in ('lexemes', 'grammar', 'senses', 'phrases')
        }
        for _, row in response.rows('components'):
            lexeme = records['lexemes'][row['lexeme']]
            sense = records['senses'][row['sense']]
            analysis = {
                **self._definition(sense, lexeme['lemma']),
                'pos': lexeme['pos'], 'language': lexeme['language'],
                'features': row['features'], 'note': row['note'],
                'grammar': records['grammar'][lexeme['grammar']],
                'surfaces': sorted(
                    row['surface_roles'],
                    key=lambda key: self.surface_order.get(key, (len(self.blocks), 0)),
                ),
            }
            for surface in analysis['surfaces']:
                self.analyses[surface].append(analysis)
        self.phrase_uses = defaultdict(list)
        for _, row in response.rows('phrase-uses'):
            phrase = records['phrases'][row['phrase']]
            definition = {**self._definition(phrase, phrase['lemma']), 'surfaces': row['surfaces']}
            for surface in row['surfaces']:
                self.phrase_uses[surface].append(definition)

    def _bind_book(self, book, source, pending):
        self.book = book
        self.source = source
        self.pending = frozenset(pending)
        self.blocks = {block.id: block for block in book.blocks}
        self.resources = {resource.id: resource for resource in book.resources}
        self.chapters = {chapter.id: chapter for chapter in book.chapters}
        self.chapter_owners = defaultdict(list)
        for chapter in self.chapters.values():
            for span in chapter.spans:
                self.chapter_owners[span.block_id].append((span, chapter.id))
        self.link_targets, self.anchor_offsets = self._book_links()
        self.note_spans = defaultdict(list)
        for note in book.study_links:
            for chapter in note.chapter_ids:
                self.note_spans[chapter].extend(note.spans)

    def _words(self, block_id):
        return self.surfaces.get(block_id, ())

    def _book_links(self):
        anchors = {(anchor.path, anchor.fragment): anchor.target for anchor in self.book.anchors}
        links = {run.link for block in self.book.blocks for run in block.runs
                 if run.link and not run.link.external_url}
        targets, offsets = {}, defaultdict(set)
        for link in links:
            location = anchors.get((link.path, link.fragment))
            if location is None:
                continue
            block, offset = location.block_id, location.offset
            ranges = self.chapter_owners.get(block, ())
            owner = next((chapter for span, chapter in ranges if span.start <= offset < span.end), None)
            if owner is None:
                owner = next((chapter for span, chapter in ranges if span.end == offset), None)
            if owner is not None:
                targets[link] = {'chapter': owner, 'block': block, 'offset': offset, 'noteref': link.noteref}
                offsets[block].add(offset)
        return targets, offsets

    @staticmethod
    def _definition(row, lemma):
        return {'id': row['id'], 'lemma': lemma, 'translation': row['translation'], 'gloss': row['gloss']}

    def metadata(self):
        summaries = []
        for chapter in self.chapters.values():
            ids = {span.block_id for span in chapter.spans if span.start < span.end}
            reviewed = len(ids - self.pending)
            status = 'complete'
            if ids and reviewed < len(ids):
                status = 'partial' if reviewed else 'pending'
            summaries.append({'id': chapter.id, 'label': chapter.label, 'status': status})
        return {'title': self.book.title, 'source_language': self.source.source_language,
                'base_language': self.source.base_language, 'chapters': summaries,
                'position_scope': self.source.source_sha256}

    def chapter(self, chapter_id):
        chapter = self.chapters[chapter_id]
        blocks = [self._block(span) for span in chapter.spans]
        return {'id': chapter.id, 'label': chapter.label, 'blocks': blocks}

    def vocabulary(self, chapter_id):
        if chapter_id == 'all':
            words = (word for block in self.book.blocks for word in self.surfaces.get(block.id, ()))
            chapter_id = None
        else:
            chapter = self.chapters[chapter_id]
            words = (
                word
                for span in (*chapter.spans, *self.note_spans.get(chapter_id, ()))
                if span.start < span.end
                for word in self.surfaces.get(span.block_id, ())
                if word['end'] > span.start and word['start'] < span.end
            )
        entries = {}
        for word in words:
            surface = word['id']
            owners = [owner for span, owner in self.chapter_owners.get(word['block'], ())
                      if span.end > word['start'] and span.start < word['end']]
            destination = chapter_id if chapter_id in owners else next(iter(owners), None)
            for kind, hits in (('sense', self.analyses.get(surface, ())),
                               ('phrase', self.phrase_uses.get(surface, ()))):
                for hit in hits:
                    key = kind, hit['id']
                    if key in entries:
                        continue
                    entries[key] = {
                        'kind': kind, 'id': hit['id'], 'lemma': hit['lemma'],
                        'translation': hit['translation'], 'gloss': hit['gloss'],
                        'article': hit.get('grammar', {}).get('article'),
                        'language': hit.get('language', self.source.source_language),
                        'location': {'chapter': destination, 'surface': surface} if destination else None,
                    }
        return {'chapter': chapter_id, 'entries': list(entries.values())}

    def lookup(self, surface_id):
        block_index, _ = self.surface_order[surface_id]
        block = self.book.blocks[block_index]
        analyses = self.analyses.get(surface_id, [])
        phrases = self.phrase_uses.get(surface_id, [])
        return self._present_lookup(block, surface_id, analyses, phrases)

    def _present_lookup(self, block, surface_id, analyses, phrases):
        related = {surface_id}
        for entry in (*analyses, *phrases):
            related.update(entry['surfaces'])
        display = block.display_text
        segments, cursor = [], 0
        form = ''
        for word in self._words(block.id):
            if word['id'] not in related:
                continue
            start, end = block.display_range(word['start'], word['end'])
            if cursor < start:
                segments.append({'text': display[cursor:start], 'surface': None})
            text = display[start:end]
            segments.append({'text': text, 'surface': word['id']})
            if word['id'] == surface_id:
                form = text
            cursor = end
        if cursor < len(display):
            segments.append({'text': display[cursor:], 'surface': None})
        return {'form': form, 'analyses': analyses, 'phrases': phrases,
                'context': {'language': block.language, 'direction': block.direction, 'segments': segments}}

    def _block(self, span, *, offsets=False):
        block = self.blocks[span.block_id]
        common = {'id': block.id, 'kind': block.kind, 'language': block.language,
                  'direction': block.direction, 'pending': block.id in self.pending,
                  'ancestors': [{'id': frame.id, 'kind': frame.kind, 'attrs': frame.attrs}
                                for frame in block.ancestors]}
        if offsets:
            common.update(start=span.start, end=span.end, boundaries=block.grapheme_boundaries)
        if block.image:
            return {**common, 'image': {'id': block.image.resource_id, 'alt': block.image.alt}}
        if span.start == span.end and block.text:
            return {**common, 'segments': []}
        start, end = block.display_range(span.start, span.end)
        if span.start == 0:
            start = 0
        if span.end == len(block.text):
            end = len(block.display_text)
        runs = [run for run in block.runs if run.text]
        endpoints = list(accumulate((len(run.text) for run in runs), initial=0))

        anchors = {}
        for offset in self.anchor_offsets.get(block.id, ()):
            if span.start <= offset <= span.end:
                display, _ = block.display_range(offset, offset)
                anchors[display] = offset
        anchor_starts = sorted(anchors)

        def pieces(left, right):
            result = []
            index = bisect_right(endpoints, left) - 1
            while left < right:
                stop = min(right, endpoints[index + 1])
                run = runs[index]
                following = bisect_right(anchor_starts, left)
                if following < len(anchor_starts):
                    stop = min(stop, anchor_starts[following])
                piece = {'text': run.text[left - endpoints[index]:stop - endpoints[index]],
                         'marks': run.marks}
                if run.language != block.language:
                    piece['language'] = run.language
                if run.direction != block.direction:
                    piece['direction'] = run.direction
                if left in anchors:
                    piece['anchor'] = anchors[left]
                if run.link in self.link_targets:
                    piece['link'] = self.link_targets[run.link]
                elif run.link and run.link.external_url:
                    piece['link'] = {'external_url': run.link.external_url}
                result.append(piece)
                left = stop
                if left == endpoints[index + 1]:
                    index += 1
            return result

        segments = []
        cursor = start
        for word in self._words(block.id):
            left, right = max(span.start, word['start']), min(span.end, word['end'])
            if left >= right:
                continue
            canonical = left
            left, right = block.display_range(left, right)
            if cursor < left:
                segments.append({'surface': None, 'runs': pieces(cursor, left)})
            segment = {'surface': word['id'], 'runs': pieces(left, right)}
            if offsets:
                segment['offset'] = canonical
            segments.append(segment)
            cursor = right
        if cursor < end:
            segments.append({'surface': None, 'runs': pieces(cursor, end)})
        if end in anchors:
            segments.append({'surface': None, 'runs': [
                {'text': '', 'marks': (), 'anchor': anchors[end]},
            ]})
        return {**common, 'segments': segments}


def load_preview(book, source_dir: Path, work_dir: Path) -> Preview:
    """Verify the EPUB, preparation and one stable draft snapshot together."""
    source = load_prepared_source(source_dir)
    manifest = make_manifest(book, source.source_language, source.base_language, source.lineage)
    if prepare_source(manifest).binding != source.binding:
        raise ValueError('The prepared source does not match the EPUB.')
    with snapshot_directory(work_dir, DRAFT_FILES) as draft, assemble(source, draft, work_dir) as response:
        report = validate_response(source, response)
        if report.error_count:
            first = report.errors[0]
            raise ResponseError(f'{first.location}: {first.message}')
        return Preview(book, source, response, report.pending_blocks)


def serve_preview(book_path: Path, preview: Preview, port: int, *, verbose=False,
                  progress=None, practice=None, library=None) -> None:
    """Serve only the preview assets and checked data on the IPv4 loopback."""
    assets = {
        route: (files('epub_vocab').joinpath('web', name).read_bytes(), mime)
        for route, (name, mime) in _ASSETS.items()
    }

    resources = files('epub_vocab').joinpath('web')
    overview = (resources.joinpath('overview.html').read_bytes(), 'text/html; charset=utf-8')
    if library is not None:
        library_page = (resources.joinpath('library.html').read_bytes(), 'text/html; charset=utf-8')
        assets['/library.js'] = (resources.joinpath('library.js').read_bytes(), 'text/javascript; charset=utf-8')

    log = current_log() or (DiagnosticLog(debug=True) if verbose else None)

    def request_kind(target):
        path = target.partition('?')[0]
        if path.startswith('/books/'):
            path = '/' + path.split('/', 3)[-1] if path.count('/') >= 3 else ''
        if path == '/':
            return 'page'
        if path in assets:
            return 'asset'
        for prefix, label in (
            ('/api/book', 'book info'), ('/api/library', 'library listing'),
            ('/api/chapters/', 'chapter'), ('/api/lookup/', 'word lookup'),
            ('/api/vocabulary/', 'vocabulary'), ('/api/images/', 'image'),
            ('/api/practice/', 'practice'), ('/api/correction', 'correction'),
            ('/api/position', 'reading position'), ('/api/selection', 'study selection'),
        ):
            if (prefix.endswith('/') and path.startswith(prefix)) or (
                    not prefix.endswith('/') and (path == prefix or path.startswith(prefix + '-occurrences/'))):
                return label
        return 'unknown route'

    def report_request(handler):
        @wraps(handler)
        def wrapped(self):
            if log is None:
                return handler(self)
            target = request_kind(self.path)
            scope = f'HTTP {self.command} #{log.request_id()} {target}'
            self.response_status = None
            started = monotonic()
            with bind(log, scope):
                note('Request started.', detail=True)
                try:
                    return handler(self)
                finally:
                    status = self.response_status or 'no response'
                    note(f'Request ended with {status} in {monotonic() - started:.2f}s.', detail=True)
        return wrapped

    class Handler(BaseHTTPRequestHandler):
        def setup(self):
            self.request.settimeout(10)
            super().setup()

        def log_message(self, format, *args):
            # BaseHTTPRequestHandler's default line includes the raw request target.
            pass

        def _reply(self, status, payload, mime='application/json; charset=utf-8'):
            self.response_status = status
            self.send_response(status)
            self.send_header('Content-Type', mime)
            self.send_header('Content-Length', str(len(payload)))
            self.send_header('Content-Security-Policy', _POLICY)
            self.send_header('X-Content-Type-Options', 'nosniff')
            self.send_header('Cross-Origin-Resource-Policy', 'same-origin')
            self.send_header('Referrer-Policy', 'no-referrer')
            self.send_header('Cache-Control', 'no-store')
            self.end_headers()
            if self.command != 'HEAD':
                self.wfile.write(payload)

        def _trusted(self):
            hosts = [f'{name}:{self.server.server_port}' for name in ('127.0.0.1', 'localhost')]
            if self.server.server_port == 80:
                hosts.extend(('127.0.0.1', 'localhost'))
            host = self.headers.get_all('Host', [])
            origin = self.headers.get_all('Origin', [])
            return (len(host) == 1 and host[0] in hosts
                    and origin in ([], [f'http://{host[0]}']))

        @contextmanager
        def _book(self):
            if library is None:
                yield self.path, (book_path, preview, progress, practice)
                return
            prefix, separator, route = self.path.removeprefix('/books/').partition('/')
            if not self.path.startswith('/books/') or not separator:
                raise KeyError(self.path)
            with library.use(prefix) as study:
                yield '/' + route, study

        @report_request
        def do_GET(self):
            if not self._trusted():
                self._reply(403, json_bytes({'error': 'Use this server’s local address.'}))
                return
            if self.path != '/' and self.path in assets:
                self._reply(200, *assets[self.path])
                return
            if library is not None:
                if self.path == '/':
                    self._reply(200, *library_page)
                    return
                if self.path == '/api/library':
                    self._reply(200, json_bytes(library.listing()))
                    return
            try:
                with self._book() as (route, (epub, view, state, _)):
                    self._get_book(route, epub, view, state)
            except CorrectionError as error:
                self._reply(400, json_bytes({'error': str(error)}))
            except (KeyError, UnicodeError):
                self._reply(404, json_bytes({'error': 'Page or entry unavailable.'}))
            except (OSError, ValueError):
                self._reply(409, json_bytes({'error': 'The book or its study data is unavailable.'}))

        def _get_book(self, route, epub, view, state):
            path, _, query = route.partition('?')
            if path == '/':
                if not query:
                    self._reply(200, *(overview if state is not None else assets['/']))
                    return
                bookmarked = query.startswith('chapter=') and query[len('chapter='):] in view.chapters
                if bookmarked or (state is not None and query in ('read=1', 'practice=all', 'vocabulary=all')):
                    self._reply(200, *assets['/'])
                    return
            parent, _, identifier = route.rpartition('/')
            identifier = unquote(identifier, errors='strict')
            if route == '/api/book':
                data = view.metadata()
            elif route == '/api/position' and state is not None:
                position = state.position()
                data = asdict(position) if position is not None else None
            elif path.startswith('/api/correction-occurrences/') and state is not None:
                parts = path.split('/')
                if len(parts) != 5:
                    raise KeyError(path)
                kind, identity = (unquote(part, errors='strict') for part in parts[-2:])
                try:
                    options = parse_qs(query, keep_blank_values=True, strict_parsing=True, max_num_fields=3)
                    if (options.keys() - {'chapter', 'occurrence', 'offset'}
                            or any(len(items) != 1 or not items[0] or len(items[0]) > 256
                                   for items in options.values())):
                        raise ValueError
                    offset = int(options.get('offset', ['0'])[0])
                    if not 0 <= offset <= 10_000_000:
                        raise ValueError
                except ValueError as error:
                    raise CorrectionError('Invalid occurrence list request.') from error
                data = view.correction_view.list(kind, identity, options.get('chapter', [None])[0],
                                                options.get('occurrence', [None])[0], offset)
            elif parent == '/api/chapters':
                with phase('Render the chapter', detail=True):
                    data = view.chapter(identifier)
            elif parent == '/api/lookup':
                data = view.lookup(identifier)
            elif path.rpartition('/')[0] == '/api/vocabulary':
                scope = unquote(path.rpartition('/')[2], errors='strict')
                with phase('Load the vocabulary list', detail=True):
                    if not query:
                        data = view.vocabulary(scope)
                    elif query == 'corrected=1' and state is not None:
                        data = view.vocabulary(scope, corrected_only=True)
                    else:
                        raise CorrectionError('Invalid vocabulary filter.')
            elif parent == '/api/images':
                resource = view.resources[identifier]
                with read_members(epub) as members:
                    image = members.read(resource.path, max_bytes=RASTER_BYTES)
                if sha256(image).hexdigest() != resource.sha256:
                    raise BookError('The image changed.')
                self._reply(200, image, resource.media_type)
                return
            else:
                raise KeyError(route)
            self._reply(200, json_bytes(data))

        do_HEAD = do_GET

        def _mutate(self, route, handlers):
            handler = handlers.get(route)
            if handler is None:
                self._reply(404, json_bytes({'error': 'Unknown study action.'}))
                return
            try:
                lengths = self.headers.get_all('Content-Length', [])
                if (self.headers.get_content_type() != 'application/json'
                        or self.headers.get_all('Transfer-Encoding') or len(lengths) != 1):
                    raise ValueError('Expected a JSON request with a content length')
                length = int(lengths[0])
                if not 0 < length <= 4096:
                    raise ValueError('Request is outside the allowed size')
                raw = self.rfile.read(length)
                if len(raw) != length:
                    raise ValueError('Incomplete request')
                data = decode_json(raw, 'request')
                result = handler(data)
            except CorrectionConflict as error:
                self._reply(409, json_bytes({'error': str(error)}))
            except CorrectionError as error:
                self._reply(400, json_bytes({'error': str(error)}))
            except (KeyError, TypeError, ValueError):
                self._reply(400, json_bytes({'error': 'Invalid study request.'}))
            else:
                self._reply(200, json_bytes(result))

        def _study_action(self, *, practice_action=False):
            if library is None and progress is None:
                self._read_only()
                return
            if not self._trusted() or not self.headers.get_all('Origin'):
                self._reply(403, json_bytes({'error': 'Use this server’s own browser page.'}))
                return
            try:
                with self._book() as (route, (_, view, state, manager)):
                    if practice_action:
                        if manager is None:
                            self._read_only()
                            return
                        handlers = {
                            '/api/practice/session': manager.start,
                            '/api/practice/next': manager.next,
                            '/api/practice/submit': manager.submit,
                        }
                    else:
                        if state is None:
                            self._read_only()
                            return
                        handlers = {
                            '/api/correction': view.correction_view.save,
                            '/api/selection': lambda data: asdict(view.update_selection(data)),
                            '/api/position': lambda data: asdict(view.update_position(data)),
                        }
                    self._mutate(route, handlers)
            except KeyError:
                self._reply(404, json_bytes({'error': 'Unknown study action.'}))
            except (OSError, ValueError):
                self._reply(409, json_bytes({'error': 'The book or its study data is unavailable.'}))

        @report_request
        def do_PUT(self):
            self._study_action()

        @report_request
        def do_POST(self):
            self._study_action(practice_action=True)

        def _read_only(self):
            self._reply(405, json_bytes({'error': 'Method unavailable.'}))

        do_PATCH = do_DELETE = do_OPTIONS = _read_only

    class LocalServer(ThreadingHTTPServer):
        # Let in-flight transactions finish before the index and progress close.
        daemon_threads = False

        def handle_error(self, request, address):
            if log is None:
                return super().handle_error(request, address)
            error = sys.exception()
            frame = extract_tb(error.__traceback__)[-1]
            location = f'{Path(frame.filename).name}:{frame.lineno} in {frame.name}'
            log.write('HTTP', f'Request handler failed ({type(error).__name__} at {location}).')

    with phase('Bind the localhost listener', detail=True):
        listener = LocalServer(('127.0.0.1', port), Handler)
    with listener as server:
        print(f'http://127.0.0.1:{server.server_port}/', flush=True)
        if library is not None:
            note('Library listener ready. A book is validated when first opened.')
        else:
            note('Reader listener ready.')
        try:
            server.serve_forever()
        except KeyboardInterrupt:
            note('Reader server stopped.')
