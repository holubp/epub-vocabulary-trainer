import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import test from 'node:test';
import vm from 'node:vm';

const script = readFileSync(new URL('../epub_vocab/web/reader.js', import.meta.url), 'utf8');
const chapters = [
  {id: 'c00001', label: 'First', status: 'complete'},
  {id: 'c00002', label: 'Second', status: 'complete'},
];

function reader(lookup = null, {
  state = null, scope = 'book-1', pathname = '/', search = '', blocks = [], blockTop = 340, vocabulary = [], wholeVocabulary = [], correctedVocabulary = [], wholeCorrectedVocabulary = [], study = false, correctionFetch = null,
} = {}) {
  const elements = new Map();
  const scroll = [];
  function element(tag) {
    const classes = new Set();
    return {
      tag, children: [], dataset: {}, attrs: {}, value: '',
      showModal() { this.open = true; },
      close() { this.open = false; this.listeners.get('close')?.(); },
      setAttribute(name, value) { this.attrs[name] = value; },
      focus() { document.activeElement = this; },
      scrollIntoView() {},
      contains(node) { return node === this || this.children.some(child => child.contains?.(node)); },
      selectedIndex: 0,
      listeners: new Map(),
      classList: { contains: name => classes.has(name), remove: name => classes.delete(name),
                   add: name => classes.add(name) },
      addEventListener(name, handler) { this.listeners.set(name, handler); },
      getBoundingClientRect() {
        const height = window.innerWidth >= 650 ? 240
          : elements.get('#passage')?.dataset.textSize === '3' ? 220 : 200;
        return this.id ? { top: blockTop, bottom: blockTop + height, height } : { bottom: 60 };
      },
      querySelectorAll() { return []; },
      append(...children) { this.children.push(...children); },
      replaceChildren(...children) { this.children = children; },
    };
  }
  const window = {
    ...element(), innerWidth: 400, location: { search, pathname }, scrollTo() {},
    getSelection: () => ({ isCollapsed: true }),
    scrollBy(_x, y) { scroll.push(y); },
    setTimeout(callback) { return setImmediate(callback); },
    history: {
      state, replaceState(value) { this.state = value; },
      pushState(value, _title, address) { this.state = value; window.location.search = address.slice(pathname.length); },
    },
  };
  const document = {
    ...element(),
    querySelector(selector) {
      if (!elements.has(selector)) elements.set(selector, element());
      return elements.get(selector);
    },
    createElement: element,
    createDocumentFragment: element,
    createTextNode: textContent => ({ textContent }),
  };
  const paths = [];
  const selectionRequests = [];
  const positionWrites = [];
  async function fetch(path, options) {
    paths.push(path);
    if (pathname !== '/' && path.startsWith(pathname)) path = '/' + path.slice(pathname.length);
    if (correctionFetch && path.startsWith('/api/correction')) return correctionFetch(path, options);
    if (path === '/api/position' && options?.method === 'PUT') {
      positionWrites.push(JSON.parse(options.body));
    }
    if (path === '/api/selection') {
      const selection = JSON.parse(options.body);
      selectionRequests.push(selection);
      return { ok: true, json: async () => ({...selection, revision: 1}) };
    }
    const data = path === '/api/book' ? { chapters, position_scope: scope, study_enabled: study }
            : path === '/api/position' ? null
      : path.startsWith('/api/lookup/') ? lookup
      : path === '/api/vocabulary/all?corrected=1' ? {entries: wholeCorrectedVocabulary}
      : path.startsWith('/api/vocabulary/') && path.endsWith('?corrected=1') ? {entries: correctedVocabulary}
      : path === '/api/vocabulary/all' ? { entries: wholeVocabulary }
      : path.startsWith('/api/vocabulary/') ? { entries: vocabulary } : { blocks };
    return { ok: true, json: async () => data };
  }
  const app = vm.createContext({ window, document, fetch, clearTimeout, URLSearchParams, Option: class {}, crypto: { randomUUID: () => 'test-operation' } });
  vm.runInContext(script, app);
  return { window, document, passage: elements.get('#passage'), paths, elements, app, scroll,
    selectionRequests, positionWrites };
}

