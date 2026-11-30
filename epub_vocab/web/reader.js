'use strict';

const title = document.querySelector('#book-title');
const overview = document.querySelector('#book-overview');
const bookPath = window.location.pathname;
const chapterTitle = document.querySelector('#chapter-title');
const coverage = document.querySelector('#coverage');
const passage = document.querySelector('#passage');
const toolbar = document.querySelector('.toolbar');
const smallerText = document.querySelector('#text-smaller');
const largerText = document.querySelector('#text-larger');
const chapterSelect = document.querySelector('#chapters');
const previous = document.querySelector('#previous');
const next = document.querySelector('#next');
const panel = document.querySelector('#lookup');
const definitions = document.querySelector('#lookup-content');
const dismiss = document.querySelector('#dismiss');
const returnLink = document.querySelector('#return-link');
const chapterVocabulary = document.querySelector('#chapter-vocabulary');
const vocabularyDialog = document.querySelector('#vocabulary');
const vocabularyTitle = document.querySelector('#vocabulary-title');
const vocabularyScope = document.querySelector('#vocabulary-scope');
const vocabularyDirection = document.querySelector('#vocabulary-direction');
const vocabularyToggle = document.querySelector('#vocabulary-toggle-answers');
let vocabularyAnswersHidden = false;
const moreVocabulary = document.querySelector('#more-vocabulary');
const vocabularyFilter = document.querySelector('#vocabulary-filter');
const vocabularyCorrected = document.querySelector('#vocabulary-corrected');
const vocabularyStatus = document.querySelector('#vocabulary-status');
const vocabularyList = document.querySelector('#vocabulary-list');
const linkHistory = [];

const blocks = new Set(['p', 'h1', 'h2', 'h3', 'h4', 'h5', 'h6', 'pre', 'address', 'hr',
                        'caption', 'figcaption']);
const containers = new Set(['figure', 'blockquote', 'ol', 'ul', 'li', 'dl', 'dt', 'dd',
                            'table', 'thead', 'tbody', 'tfoot', 'tr', 'td', 'th']);
const containerAttributes = {
  ol: new Set(['start']), li: new Set(['value']), td: new Set(['rowspan', 'colspan']),
  th: new Set(['rowspan', 'colspan', 'scope']),
};
const marks = new Set([
  'em', 'strong', 'b', 'i', 'u', 's', 'small', 'sup', 'sub', 'cite', 'q',
  'code', 'kbd', 'samp', 'abbr', 'dfn', 'mark', 'bdi', 'bdo', 'ruby', 'rt', 'rp',
]);
const labels = {
  present_1sg: 'Present (I)',
  past_1sg: 'Past (I)',
  irregular: 'Irregular forms',
  pos: 'Part of speech',
};
const partOfSpeech = {
  NOUN: 'Noun', VERB: 'Verb', AUX: 'Auxiliary', ADJ: 'Adjective', ADV: 'Adverb',
  ADP: 'Preposition', PRON: 'Pronoun', DET: 'Determiner', PROPN: 'Proper name',
  NUM: 'Numeral', PART: 'Particle', CCONJ: 'Conjunction', SCONJ: 'Subordinating conjunction',
};
const message = {
  complete: 'Vocabulary available',
  partial: 'Vocabulary available for reviewed paragraphs',
  pending: 'Vocabulary review pending',
};
let chapters = [];
let sourceLanguage = '';
let baseLanguage = '';
let wordButtons = [];
let passageBlocks = [];
const passageOffsets = new WeakMap();
let positionWrites = Promise.resolve();
let queuedPosition = null;
let shownChapter = null;
let positionScope = null;
let studyEnabled = false;
let textSize = 2;
let positionUpdatePending = false;
let chapterVersion = 0;
let lookupVersion = 0;
let vocabularyVersion = 0;
const vocabularyPageSize = 100;
let vocabularyLimit = vocabularyPageSize;
let vocabularyEntries = [];
let pinned = null;
let displayed = null;
let highlighted = [];
let hoverTimer;

function textNode(tag, text, className) {
  const node = document.createElement(tag);
  node.textContent = text;
  if (className) node.className = className;
  return node;
}

async function request(path, options) {
  const response = await fetch(bookPath + path.slice(1), options);
  if (!response.ok) {
    if (response.status === 409 && path === '/api/selection') throw new Error('This word changed. Reopen its meaning before saving.');
    if (response.status === 409) throw new Error('This correction changed. Close and reopen the editor to load the latest version.');
    if (['/api/correction', '/api/selection'].includes(path) && response.status === 400) {
      const body = await response.json().catch(() => null);
      if (typeof body?.error === 'string') throw new Error(body.error);
    }
    throw new Error('This content is unavailable.');
  }
  return response.json();
}

function makeRun(run) {
  let node = document.createTextNode(run.text);
  for (const mark of [...run.marks].reverse()) {
    if (!marks.has(mark)) continue;
    const wrapper = document.createElement(mark);
    wrapper.append(node);
    node = wrapper;
  }
  if (run.anchor === undefined && !('language' in run) && !('direction' in run)) return node;
  const target = document.createElement('span');
  if (run.anchor !== undefined) target.dataset.anchor = run.anchor;
  if ('language' in run) target.lang = run.language || sourceLanguage;
  if ('direction' in run) target.dir = run.direction || 'auto';
  target.append(node);
  return target;
}