const nextTick = () => new Promise(resolve => setImmediate(resolve));

function gesture(app, end, { target = null, duration = 240, extraFinger = false,
                             startX = 300, pointerType = 'touch', cancellation = false,
                             via = null } = {}) {
  const base = { pointerType, isPrimary: true, pointerId: 1,
                 target: { closest: () => target } };
  const down = { ...base, clientX: startX, clientY: 200, timeStamp: 500 };
  app.passage.listeners.get('pointerdown')?.(down);
  if (extraFinger) {
    app.window.listeners.get('pointerdown')?.({ ...down, isPrimary: false, pointerId: 2 });
  }
  if (cancellation) app.window.listeners.get('pointercancel')?.(down);
  if (via) app.window.listeners.get('pointermove')?.({ ...base, clientX: via[0], clientY: via[1] });
  app.window.listeners.get('pointerup')?.({
    ...base, clientX: end[0], clientY: end[1], timeStamp: 500 + duration,
  });
}

test('deliberate swipes move between chapters and stop at the book boundary', async () => {
  const app = reader();
  await nextTick();
  gesture(app, [170, 211]);
  await nextTick();
  gesture(app, [370, 200]);
  await nextTick();
  gesture(app, [370, 200]);
  await nextTick();
  assert.deepEqual(app.paths, [
    '/api/book', '/api/chapters/c00001', '/api/chapters/c00002', '/api/chapters/c00001',
  ]);
});

test('scroll, tap, long press, second finger, controls and cancellation leave the chapter in place', async () => {
  const app = reader();
  await nextTick();
  gesture(app, [260, 70]);
  gesture(app, [170, 211], { via: [291, 150] });
  gesture(app, [290, 201]);
  gesture(app, [170, 211], { duration: 950 });
  gesture(app, [170, 211], { extraFinger: true });
  gesture(app, [170, 211], { target: {} });
  gesture(app, [170, 211], { cancellation: true });
  gesture(app, [170, 211], { pointerType: 'mouse' });
  gesture(app, [250, 201], { startX: 390 });
  app.window.getSelection = () => ({ isCollapsed: false });
  gesture(app, [170, 211]);
  await nextTick();
  assert.deepEqual(app.paths, ['/api/book', '/api/chapters/c00001']);
});

test('lookup displays the printed form and marks its component in the source context', async () => {
  const readerApp = reader({
    form: 'auf', analyses: [], phrases: [],
    context: { language: 'de', direction: 'ltr', segments: [
      { text: 'Baut', surface: 's1' }, { text: ' im Hof ', surface: null },
      { text: 'auf', surface: 's7' }, { text: '.', surface: null },
    ] },
  });
  await nextTick();
  await readerApp.app.showLookup({ dataset: { surface: 's7' }, classList: { add() {} } });
  const [details] = readerApp.elements.get('#lookup-content').children;
  const [summary, quote] = details.children;
  assert.equal(summary.children[1].textContent, 'auf');
  assert.equal(quote.lang, 'de');
  assert.equal(quote.children.map(node => node.textContent).join(''), 'Baut im Hof auf.');
  assert.equal(quote.children[0].tag, 'mark');
  assert.equal(quote.children[2].className, 'selected-form');
});

test('external destinations are explicit links and unsafe schemes have no control', async () => {
  const current = reader();
  await nextTick();
  const link = current.app.makeLink({ external_url: 'https://example.invalid/info' });
  assert.equal(link.tag, 'a');
  assert.equal(link.href, 'https://example.invalid/info');
  assert.equal(link.target, '_blank');
  assert.equal(link.rel, 'noreferrer noopener');
  assert.equal(current.app.makeLink({ external_url: 'javascript:void(0)' }), null);
  assert.ok(current.paths.every(path => path.startsWith('/api/')));
});

test('punctuation stays with its word and preserves explicit break runs', async () => {
  const current = reader();
  await nextTick();
  const plain = text => ({text, marks: []});
  const node = current.app.renderBlock({id: 'b1', kind: 'p', segments: [
    {surface: null, runs: [plain('„')]},
    {surface: 'fall', offset: 1, runs: [plain('Fall')]},
    {surface: null, runs: [{text: '.', marks: ['i']}, plain('“ — '), plain('(')]},
    {surface: 'next', offset: 11, runs: [plain('Next')]},
    {surface: null, runs: [plain(')'), {text: '\n', marks: [], line_break: true}, plain('¡')]},
    {surface: 'again', offset: 18, runs: [plain('Again')]},
    {surface: null, runs: [plain('!')]},
  ]});
  const [first, dash, second, authoredBreak, third] = node.children;
  assert.equal(first.classList.contains('word-punctuation'), true);
  assert.deepEqual(first.children.map(child => child.textContent || child.tag), ['„', 'button', 'i', '“']);
  assert.equal(first.children[1].dataset.surface, 'fall');
  assert.equal(first.children[1].dataset.offset, '1');
  assert.equal(first.children[1].children[0].textContent, 'Fall');
  assert.equal(first.children[2].children[0].textContent, '.');
  assert.equal(dash.textContent, ' — ');
  assert.deepEqual(second.children.map(child => child.textContent || child.tag), ['(', 'button', ')']);
  assert.equal(authoredBreak.textContent, '\n');
  assert.deepEqual(third.children.map(child => child.textContent || child.tag), ['¡', 'button', '!']);
});

test('refresh restores a position in the same book and ignores a different book identity', async () => {
  const state = {
    reading: { scope: 'book-1', chapter: 'c00001', block: 'b1', fraction: 0.25 },
  };
  const blocks = [{ id: 'b1', kind: 'p', ancestors: [], segments: [] }];
  const same = reader(null, { state, blocks });
  const different = reader(null, { state, blocks, scope: 'book-2' });
  await nextTick();
  assert.deepEqual(same.scroll, [330]);
  assert.deepEqual(different.scroll, []);
});

test('changing chapters records the destination source offset before any scrolling', async () => {
  const blocks = [{ id: 'b1', kind: 'p', ancestors: [], segments: [], start: 8, end: 10,
                    boundaries: [8, 9, 10] }];
  const current = reader(null, { blocks, study: true });
  await nextTick();
  await current.app.chooseChapter(1);
  await nextTick();
  assert.deepEqual(current.positionWrites.at(-1), { chapter: 'c00002', block: 'b1', offset: 8 });
  assert.equal(current.window.history.state.reading.block, null);
  const writes = current.positionWrites.length;
  current.window.listeners.get('pagehide')();
  await nextTick();
  assert.equal(current.positionWrites.length, writes);
});

test('leaving the page records a browser-history position for the rendered chapter', async () => {
  const blocks = [{ id: 'b1', kind: 'p', ancestors: [], segments: [] }];
  const current = reader(null, { blocks, blockTop: 20 });
  await nextTick();
  current.window.listeners.get('pagehide')();
  const position = current.window.history.state.reading;
  assert.equal(position.scope, 'book-1');
  assert.equal(position.chapter, 'c00001');
  assert.equal(position.block, 'b1');
  assert.equal(position.fraction, 0.2);
});

test('a history entry restores the passage after its chapter is loaded', async () => {
  const blocks = [{ id: 'b1', kind: 'p', ancestors: [], segments: [] }];
  const current = reader(null, { blocks });
  await nextTick();
  current.window.location.search = '?chapter=c00002';
  current.window.history.state = {
    reading: { scope: 'book-1', chapter: 'c00002', block: 'b1', fraction: 0.5 },
  };
  await current.window.listeners.get('popstate')();
  assert.deepEqual(current.paths, ['/api/book', '/api/chapters/c00001', '/api/chapters/c00002']);
  assert.deepEqual(current.scroll, [380]);
});