const attachedClosing = /^[\p{Pe}\p{Pf}\p{Pi}"'.,:;!?%‰…‥،؛؟।॥、。，．：；！？､｡]+/u;
const spacedClosing = /^[\p{Pe}.,:;!?%‰…‥،؛؟।॥、。，．：；！？､｡]/u;
const attachedOpening = /[\p{Ps}\p{Pi}\p{Pf}"'¿¡]+[ \t\u00a0\u202f]*$/u;

function punctuationAroundWords(runs, followsWord, precedesWord) {
  const isBoundary = run => run.line_break || 'page_break' in run || run.anchor !== undefined;
  let firstBoundary = runs.length;
  let lastBoundary = -1;
  for (const [index, run] of runs.entries()) {
    if (isBoundary(run)) {
      firstBoundary = Math.min(firstBoundary, index);
      lastBoundary = index;
    }
  }
  const head = runs.slice(0, firstBoundary).map(run => run.text).join('');
  const tail = runs.slice(lastBoundary + 1).map(run => run.text).join('');
  const textLength = runs.reduce((length, run) => length + run.text.length, 0);
  let closeAt = 0;
  if (followsWord) {
    const space = head.match(/^[ \t\u00a0\u202f]+/u)?.[0] || '';
    const closing = head.slice(space.length).match(attachedClosing)?.[0];
    if (closing && (!space || /[\u00a0\u202f]/u.test(space) || spacedClosing.test(closing))) {
      closeAt = space.length + closing.length;
    }
  }
  let openAt = textLength;
  if (precedesWord) {
    const available = tail.slice(Math.max(0, closeAt - (textLength - tail.length)));
    const opening = available.match(attachedOpening)?.[0];
    if (opening) openAt -= opening.length;
  }

  const result = {closing: [], middle: [], opening: []};
  let offset = 0;
  for (const run of runs) {
    const end = offset + run.text.length;
    if (isBoundary(run) || !run.text || (offset >= closeAt && end <= openAt)) {
      result.middle.push(run);
    } else {
      const close = Math.max(0, Math.min(run.text.length, closeAt - offset));
      const open = Math.max(close, Math.min(run.text.length, openAt - offset));
      if (close) result.closing.push({...run, text: run.text.slice(0, close)});
      if (close < open) result.middle.push({...run, text: run.text.slice(close, open)});
      if (open < run.text.length) result.opening.push({...run, text: run.text.slice(open)});
    }
    offset = end;
  }
  return result;
}

function renderBlock(block) {
  if (block.image) {
    const image = document.createElement('img');
    image.src = bookPath + 'api/images/' + encodeURIComponent(block.image.id);
    image.alt = block.image.alt;
    image.id = block.id;
    image.tabIndex = -1;
    image.loading = 'lazy';
    if (block.boundaries) passageOffsets.set(image, block);
    return image;
  }
  // The reading pane already has a chapter heading.
  const tag = block.kind === 'h1' ? 'h2' : block.kind;
  const outer = document.createElement(blocks.has(tag) ? tag : 'p');
  outer.id = block.id;
  outer.tabIndex = -1;
  if (block.boundaries) passageOffsets.set(outer, block);
  if (block.language) outer.lang = block.language;
  if (block.direction) outer.dir = block.direction;
  let activeLink = null;
  let activeControl = null;
  const controls = [];

  function followRun(run) {
    const link = run.link || null;
    const key = link && JSON.stringify(link);
    if (key === activeLink) return;
    if (activeControl) controls.push(activeControl);
    activeLink = key;
    activeControl = link && makeLink(link);
  }

  function appendRuns(target, runs) {
    for (const run of runs) {
      followRun(run);
      target.append(...controls.splice(0), makeRun(run));
    }
  }

  const punctuation = block.segments.map((segment, index) => segment.surface ? null : punctuationAroundWords(
    segment.runs, Boolean(block.segments[index - 1]?.surface), Boolean(block.segments[index + 1]?.surface),
  ));
  for (const [index, segment] of block.segments.entries()) {
    if (!segment.surface) {
      appendRuns(outer, punctuation[index].middle);
      continue;
    }
    const opening = punctuation[index - 1]?.opening || [];
    const closing = punctuation[index + 1]?.closing || [];
    const cluster = opening.length || closing.length ? document.createElement('span') : null;
    if (cluster) cluster.classList.add('word-punctuation');
    const target = cluster || outer;
    if (opening.length) appendRuns(target, opening);
    followRun(segment.runs[0]);
    (opening.length ? target : outer).append(...controls.splice(0));
    const word = document.createElement('button');
    word.type = 'button';
    word.className = 'word';
    word.dataset.surface = segment.surface;
    if (segment.offset !== undefined) word.dataset.offset = String(segment.offset);
    word.setAttribute('aria-controls', 'lookup');
    word.setAttribute('aria-expanded', 'false');
    word.tabIndex = wordButtons.length === 0 ? 0 : -1;
    wordButtons.push(word);
    for (const run of segment.runs) {
      followRun(run);
      word.append(makeRun(run));
    }
    target.append(word, ...controls.splice(0));
    if (closing.length) appendRuns(target, closing);
    if (cluster) outer.append(cluster);
  }
  if (activeControl) outer.append(activeControl);
  return outer;
}

function renderPassage(chapterBlocks) {
  const root = document.createDocumentFragment();
  const opened = [];
  for (const block of chapterBlocks) {
    const frames = block.ancestors.filter(frame => containers.has(frame.kind));
    let shared = 0;
    while (shared < opened.length && shared < frames.length
           && opened[shared].id === frames[shared].id) {
      shared += 1;
    }
    opened.length = shared;
    let parent = opened.at(-1)?.node || root;
    for (const frame of frames.slice(shared)) {
      const node = document.createElement(frame.kind);
      for (const [name, value] of frame.attrs) {
        if (containerAttributes[frame.kind]?.has(name)) node.setAttribute(name, value);
      }
      if (frame.kind === 'table') {
        const scroller = document.createElement('div');
        scroller.className = 'table-scroll';
        scroller.tabIndex = 0;
        scroller.setAttribute('role', 'group');
        scroller.setAttribute('aria-label', 'Table');
        scroller.append(node);
        parent.append(scroller);
      } else {
        parent.append(node);
      }
      opened.push({id: frame.id, node});
      parent = node;
    }
    const rendered = renderBlock(block);
    passageBlocks.push(rendered);
    parent.append(rendered);
  }
  return root;
}

function pinLookup(word) {
  if (pinned === word) return;
  pinned?.setAttribute('aria-expanded', 'false');
  pinned = word;
  pinned?.setAttribute('aria-expanded', 'true');
}

function clearLookup() {
  clearTimeout(hoverTimer);
  lookupVersion += 1;
  pinLookup(null);
  displayed = null;
  updateHighlights(null, []);
  panel.classList.remove('open');
  dismiss.hidden = true;
  definitions.replaceChildren(textNode('p', 'Hover over a word or select it to see its meaning.', 'hint'));
}

function updateHighlights(word, related) {
  highlighted.forEach(button => button.classList.remove('related', 'current'));
  highlighted = [];
  if (!word) return;
  const ids = new Set(related);
  for (const button of wordButtons) {
    if (button === word) {
      button.classList.add('current');
      highlighted.push(button);
    } else if (ids.has(button.dataset.surface)) {
      button.classList.add('related');
      highlighted.push(button);
    }
  }
}

function selectionControls(entry, translationButton = null, onChange = null) {
  const controls = document.createElement('div');
  controls.className = 'selection-controls';
  const status = textNode('span', '', 'label');
  status.setAttribute('role', 'status');
  const practise = entry.trainable && !onChange ? translationButton || textNode('button', 'Practise') : null;
  let answer = null;
  if (practise && entry.practice_offer && entry.choose_answer) {
    answer = document.createElement('input');
    answer.type = 'text';
    answer.maxLength = 300;
    answer.lang = baseLanguage;
    answer.value = entry.practice_answer || '';
    answer.placeholder = 'Translation for this passage';
    answer.setAttribute('aria-label', answer.placeholder);
    controls.append(answer);
  }
  const known = textNode('button', '');
  known.type = 'button';
  const clear = textNode('button', 'Clear');
  clear.type = 'button';

  function update() {
    const explanations = {
      grammatical: 'Grammar reference', phrase_component: 'Part of an expression',
      proper_name: 'Proper name', source_anomaly: 'Unusual form in the book',
      uncertain: 'Meaning uncertain',
    };
    const reference = entry.related_phrase ? 'See ' + entry.related_phrase
      : explanations[entry.reason] || 'Lookup only';
    status.textContent = { known: 'Known', to_practise: 'To practise',
                           unreviewed: entry.trainable ? '' : reference }[entry.state];
    if (entry.needs_confirmation) status.textContent = entry.correction?.status === 'flagged'
      ? 'Practice paused. Correct the flagged translation.'
      : 'Practice paused. Confirm the translation in the passage.';
    if (entry.practice_unavailable) status.textContent = 'Practice paused. This meaning is now for lookup only.';
    known.hidden = entry.state === 'known';
    known.disabled = false;
    clear.hidden = entry.state === 'unreviewed';
    clear.disabled = false;
    if (practise) practise.disabled = entry.state === 'to_practise' && !entry.needs_confirmation;
    if (answer) answer.hidden = practise.disabled;
  }

  async function setState(state) {
    const personal = entry.practice_offer && state === 'to_practise';
    const form = personal ? (answer ? answer.value.trim() : entry.translation) : '';
    if (personal && !form) {
      status.textContent = 'Enter the translation you want to practise for this passage.';
      answer?.focus();
      return;
    }
    if (practise) practise.disabled = true;
    known.disabled = true;
    clear.disabled = true;
    try {
      const result = await request('/api/selection', {
        method: 'PUT',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({
          kind: entry.kind, id: entry.id, state, operation: crypto.randomUUID(),
          ...(personal ? {occurrence: entry.occurrence_id, answer: form, offer: entry.practice_offer, revision: entry.revision} : {}),
        }),
      });
      entry.needs_confirmation = false;
      if (personal) entry.practice_answer = form;
      entry.state = result.state;
      entry.revision = result.revision;
      update();
      onChange?.();
    } catch (error) {
      update();
      status.textContent = error.message || 'Could not update vocabulary.';
    }
  }

  known.textContent = 'Mark known';
  known.addEventListener('click', () => setState('known'));
  clear.addEventListener('click', () => setState('unreviewed'));
  if (practise) {
    practise.type = 'button';
    practise.addEventListener('click', () => setState('to_practise'));
    if (!translationButton) controls.append(practise);
  }
  controls.append(known, clear, status);
  update();
  return controls;
}

function definition(entry, isPhrase) {
  const card = document.createElement('section');
  card.className = 'definition';
  const term = textNode('h3', [entry.grammar?.article, entry.lemma].filter(Boolean).join(' '));
  term.lang = entry.language || sourceLanguage;
  card.append(term);
  if (isPhrase) card.append(textNode('p', 'Expression', 'label'));
  let translationButton = null;
  if (entry.translation) {
    const clickable = studyEnabled && entry.trainable && !entry.choose_answer;
    const translation = textNode(clickable ? 'button' : 'p', entry.translation, 'translation');
    translation.lang = baseLanguage;
    if (clickable) {
      translationButton = translation;
      translation.title = 'Add to practice';
      translation.setAttribute('aria-label', entry.translation + ', add to practice');
    }
    card.append(translation);
  }
  if (entry.correction?.status === 'flagged') card.append(textNode('p', 'Flagged as wrong', 'label'));
  if (entry.correction?.status === 'corrected') card.append(textNode('p', 'Corrected', 'label'));
  if (studyEnabled && entry.occurrence_id) card.append(correctionButton(entry, entry.occurrence_id));
  if (studyEnabled) card.append(selectionControls(entry, translationButton));
  if (entry.gloss) {
    const edited = entry.correction && entry.correction.status !== 'original';
    card.append(textNode('p', edited ? 'Original explanation · ' + entry.gloss : entry.gloss));
  }
  if (entry.note) card.append(textNode('p', entry.note));
  if (entry.grammar) {
    const { forms, features, gender, number, irregular, note } = entry.grammar;
    const details = document.createElement('details');
    const fields = {
      pos: partOfSpeech[entry.pos] || entry.pos,
      gender, number, ...features, ...entry.features, ...forms,
    };
    if (irregular === 'irregular') fields.irregular = 'Yes';
    const list = document.createElement('dl');
    for (const [key, value] of Object.entries(fields)) {
      if (value == null || value === '') continue;
      list.append(textNode('dt', labels[key] || key.replaceAll('_', ' ')),
                  textNode('dd', String(value).replaceAll('_', ' ')));
    }
    details.className = 'grammar';
    details.append(textNode('summary', 'Grammar'), list);
    if (note) details.append(textNode('p', note));
    card.append(details);
  }
  return card;
}

function sourceContext(data, surface) {
  const context = document.createElement('details');
  context.className = 'lookup-source';
  const summary = document.createElement('summary');
  const form = textNode('strong', data.form);
  form.lang = data.context.language || sourceLanguage;
  summary.append(document.createTextNode('In the book '), form);
  const quote = document.createElement('blockquote');
  quote.lang = data.context.language || sourceLanguage;
  quote.dir = data.context.direction || 'auto';
  for (const segment of data.context.segments) {
    if (segment.surface) {
      quote.append(textNode('mark', segment.text, segment.surface === surface ? 'selected-form' : ''));
    } else {
      quote.append(document.createTextNode(segment.text));
    }
  }
  context.append(summary, quote);
  return context;
}

async function showLookup(word, pin = false) {
  if (pin) pinLookup(word);
  if (pinned && pinned !== word) return;
  if (displayed === word && !pin) return;
  const version = ++lookupVersion;
  displayed = word;
  panel.classList.add('open');
  dismiss.hidden = false;
  updateHighlights(word, []);
  try {
    const data = await request('/api/lookup/' + encodeURIComponent(word.dataset.surface));
    if (version !== lookupVersion) return;
    definitions.replaceChildren(
      sourceContext(data, word.dataset.surface),
      ...data.analyses.map(row => definition(row, false)),
      ...data.phrases.map(row => definition(row, true)),
    );
    updateHighlights(word, [...data.analyses, ...data.phrases].flatMap(row => row.surfaces));
    panel.scrollTop = 0;
  } catch (error) {
    if (version === lookupVersion) {
      definitions.replaceChildren(textNode('p', error.message));
      displayed = null;
    }
  }
}

function visiblePosition(includeNextBlock = false) {
  const top = toolbar.getBoundingClientRect().bottom;
  const block = passageBlocks.find(node => node.getBoundingClientRect().bottom > top);
  if (!block) return { block: null };
  const bounds = block.getBoundingClientRect();
  const source = passageOffsets.get(block);
  if (bounds.top > top) {
    return includeNextBlock ? { block: block.id, offset: source?.start } : { block: null };
  }
  const word = [...block.querySelectorAll('.word')]
    .find(node => node.getBoundingClientRect().bottom > top);
  const fraction = bounds.height > 0 ? Math.min(1, Math.max(0, (top - bounds.top) / bounds.height)) : 0;
  let offset;
  if (source) {
    if (word?.dataset.offset !== undefined) {
      offset = Number(word.dataset.offset);
    } else {
      const approximate = source.start + (source.end - source.start) * fraction;
      offset = source.boundaries.find(cursor => cursor >= approximate);
    }
  }
  return { block: block.id, surface: word?.dataset.surface, fraction, offset };
}

function rememberPosition() {
  if (!shownChapter || !positionScope || linkHistory.length) return;
  if (chapters[chapterFromAddress()]?.id !== shownChapter) return;
  const reading = { scope: positionScope, chapter: shownChapter, ...visiblePosition() };
  const prior = window.history.state?.reading;
  if (prior?.scope !== reading.scope || prior.chapter !== reading.chapter
      || prior.block !== reading.block || prior.surface !== reading.surface
      || prior.fraction !== reading.fraction) {
    window.history.replaceState({ ...window.history.state, reading }, '');
  }
  if (!studyEnabled) return;
  const { block, offset } = Number.isInteger(reading.offset) ? reading : visiblePosition(true);
  if (!Number.isInteger(offset)) return;
  const body = JSON.stringify({ chapter: shownChapter, block, offset });
  if (body === queuedPosition) return;
  queuedPosition = body;
  positionWrites = positionWrites.then(() => request('/api/position', {
    method: 'PUT', headers: { 'Content-Type': 'application/json' }, body, keepalive: true,
  })).catch(() => {
    if (queuedPosition === body) queuedPosition = null;
  });
}

function restorePassage(position) {
  const block = passageBlocks.find(node => node.id === position.block);
  if (!block) return;
  const bounds = block.getBoundingClientRect();
  const word = position.surface && [...block.querySelectorAll('.word')]
    .find(node => node.dataset.surface === position.surface);
  const fraction = Number.isFinite(position.fraction)
    ? Math.min(1, Math.max(0, position.fraction)) : 0;
  const target = word ? word.getBoundingClientRect().top : bounds.top + bounds.height * fraction;
  window.scrollBy(0, target - toolbar.getBoundingClientRect().bottom);
}

function restorePosition(chapter) {
  const position = window.history.state?.reading;
  if (position && position.scope === positionScope && position.chapter === chapter) {
    restorePassage(position);
    return true;
  }
  return false;
}

function restoreServerPosition(position) {
  const block = passageBlocks.find(node => node.id === position.block);
  if (!block) return;
  const source = passageOffsets.get(block);
  if (!source) return;
  const word = [...block.querySelectorAll('.word')]
    .find(entry => Number(entry.dataset.offset) === position.offset);
  const fraction = source.end === source.start ? 0
    : (position.offset - source.start) / (source.end - source.start);
  restorePassage({ block: position.block, surface: word?.dataset.surface, fraction });
}

function setTextSize(size) {
  textSize = Number.isInteger(size) && size >= 0 && size <= 4 ? size : 2;
  passage.dataset.textSize = String(textSize);
  smallerText.disabled = textSize === 0;
  largerText.disabled = textSize === 4;
}

function changeTextSize(step) {
  const size = textSize + step;
  if (size < 0 || size > 4) return;
  const position = visiblePosition();
  setTextSize(size);
  restorePassage(position);
  window.history.replaceState({ ...window.history.state, textSize }, '');
  rememberPosition();
}

smallerText.addEventListener('click', () => changeTextSize(-1));
largerText.addEventListener('click', () => changeTextSize(1));
setTextSize(window.history.state?.textSize);

window.history.scrollRestoration = 'manual';
window.addEventListener('pagehide', rememberPosition);
window.addEventListener('scroll', () => {
  if (positionUpdatePending) return;
  positionUpdatePending = true;
  window.setTimeout(() => {
    positionUpdatePending = false;
    rememberPosition();
  }, 400);
}, { passive: true });

function searchText(value) {
  return value.normalize('NFC').trim().toLocaleLowerCase();
}

async function showVocabularyLocation(location) {
  const index = chapters.findIndex(chapter => chapter.id === location.chapter);
  if (index < 0) return;
  vocabularyDialog.close();
  if (shownChapter !== location.chapter && !await chooseChapter(index)) return;
  const word = wordButtons.find(entry => entry.dataset.surface === location.surface);
  if (!word) return;
  word.focus({ preventScroll: true });
  word.scrollIntoView({ block: 'start' });
  await showLookup(word, true);
}

function renderVocabulary() {
  const reverse = studyEnabled && vocabularyDirection.value === 'base_to_source';
  const hideAnswers = studyEnabled && vocabularyAnswersHidden;
  const collator = new Intl.Collator(vocabularyLocale(reverse ? baseLanguage : sourceLanguage),
                                    { sensitivity: 'base', numeric: true });
  vocabularyToggle.setAttribute('aria-pressed', String(hideAnswers));
  document.querySelector('#vocabulary-filter-label').textContent = hideAnswers
    ? 'Find a prompt' : 'Find a word or meaning';
  const query = searchText(vocabularyFilter.value);
  const entries = vocabularyEntries.filter(entry => !studyEnabled || entry.state === 'to_practise');
  const matches = entries.map(entry => {
    const source = [entry.article, entry.lemma].filter(Boolean).join(' ');
    const base = entry.translation || entry.gloss || '';
    return { entry, prompt: reverse ? base : source, answer: reverse ? source : base,
             sortKey: reverse ? base : entry.lemma };
  }).filter(({ entry, prompt, answer }) => {
    const searchable = hideAnswers ? [prompt] : [prompt, answer, entry.gloss];
    return !query || searchable.some(value => value && searchText(value).includes(query));
  });
  matches.sort((a, b) => collator.compare(a.sortKey, b.sortKey));
  const visible = matches.slice(0, vocabularyLimit);
  moreVocabulary.hidden = visible.length >= matches.length;
  if (visible.length) {
    vocabularyStatus.textContent = 'Showing ' + visible.length + ' of ' + matches.length + ' entries.';
  } else {
    vocabularyStatus.textContent = entries.length ? 'No matching words or expressions.'
      : studyEnabled && vocabularyCorrected.checked ? 'No saved words or expressions with a corrected translation in this scope.'
      : studyEnabled ? 'No words or expressions marked To practise in this scope.'
      : 'Vocabulary review is pending for this selection.';
  }
  vocabularyList.replaceChildren(...visible.map(({ entry, prompt, answer }) => {
    const row = document.createElement('li');
    const term = textNode(entry.location ? 'button' : 'strong', prompt, 'vocabulary-term');
    if (entry.location) {
      term.type = 'button';
      term.title = 'Show in passage';
      term.setAttribute('aria-label', 'Show ' + prompt + ' in the passage');
      term.addEventListener('click', () => showVocabularyLocation(entry.location));
    }
    const termLanguage = entry.language || sourceLanguage;
    term.lang = reverse ? baseLanguage : termLanguage;
    row.append(term);
    if (!hideAnswers) {
      const meaning = textNode('span', answer, 'vocabulary-meaning');
      meaning.lang = reverse ? termLanguage : baseLanguage;
      row.append(meaning);
    }
    if (entry.kind === 'phrase') row.append(textNode('span', 'Expression', 'label'));
    if (entry.correction?.status === 'flagged') row.append(textNode('span', 'Flagged as wrong', 'label'));
    if (entry.correction?.status === 'corrected') row.append(textNode('span', 'Corrected', 'label'));
    if (studyEnabled && !hideAnswers) row.append(correctionButton(entry, vocabularyCorrected.checked ? entry.occurrence_id : null));
    if (studyEnabled) row.append(selectionControls(entry, null, () => {
      if (!vocabularyDialog.open || !vocabularyEntries.includes(entry)) return;
      renderVocabulary();
      vocabularyFilter.focus();
    }));
    return row;
  }));
}

async function loadVocabulary() {
  const version = ++vocabularyVersion;
  const wholeBook = vocabularyScope.value === 'all';
  const chapter = chapters.find(entry => entry.id === shownChapter);
  const title = wholeBook ? 'Whole-book vocabulary' : 'Chapter vocabulary · ' + chapter.label;
  vocabularyTitle.textContent = studyEnabled ? title + ' · To practise' : title;
  vocabularyLimit = vocabularyPageSize;
  vocabularyFilter.disabled = true;
  vocabularyDirection.disabled = true;
  vocabularyToggle.disabled = true;
  vocabularyEntries = [];
  moreVocabulary.hidden = true;
  vocabularyStatus.textContent = 'Loading vocabulary…';
  vocabularyList.replaceChildren();
  try {
    const scope = wholeBook ? 'all' : shownChapter;
    const filter = studyEnabled && vocabularyCorrected.checked ? '?corrected=1' : '';
    const result = await request('/api/vocabulary/' + encodeURIComponent(scope) + filter);
    if (version !== vocabularyVersion) return;
    vocabularyEntries = result.entries;
    vocabularyFilter.disabled = false;
    vocabularyDirection.disabled = false;
    vocabularyToggle.disabled = false;
    renderVocabulary();
  } catch (error) {
    if (version === vocabularyVersion) vocabularyStatus.textContent = error.message;
  }
}

function vocabularyLocale(language) {
  try {
    return language ? Intl.getCanonicalLocales(language) : undefined;
  } catch (error) {
    if (!(error instanceof RangeError)) throw error;
    return undefined;
  }
}

function openVocabulary(scope = 'chapter') {
  if (!shownChapter || vocabularyDialog.open) return;
  clearLookup();
  vocabularyFilter.value = '';
  document.querySelector('#vocabulary-study-options').hidden = !studyEnabled;
  vocabularyScope.value = scope;
  vocabularyDialog.showModal();
  return loadVocabulary();
}

chapterVocabulary.addEventListener('click', () => openVocabulary());

vocabularyScope.addEventListener('change', loadVocabulary);
vocabularyCorrected.addEventListener('change', loadVocabulary);
vocabularyDirection.addEventListener('change', () => {
  vocabularyLimit = vocabularyPageSize;
  renderVocabulary();
});
vocabularyToggle.addEventListener('click', () => {
  vocabularyAnswersHidden = !vocabularyAnswersHidden;
  renderVocabulary();
});
vocabularyFilter.addEventListener('input', () => {
  vocabularyLimit = vocabularyPageSize;
  renderVocabulary();
});
moreVocabulary.addEventListener('click', () => {
  vocabularyLimit += vocabularyPageSize;
  renderVocabulary();
});
document.querySelector('#close-vocabulary').addEventListener('click', () => vocabularyDialog.close());
vocabularyDialog.addEventListener('close', () => { vocabularyVersion += 1; });


const correctionDialog = document.querySelector('#correction');
const correctionMessage = document.querySelector('#correction-message');
const correctionChoice = document.querySelector('#correction-occurrence');
const correctionMore = document.querySelector('#correction-more');
const correctionContext = document.querySelector('#correction-context');
const correctionOriginal = document.querySelector('#correction-original');
const correctionTranslation = document.querySelector('#correction-translation');
const correctionPractice = document.querySelector('#correction-practice');
const correctionConfirm = document.querySelector('#correction-confirm');
const correctionAnswer = document.querySelector('#correction-answer');
const correctionArticle = document.querySelector('#correction-article');
const correctionGender = document.querySelector('#correction-gender');
let correctionState = null;
let correctionEpoch = 0;

function correctionButton(entry, occurrence = null) {
  const button = textNode('button', 'Edit');
  button.type = 'button';
  button.setAttribute('aria-label', 'Edit translation for ' + entry.lemma);
  button.setAttribute('aria-haspopup', 'dialog');
  button.addEventListener('click', () => openCorrection(entry, occurrence));
  return button;
}

function renderCorrection() {
  const state = correctionState;
  const occurrence = state?.occurrences.find(item => item.occurrence_id === correctionChoice.value);
  correctionContext.replaceChildren();
  if (!occurrence) return;
  correctionContext.lang = occurrence.context.language || sourceLanguage;
  correctionContext.dir = occurrence.context.direction || 'auto';
  for (const segment of occurrence.context.segments) {
    correctionContext.append(segment.highlight ? textNode('mark', segment.text) : document.createTextNode(segment.text));
  }
  const original = occurrence.original_translation || occurrence.original_gloss || 'No translation';
  const stateLabel = { original: '', flagged: ' · Flagged as wrong', corrected: ' · Corrected' };
  correctionOriginal.textContent = 'Original translation · ' + original + stateLabel[occurrence.status]
    + (occurrence.practice_paused ? ' · Practice paused' : '');
  correctionTranslation.value = occurrence.status === 'corrected' ? occurrence.translation : '';
  correctionPractice.hidden = !occurrence.practice;
  correctionConfirm.checked = !!occurrence.practice && occurrence.status === 'corrected'
    && occurrence.practice_paused === false;
  if (occurrence.practice) {
    const practice = occurrence.practice;
    correctionAnswer.value = practice.form || '';
    correctionArticle.value = practice.article || '';
    correctionAnswer.required = !!practice.form;
    correctionArticle.required = !!practice.article_required;
    correctionArticle.hidden = !(practice.article_allowed ?? (practice.article_required || practice.article));
    document.querySelector('#correction-article-label').hidden = correctionArticle.hidden;
    correctionGender.required = !!practice.gender_required;
    correctionGender.hidden = !practice.gender_options?.length;
    document.querySelector('#correction-gender-label').hidden = correctionGender.hidden;
    correctionGender.replaceChildren();
    const empty = textNode('option', 'Choose gender'); empty.value = ''; correctionGender.append(empty);
    for (const gender of practice.gender_options || []) {
      const option = textNode('option', gender); option.value = gender; correctionGender.append(option);
    }
    correctionGender.value = practice.gender || '';
  }
}

async function loadCorrectionPage(offset = null) {
  const state = correctionState;
  const epoch = correctionEpoch;
  const query = new URLSearchParams();
  if (state.exact) query.set('occurrence', state.exact);
  else query.set('chapter', state.scope);
  if (offset !== null) query.set('offset', String(offset));
  correctionMessage.textContent = 'Loading passages…';
  try {
    const result = await request('/api/correction-occurrences/' + encodeURIComponent(state.entry.kind) + '/' + encodeURIComponent(state.entry.id) + '?' + query);
    if (epoch !== correctionEpoch) return;
    const selected = correctionChoice.value;
    for (const occurrence of result.occurrences || []) {
      if (state.occurrences.some(item => item.occurrence_id === occurrence.occurrence_id)) continue;
      state.occurrences.push(occurrence);
      const passage = occurrence.context.segments.map(segment => segment.text).join('').trim();
      const excerpt = passage.length > 72 ? passage.slice(0, 72) + '…' : passage;
      const option = textNode('option', occurrence.label + (excerpt ? ' · ' + excerpt : ''));
      option.value = occurrence.occurrence_id;
      correctionChoice.append(option);
    }
    state.next = result.next_offset;
    correctionMore.hidden = state.next == null;
    if (state.occurrences.length && !correctionChoice.value) correctionChoice.value = state.occurrences[0].occurrence_id;
    correctionMessage.textContent = state.occurrences.length ? '' : 'No passages available.';
    if (!selected) renderCorrection();
  } catch (error) {
    if (epoch === correctionEpoch) correctionMessage.textContent = error.message;
  }
}

function openCorrection(entry, exact = null) {
  correctionEpoch += 1;
  correctionState = {entry, exact, scope: vocabularyScope.value === 'all' ? 'all' : shownChapter, occurrences: [], next: null};
  correctionChoice.replaceChildren();
  correctionContext.replaceChildren();
  correctionOriginal.textContent = '';
  correctionTranslation.value = '';
  correctionPractice.hidden = true;
  correctionMore.hidden = true;
  correctionDialog.showModal();
  return loadCorrectionPage();
}

async function saveCorrection(action) {
  const state = correctionState;
  const occurrence = state?.occurrences.find(item => item.occurrence_id === correctionChoice.value);
  if (!occurrence || state.saving) return;
  const translation = action === 'replace' ? correctionTranslation.value.trim() : null;
  if (action === 'replace' && !translation) { correctionMessage.textContent = 'Enter a replacement translation.'; return; }
  let answer = null;
  if (action === 'replace' && occurrence.practice && correctionConfirm.checked) {
    answer = {form: correctionAnswer.value.trim(), article: correctionArticle.value.trim() || null, gender: correctionGender.value || null};
    if (!answer.form || (occurrence.practice.article_required && !answer.article) || (occurrence.practice.gender_required && !answer.gender)) {
      correctionMessage.textContent = 'Complete the required practice answer fields.'; return;
    }
  }
  const epoch = correctionEpoch;
  state.saving = true;
  correctionMessage.textContent = 'Saving…';
  try {
    await request('/api/correction', {method: 'PUT', headers: {'Content-Type': 'application/json'}, body: JSON.stringify({
      kind: state.entry.kind, id: state.entry.id, occurrence_id: occurrence.occurrence_id,
      token: occurrence.token, revision: occurrence.revision, action, translation, answer,
    })});
    if (epoch !== correctionEpoch) return;
    correctionDialog.close();
    if (vocabularyDialog.open) {
      await loadVocabulary();
      document.querySelector('#close-vocabulary').focus();
    } else if (displayed) {
      const word = displayed;
      await showLookup(word, true);
      word.focus();
    }
  } catch (error) {
    if (epoch === correctionEpoch) correctionMessage.textContent = error.message;
  } finally {
    state.saving = false;
  }
}
correctionConfirm.addEventListener('change', () => {
  const current = correctionState?.occurrences.find(item => item.occurrence_id === correctionChoice.value);
  // Suggest the replacement as the practice form and leave the final choice to the learner.
  if (correctionConfirm.checked && current?.practice
      && correctionAnswer.value === current.practice.form && correctionTranslation.value.trim()) {
    correctionAnswer.value = correctionTranslation.value.trim();
  }
});
correctionChoice.addEventListener('change', renderCorrection);
correctionMore.addEventListener('click', () => loadCorrectionPage(correctionState.next));
document.querySelector('#correction-close').addEventListener('click', () => correctionDialog.close());
correctionDialog.addEventListener('close', () => { correctionEpoch += 1; correctionState = null; });
for (const action of ['replace', 'flag', 'undo']) {
  document.querySelector('#correction-' + action).addEventListener('click', () => saveCorrection(action));
}

let viewportWidth = window.innerWidth;
let widthUpdatePending = false;
window.addEventListener('resize', () => {
  if (viewportWidth === window.innerWidth) return;
  viewportWidth = window.innerWidth;
  if (widthUpdatePending) return;
  widthUpdatePending = true;
  window.setTimeout(() => {
    widthUpdatePending = false;
    if (shownChapter && !linkHistory.length) restorePosition(shownChapter);
  }, 120);
});

async function showChapter(index, scroll = true) {
  if (!chapters[index]) return;
  shownChapter = null;
  chapterVocabulary.disabled = true;
  if (vocabularyDialog.open) vocabularyDialog.close();
  const version = ++chapterVersion;
  clearLookup();
  const chapter = chapters[index];
  chapterSelect.selectedIndex = index;
  previous.disabled = index === 0;
  next.disabled = index + 1 === chapters.length;
  chapterTitle.textContent = chapter.label;
  coverage.textContent = 'Loading chapter…';
  passage.replaceChildren();
  try {
    const result = await request('/api/chapters/' + encodeURIComponent(chapter.id));
    if (version !== chapterVersion) return;
    wordButtons = [];
    passageBlocks = [];
    passage.replaceChildren(renderPassage(result.blocks));
    shownChapter = chapter.id;
    chapterVocabulary.disabled = false;
    coverage.textContent = message[chapter.status];
    if (scroll) window.scrollTo(0, 0);
    return true;
  } catch (error) {
    if (version === chapterVersion) coverage.textContent = error.message;
  }
}

function makeLink(link) {
  if (link.external_url) {
    if (!/^(?:https?:\/\/|mailto:)/i.test(link.external_url)) return null;
    const external = textNode('a', '↗', 'book-link');
    external.href = link.external_url;
    external.target = '_blank';
    external.rel = 'noreferrer noopener';
    external.setAttribute('aria-label', 'Open external link');
    external.title = 'Open external link';
    return external;
  }
  const control = textNode('button', '↗', 'book-link');
  control.type = 'button';
  const label = link.noteref ? 'Read footnote' : 'Follow book link';
  control.setAttribute('aria-label', label);
  control.title = label;
  control.addEventListener('click', async () => {
    const destination = chapters.findIndex(chapter => chapter.id === link.chapter);
    if (destination < 0) return;
    const controls = [...passage.querySelectorAll('.book-link')];
    linkHistory.push({
      chapter: chapterSelect.selectedIndex,
      control: controls.indexOf(control),
      scroll: window.scrollY,
    });
    returnLink.hidden = false;
    const moved = destination === chapterSelect.selectedIndex || await showChapter(destination, false);
    if (!moved) return;
    clearLookup();
    const block = document.getElementById(link.block);
    if (!block) return;
    const anchor = block.querySelector(`[data-anchor="${link.offset}"]`) || block;
    block.focus({ preventScroll: true });
    anchor.scrollIntoView({ block: 'start' });
  });
  return control;
}

returnLink.addEventListener('click', async () => {
  const entry = linkHistory.pop();
  returnLink.hidden = linkHistory.length === 0;
  if (!entry) return;
  const moved = entry.chapter === chapterSelect.selectedIndex || await showChapter(entry.chapter, false);
  if (!moved) return;
  clearLookup();
  passage.querySelectorAll('.book-link')[entry.control]?.focus({ preventScroll: true });
  window.scrollTo(0, entry.scroll);
});

function chapterFromAddress() {
  const id = new URLSearchParams(window.location.search).get('chapter');
  const index = chapters.findIndex(chapter => chapter.id === id);
  if (index >= 0) return index;
  return Math.max(0, chapters.findIndex(chapter => chapter.status !== 'pending'));
}

async function chooseChapter(index, updateAddress = true) {
  if (updateAddress) rememberPosition();
  linkHistory.length = 0;
  returnLink.hidden = true;
  if (!await showChapter(index)) return;
  if (!updateAddress) {
    setTextSize(window.history.state?.textSize);
    restorePosition(chapters[index].id);
    rememberPosition();
    return true;
  }
  const address = bookPath + '?chapter=' + encodeURIComponent(chapters[index].id);
  if (window.location.pathname + window.location.search !== address) {
    window.history.pushState({ textSize }, '', address);
  }
  rememberPosition();
  return true;
}

window.addEventListener('popstate', () => chooseChapter(chapterFromAddress(), false));
chapterSelect.addEventListener('change', () => chooseChapter(chapterSelect.selectedIndex));
previous.addEventListener('click', () => chooseChapter(chapterSelect.selectedIndex - 1));
next.addEventListener('click', () => chooseChapter(chapterSelect.selectedIndex + 1));

let chapterSwipe = null;

function hasSelection() {
  return window.getSelection()?.isCollapsed === false;
}

passage.addEventListener('pointerdown', event => {
  if (event.pointerType !== 'touch' || !event.isPrimary) return;
  if (event.clientX < 24 || window.innerWidth - event.clientX < 24 || hasSelection()
      || panel.classList.contains('open')
      || event.target.closest('button:not(.word), a, input, select, textarea, [contenteditable], .table-scroll, img')) {
    return;
  }
  chapterSwipe = {
    pointer: event.pointerId, x: event.clientX, y: event.clientY, started: event.timeStamp,
  };
});

window.addEventListener('pointerdown', event => {
  if (event.pointerType === 'touch' && !event.isPrimary) chapterSwipe = null;
});

window.addEventListener('pointercancel', event => {
  if (chapterSwipe?.pointer === event.pointerId) chapterSwipe = null;
});

window.addEventListener('pointermove', event => {
  if (chapterSwipe?.pointer !== event.pointerId) return;
  const x = Math.abs(event.clientX - chapterSwipe.x);
  const y = Math.abs(event.clientY - chapterSwipe.y);
  if (y > 18 && y > x) chapterSwipe = null;
});

window.addEventListener('pointerup', event => {
  if (chapterSwipe?.pointer !== event.pointerId) return;
  const start = chapterSwipe;
  chapterSwipe = null;
  const dx = event.clientX - start.x;
  const dy = event.clientY - start.y;
  if (event.timeStamp - start.started > 550 || hasSelection()
      || Math.abs(dx) < 64 || Math.abs(dx) < 1.75 * Math.abs(dy)) {
    return;
  }
  const index = chapterSelect.selectedIndex + (dx < 0 ? 1 : -1);
  if (chapters[index]) chooseChapter(index);
});

passage.addEventListener('pointerover', event => {
  if (event.pointerType !== 'mouse' || pinned) return;
  const word = event.target.closest('.word');
  if (!word || word.contains(event.relatedTarget)) return;
  clearTimeout(hoverTimer);
  hoverTimer = setTimeout(() => showLookup(word), 110);
});
passage.addEventListener('pointerout', event => {
  const word = event.target.closest('.word');
  if (word && !word.contains(event.relatedTarget)) clearTimeout(hoverTimer);
});
passage.addEventListener('click', event => {
  if (hasSelection()) return;
  const word = event.target.closest('.word');
  if (!word) return;
  if (pinned === word) clearLookup();
  else showLookup(word, true);
});

function tabStop(word) {
  const current = passage.querySelector('.word[tabindex="0"]');
  if (current && current !== word) current.tabIndex = -1;
  word.tabIndex = 0;
}

passage.addEventListener('focusin', event => {
  const word = event.target.closest('.word');
  if (word) tabStop(word);
});
passage.addEventListener('keydown', event => {
  const word = event.target.closest('.word');
  if (!word) return;
  if (event.key === 'Tab' && !event.shiftKey && word === pinned) {
    event.preventDefault();
    dismiss.focus();
    return;
  }
  if (event.key !== 'ArrowRight' && event.key !== 'ArrowLeft') return;
  const step = event.key === 'ArrowRight' ? 1 : -1;
  const intended = wordButtons[wordButtons.indexOf(word) + step];
  if (!intended) return;
  event.preventDefault();
  intended.focus();
  if (pinned) showLookup(intended, true);
});

function closeLookup() {
  const returnTo = pinned || displayed;
  const wasInPanel = panel.contains(document.activeElement);
  clearLookup();
  if (wasInPanel) returnTo?.focus();
}

panel.addEventListener('keydown', event => {
  if (event.key === 'Tab' && event.shiftKey && event.target === dismiss && pinned) {
    event.preventDefault();
    pinned.focus();
  }
});

document.addEventListener('click', event => {
  if (panel.classList.contains('open') && !panel.contains(event.target)
      && !vocabularyDialog.contains(event.target) && !correctionDialog.contains(event.target) && !event.target.closest('.word')) {
    closeLookup();
  }
});

dismiss.addEventListener('click', closeLookup);
document.addEventListener('keydown', event => {
  if (event.key === 'Escape' && !correctionDialog.open && panel.classList.contains('open')) closeLookup();
});

request('/api/book').then(async book => {
  chapters = book.chapters;
  positionScope = book.position_scope;
  studyEnabled = book.study_enabled === true;
  const showPractice = book.practice_enabled
    ? setupPractice(book, () => shownChapter, openVocabulary, bookPath)
    : null;
  overview.href = bookPath;
  overview.hidden = !studyEnabled;
  document.querySelector('.mode').hidden = studyEnabled;
  sourceLanguage = book.source_language;
  baseLanguage = book.base_language;
  passage.lang = sourceLanguage;
  title.textContent = book.title || 'EPUB reader';
  document.title = title.textContent + ' · EPUB reader';
  for (const chapter of chapters) {
    const suffix = { complete: '', partial: ' · partial', pending: ' · pending' };
    chapterSelect.append(new Option(chapter.label + suffix[chapter.status]));
  }
  const saved = studyEnabled ? await request('/api/position').catch(() => null) : null;
  const action = new URLSearchParams(window.location.search);
  let index = chapterFromAddress();
  if (saved && !action.has('chapter') && !window.history.state?.reading) {
    const savedIndex = chapters.findIndex(chapter => chapter.id === saved.chapter);
    if (savedIndex >= 0) {
      index = savedIndex;
      window.history.replaceState({ ...window.history.state, textSize }, '',
                                  bookPath + '?chapter=' + encodeURIComponent(saved.chapter));
    }
  }
  if (await showChapter(index, false) && !restorePosition(chapters[index].id)
      && saved?.chapter === chapters[index].id) {
    restoreServerPosition(saved);
  }
  if (action.get('practice') === 'all') showPractice?.('all');
  if (action.get('vocabulary') === 'all') await openVocabulary('all');
}).catch(error => {
  coverage.textContent = error.message;
});