test('larger text keeps the visible passage and remains selected after refresh', async () => {
  const blocks = [{ id: 'b1', kind: 'p', ancestors: [], segments: [] }];
  const current = reader(null, { blocks, blockTop: 20 });
  await nextTick();
  current.elements.get('#text-larger')?.listeners.get('click')();
  assert.equal(current.passage.dataset.textSize, '3');
  assert.deepEqual(current.scroll, [4]);

  const reopened = reader(null, { blocks, state: current.window.history.state });
  await nextTick();
  assert.equal(reopened.passage.dataset.textSize, '3');
});

test('keyboard focus reaches the open lookup and returns to its originating word', async () => {
  const blocks = [{
    id: 'b1', kind: 'p', ancestors: [], segments: [
      { surface: 's1', runs: [{ text: 'Baut', marks: [] }] },
    ],
  }];
  const current = reader({
    form: 'Baut', analyses: [], phrases: [], context: { segments: [] },
  }, { blocks });
  await nextTick();
  const word = current.passage.children[0].children[0].children[0];
  word.closest = () => word;
  word.focus();
  await current.app.showLookup(word, true);
  const dismiss = current.elements.get('#dismiss');
  const panel = current.elements.get('#lookup');
  panel.append(dismiss);
  assert.equal(word.attrs['aria-expanded'], 'true');

  let prevented = false;
  current.passage.listeners.get('keydown')({
    target: word, key: 'Tab', preventDefault: () => { prevented = true; },
  });
  assert.equal(prevented, true);
  assert.equal(current.document.activeElement, dismiss);
  panel.listeners.get('keydown')({
    target: dismiss, key: 'Tab', shiftKey: true, preventDefault() {},
  });
  assert.equal(current.document.activeElement, word);

  dismiss.focus();
  current.document.listeners.get('keydown')({ key: 'Escape' });
  assert.equal(current.document.activeElement, word);
  assert.equal(word.attrs['aria-expanded'], 'false');
  assert.equal(dismiss.hidden, true);

  await current.app.showLookup(word, true);
  current.document.listeners.get('click')({ target: { closest: () => null } });
  assert.equal(dismiss.hidden, true);
});

test('chapter vocabulary opens the current chapter and filters distinct entries by translation', async () => {
  const current = reader(null, { vocabulary: [
    { lemma: 'Hof', language: 'de', article: 'der', translation: 'dvůr', kind: 'sense' },
    { lemma: 'im Hof', language: 'de', translation: 'na dvoře', kind: 'phrase' },
  ] });
  await nextTick();
  await current.elements.get('#chapter-vocabulary')?.listeners.get('click')();
  assert.equal(current.paths.at(-1), '/api/vocabulary/c00001');
  assert.equal(current.elements.get('#vocabulary').open, true);
  const list = current.elements.get('#vocabulary-list');
  assert.equal(list.children.length, 2);
  const filter = current.elements.get('#vocabulary-filter');
  filter.value = 'dvoře';
  filter.listeners.get('input')();
  assert.equal(list.children.length, 1);
  assert.equal(list.children[0].children[0].textContent, 'im Hof');
});

test('whole-book scope searches entries beyond the current chapter', async () => {
  const entries = [
    { lemma: 'Hof', article: 'der', translation: 'dvůr', kind: 'sense' },
    ...Array.from({ length: 100 }, (_, i) => ({ lemma: 'Wort ' + i, kind: 'sense' })),
    { lemma: 'Wald', article: 'der', translation: 'les', kind: 'sense' },
  ];
  const current = reader(null, { vocabulary: [entries[0]], wholeVocabulary: entries });
  await nextTick();
  await current.elements.get('#chapter-vocabulary').listeners.get('click')();
  const scope = current.elements.get('#vocabulary-scope');
  assert.ok(scope);
  scope.value = 'all';
  await scope.listeners.get('change')();
  assert.equal(current.paths.at(-1), '/api/vocabulary/all');
  const list = current.elements.get('#vocabulary-list');
  assert.equal(list.children.length, 100);
  const more = current.elements.get('#more-vocabulary');
  assert.equal(more.hidden, false);
  more.listeners.get('click')();
  assert.equal(list.children.length, 102);
  const filter = current.elements.get('#vocabulary-filter');
  filter.value = 'les';
  filter.listeners.get('input')();
  assert.equal(list.children.length, 1);
  assert.equal(list.children[0].children[0].textContent, 'der Wald');
});

test('choosing a vocabulary term jumps to its occurrence and opens lookup', async () => {
  const blocks = [{
    id: 'b1', kind: 'p', ancestors: [], segments: [
      { surface: 's1', runs: [{ text: 'Baut', marks: [] }] },
    ],
  }];
  const entry = {
    lemma: 'aufbauen', kind: 'sense', translation: 'postavit',
    location: { chapter: 'c00002', surface: 's1' },
  };
  const current = reader({
    form: 'Baut', analyses: [], phrases: [], context: { segments: [] },
  }, { blocks, vocabulary: [entry] });
  await nextTick();
  await current.elements.get('#chapter-vocabulary').listeners.get('click')();
  const term = current.elements.get('#vocabulary-list').children[0].children[0];
  await term.listeners.get('click')?.();
  assert.equal(current.elements.get('#vocabulary').open, false);
  assert.equal(current.window.location.search, '?chapter=c00002');
  assert.deepEqual(current.paths.slice(-2), ['/api/chapters/c00002', '/api/lookup/s1']);
  assert.equal(current.document.activeElement.dataset.surface, 's1');
});

test('clicking a trainable translation saves precisely its sense', async () => {
  const current = reader({
    form: 'Baut', phrases: [], context: { segments: [] },
    analyses: [{
      id: 'm-build', kind: 'sense', lemma: 'aufbauen', translation: 'postavit', trainable: true,
      state: 'unreviewed', surfaces: ['s1'],
    }],
  }, { study: true });
  await nextTick();
  await current.app.showLookup({ dataset: { surface: 's1' }, classList: { add() {} } });
  const [, definition] = current.elements.get('#lookup-content').children;
  const translation = definition.children.find(node => node.textContent === 'postavit');
  assert.equal(translation.tag, 'button');
  await translation.listeners.get('click')();
  assert.deepEqual(current.selectionRequests, [{
    kind: 'sense', id: 'm-build', state: 'to_practise', operation: 'test-operation',
  }]);
});

test('saving a grammatical meaning uses the selected occurrence and confirmed answer', async () => {
  for (const [translation, chooseAnswer] of [['beside', false], [null, true]]) {
    const current = reader({
      form: 'neben', phrases: [], context: { segments: [] },
      analyses: [{ id: 'prep', kind: 'sense', lemma: 'neben', translation, trainable: true,
        occurrence_id: 'here', practice_offer: 'offer', choose_answer: chooseAnswer,
        revision: 0, state: 'unreviewed', surfaces: ['s1'] }],
    }, { study: true });
    await nextTick();
    await current.app.showLookup({ dataset: { surface: 's1' }, classList: { add() {} } });
    const [, definition] = current.elements.get('#lookup-content').children;
    const controls = definition.children.find(node => node.className === 'selection-controls');
    const button = chooseAnswer ? controls.children.find(node => node.textContent === 'Practise')
      : definition.children.find(node => node.textContent === translation);
    if (chooseAnswer) {
      await button.listeners.get('click')();
      assert.equal(current.selectionRequests.length, 0);
      controls.children.find(node => node.tag === 'input').value = 'next to';
    }
    await button.listeners.get('click')();
    assert.deepEqual(current.selectionRequests, [{kind: 'sense', id: 'prep', state: 'to_practise',
      operation: 'test-operation', occurrence: 'here', answer: translation || 'next to', offer: 'offer', revision: 0}]);
  }
});

test('viewport width changes keep the saved source location in view', async () => {
  const blocks = [{ id: 'b1', kind: 'p', ancestors: [], segments: [] }];
  const state = { reading: { scope: 'book-1', chapter: 'c00001', block: 'b1', fraction: 0.25 } };
  const current = reader(null, { state, blocks });
  await nextTick();
  current.window.innerWidth = 650;
  current.window.listeners.get('resize')?.();
  await nextTick();
  assert.deepEqual(current.scroll, [330, 340]);
});

test('whole-book vocabulary from the overview sorts headwords and keeps the book URL', async () => {
  const current = reader(null, {
    pathname: '/books/id/', search: '?vocabulary=all', study: true,
    wholeVocabulary: [
      { lemma: 'Wald', article: 'der', kind: 'sense', state: 'to_practise', translation: 'les' },
      { lemma: 'Bein', article: 'das', kind: 'sense', state: 'to_practise', translation: 'noha' },
      { lemma: 'Apfel', article: 'der', kind: 'sense', state: 'to_practise', translation: 'jablko' },
      { lemma: 'Amme', kind: 'sense', state: 'known', translation: 'chůva' },
    ],
  });
  await nextTick();
  assert.ok(current.paths.includes('/books/id/api/vocabulary/all'));
  assert.equal(current.elements.get('#book-overview').href, '/books/id/');
  assert.equal(current.elements.get('#vocabulary').open, true);
  const names = current.elements.get('#vocabulary-list').children.map(row => row.children[0].textContent);
  assert.deepEqual(names, ['der Apfel', 'das Bein', 'der Wald']);
  const direction = current.elements.get('#vocabulary-direction');
  direction.value = 'base_to_source';
  direction.listeners.get('change')();
  const list = current.elements.get('#vocabulary-list');
  assert.deepEqual(list.children.map(row => row.children[0].textContent), ['jablko', 'les', 'noha']);
  const toggle = current.elements.get('#vocabulary-toggle-answers');
  toggle.listeners.get('click')();
  assert.ok(list.children.every(row => !row.children.some(cell => cell.textContent === 'der Apfel')));
  const filter = current.elements.get('#vocabulary-filter');
  filter.value = 'der Apfel';
  filter.listeners.get('input')();
  assert.equal(list.children.length, 0);
  filter.value = '';
  toggle.listeners.get('click')();
  assert.equal(list.children[0].children[1].textContent, 'der Apfel');
  const controls = list.children[0].children.at(-1);
  await controls.children.find(button => button.textContent === 'Mark known').listeners.get('click')();
  assert.deepEqual(list.children.map(row => row.children[0].textContent), ['les', 'noha']);
  await current.elements.get('#next').listeners.get('click')();
  assert.equal(current.window.location.search, '?chapter=c00002');
});

test('corrected-only vocabulary keeps its filter across scopes and searches the displayed direction', async () => {
  const original = {kind: 'sense', lemma: 'lesen', translation: 'read', state: 'to_practise'};
  const edited = {...original, lemma: 'gehen', translation: 'walk', occurrence_id: 'use-2',
    correction: {status: 'corrected'}, location: {chapter: 'c00002', surface: 's2'}};
  const current = reader(null, {study: true, vocabulary: [original], wholeVocabulary: [original, edited],
    correctedVocabulary: [], wholeCorrectedVocabulary: [edited]});
  await nextTick();
  await current.elements.get('#chapter-vocabulary').listeners.get('click')();
  const toggle = current.document.querySelector('#vocabulary-corrected');
  const list = current.elements.get('#vocabulary-list');
  assert.equal(list.children.length, 1);
  toggle.checked = true;
  await toggle.listeners.get('change')?.();
  assert.equal(list.children.length, 0);
  assert.match(current.elements.get('#vocabulary-status').textContent, /correct/i);
  const scope = current.elements.get('#vocabulary-scope');
  scope.value = 'all';
  await scope.listeners.get('change')();
  assert.equal(list.children.length, 1);
  const direction = current.elements.get('#vocabulary-direction');
  direction.value = 'base_to_source';
  direction.listeners.get('change')();
  assert.equal(list.children[0].children[0].textContent, 'walk');
  current.elements.get('#vocabulary-toggle-answers').listeners.get('click')();
  const search = current.elements.get('#vocabulary-filter');
  search.value = 'gehen';
  search.listeners.get('input')();
  assert.equal(list.children.length, 0);
  search.value = '';
  search.listeners.get('input')();
  toggle.checked = false;
  await toggle.listeners.get('change')();
  assert.equal(list.children.length, 2);
});

test('lookup exposes a correction editor for its exact occurrence', async () => {
  const current = reader({form: 'word', context: {segments: []}, phrases: [], analyses: [
    {kind: 'meaning', id: 'm1', lemma: 'word', translation: 'old', occurrence_id: 'o1', surfaces: []},
  ]}, {study: true});
  await nextTick();
  await current.app.showLookup({dataset: {surface: 's1'}, classList: {add() {}}});
  const card = current.elements.get('#lookup-content').children[1];
  const edit = card.children.find(child => child.textContent === 'Edit');
  assert.ok(edit, 'each lookup meaning has an Edit button');
  await edit.listeners.get('click')();
  assert.ok(current.paths.includes('/api/correction-occurrences/meaning/m1?occurrence=o1'));
});


test('passage selection submits only the chosen occurrence with verified practice answer', async () => {
  const writes = [];
  const occurrence = (id, status = 'original') => ({occurrence_id: id, token: 'token-' + id, revision: 2,
    status, translation: 'old', original_translation: 'old', label: id,
    context: {language: 'de', direction: 'ltr', segments: [{text: '<word>', highlight: true}]},
    practice: {form: 'answer', article: 'der', gender: 'masculine', gender_options: ['masculine'], article_required: true, gender_required: true}});
  const current = reader(null, {study: true, pathname: '/books/one/', correctionFetch: async (path, options) => {
    if (options?.method === 'PUT') { writes.push(JSON.parse(options.body)); return {ok: true, json: async () => ({})}; }
    return {ok: true, json: async () => ({occurrences: [occurrence('one'), occurrence('two')], next_offset: null})};
  }});
  await nextTick();
  await current.app.openCorrection({kind: 'meaning', id: 'entry', lemma: 'word'});
  const choice = current.elements.get('#correction-occurrence');
  choice.value = 'two'; choice.listeners.get('change')();
  const context = current.elements.get('#correction-context');
  assert.equal(context.children[0].tag, 'mark');
  assert.equal(context.children[0].textContent, '<word>');
  current.elements.get('#correction-translation').value = 'new';
  current.elements.get('#correction-confirm').checked = true;
  await current.app.saveCorrection('replace');
  assert.deepEqual(writes[0], {kind: 'meaning', id: 'entry', occurrence_id: 'two', token: 'token-two', revision: 2,
    action: 'replace', translation: 'new', answer: {form: 'answer', article: 'der', gender: 'masculine'}});
  assert.ok(current.paths.some(path => path.startsWith('/books/one/api/correction-occurrences/')));
});

test('a stale correction stays open and tells the reader to reload', async () => {
  const item = {occurrence_id: 'one', token: 'token', revision: 0, status: 'original',
    translation: 'old', original_translation: 'old', label: 'one', practice: null,
    context: {segments: [{text: 'word', highlight: true}]}};
  const current = reader(null, {study: true, correctionFetch: async (_path, options) => options?.method === 'PUT'
    ? {ok: false, status: 409} : {ok: true, json: async () => ({occurrences: [item], next_offset: null})}});
  await nextTick();
  await current.app.openCorrection({kind: 'meaning', id: 'one', lemma: 'word'});
  await current.app.saveCorrection('flag');
  assert.equal(current.elements.get('#correction').open, true);
  assert.match(current.elements.get('#correction-message').textContent, /changed.*reopen/i);
});

test('invalid correction displays the server validation message', async () => {
  const item = {occurrence_id: 'one', token: 'token', revision: 0, status: 'original',
    translation: 'old', original_translation: 'old', label: 'one', practice: null, context: {segments: []}};
  const current = reader(null, {study: true, correctionFetch: async (_path, options) => options?.method === 'PUT'
    ? {ok: false, status: 400, json: async () => ({error: 'Answer does not match the replacement.'})}
    : {ok: true, json: async () => ({occurrences: [item], next_offset: null})}});
  await nextTick();
  await current.app.openCorrection({kind: 'meaning', id: 'one', lemma: 'word'});
  await current.app.saveCorrection('flag');
  assert.equal(current.elements.get('#correction-message').textContent, 'Answer does not match the replacement.');
});
