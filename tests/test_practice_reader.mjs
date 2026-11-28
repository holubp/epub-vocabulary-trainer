import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import test from 'node:test';
import vm from 'node:vm';

const code = readFileSync(new URL('../epub_vocab/web/practice.js', import.meta.url), 'utf8');
const flush = () => new Promise(resolve => setImmediate(resolve));

test('typed practice changes state from setup to a masked card and feedback', async () => {
  const nodes = new Map();
  const requests = [];
  function node() {
    return {
      hidden: false, value: '', children: [], listeners: new Map(),
      addEventListener(name, handler) { this.listeners.set(name, handler); },
      append(...children) { this.children.push(...children); },
      replaceChildren(...children) { this.children = children; },
      showModal() { this.open = true; },
      close() { this.open = false; },
      focus() {},
    };
  }
  const document = {
    getElementById(id) {
      if (!nodes.has(id)) nodes.set(id, node());
      return nodes.get(id);
    },
    createElement: node,
  };
  const replies = {
    session: { session_id: 'session-1' },
    next: { card: {
      attempt_id: 'attempt-1', prompt: { text: 'postavit', cue: '' },
      context: ['[…] im Hof […].'], input_language: 'de',
    } },
    submit: { status: 'incorrect', expected: 'aufbauen', expected_gender: null },
  };
  async function fetch(url, options) {
    const route = url.split('/').at(-1);
    requests.push([route, JSON.parse(options.body)]);
    return { ok: true, json: async () => replies[route] };
  }
  const app = vm.createContext({
    document, fetch, Option: class {}, crypto: { randomUUID: () => 'operation-1' },
  });
  vm.runInContext(code, app);
  app.setupPractice({ source_language: 'de', base_language: 'cs' }, () => 'c00017');
  const get = name => document.getElementById('practice-' + name);
  get('open').listeners.get('click')();
  get('scope').value = 'chapter';
  get('direction').value = 'base_to_source';
  get('pool').value = 'saved';
  get('mode').value = 'random';
  get('setup').listeners.get('submit')({ preventDefault() {} });
  await flush();
  assert.deepEqual(requests, [
    ['session', { chapter: 'c00017', direction: 'base_to_source', pool: 'saved', mode: 'random' }],
    ['next', { session_id: 'session-1', extra: false }],
  ]);
  assert.equal(get('prompt').textContent, 'postavit');
  assert.equal(get('context').children[0].textContent, '[…] im Hof […].');
  assert.equal(get('gender-field').hidden, true);
  assert.doesNotMatch(get('status').textContent, /aufbauen/);

  get('text').value = 'aufstellen';
  get('answer').listeners.get('submit')({ preventDefault() {} });
  await flush();
  assert.deepEqual(requests.at(-1), ['submit', {
    attempt_id: 'attempt-1', operation_id: 'operation-1', answer: 'aufstellen', gender: null, outcome: 'answer',
  }]);
  assert.equal(get('status').textContent, 'Expected aufbauen.');
  assert.equal(get('next').hidden, false);
});

function practiceHarness(fetch, bookPath) {
  const nodes = new Map();
  const node = () => ({
    hidden: false, disabled: false, value: '', children: [], listeners: new Map(),
    addEventListener(name, handler) { this.listeners.set(name, handler); },
    append(...items) { this.children.push(...items); },
    replaceChildren(...items) { this.children = items; },
    showModal() { this.open = true; },
    close() { this.open = false; this.listeners.get('close')?.(); },
    focus() {},
  });
  const document = {
    getElementById(id) { if (!nodes.has(id)) nodes.set(id, node()); return nodes.get(id); },
    createElement: node,
  };
  let uuid = 0;
  const app = vm.createContext({ document, fetch, Option: class {}, crypto: { randomUUID: () => `op-${++uuid}` } });
  vm.runInContext(code, app);
  let vocabularyOpened = 0;
  const openScope = app.setupPractice({ source_language: 'de', base_language: 'cs' },
                                      () => 'c1', () => vocabularyOpened++, bookPath);
  const get = id => document.getElementById('practice-' + id);
  const click = id => get(id).listeners.get('click')();
  const send = id => get(id).listeners.get('submit')({ preventDefault() {} });
  return { get, click, send, openScope, vocabularyOpened: () => vocabularyOpened };
}

const sampleCard = { attempt_id: 'a1', prompt: { text: 'Wort' }, context: [], input_language: 'cs' };

test('ambiguous submission failure retries the exact original operation and answer', async () => {
  const submits = [];
  const fetch = async (url, options) => {
    const route = url.split('/').at(-1);
    const body = JSON.parse(options.body);
    if (route === 'submit') {
      submits.push(body);
      if (submits.length === 1) throw new Error('Connection lost');
      return { ok: true, json: async () => ({ status: 'correct' }) };
    }
    return { ok: true, json: async () => route === 'session' ? { session_id: 's1' } : { card: sampleCard } };
  };
  const h = practiceHarness(fetch);
  h.click('open'); h.send('setup'); await flush();
  h.get('text').value = 'original'; h.send('answer'); await flush();
  assert.equal(h.get('retry').hidden, false);
  assert.equal(h.get('answer').hidden, true);
  h.get('text').value = 'changed';
  h.click('reveal');
  assert.equal(submits.length, 1);
  h.click('retry'); await flush();
  assert.deepEqual(submits[1], submits[0]);
  assert.equal(h.get('retry').hidden, true);
  assert.equal(h.get('status').textContent, 'Correct.');
});

test('adaptive waiting can check again and empty pool opens chapter vocabulary', async () => {
  let nextCalls = 0;
  const fetch = async url => ({ ok: true, json: async () => {
    if (url.endsWith('/session')) return { session_id: 's1' };
    return ++nextCalls === 1 ? { card: null, next_due_at: '2030-01-01T00:00:00Z' } : { card: null };
  } });
  const h = practiceHarness(fetch);
  h.click('open'); h.send('setup'); await flush();
  assert.equal(h.get('next').hidden, false);
  assert.equal(h.get('next').textContent, 'Check for due cards');
  h.click('next'); await flush();
  assert.equal(nextCalls, 2);
  assert.equal(h.get('vocabulary').hidden, false);
  h.click('vocabulary');
  assert.equal(h.vocabularyOpened(), 1);
});

test('reset after a lost response cannot retry the old attempt in a new session', async () => {
  const submits = [];
  let session = 0;
  const fetch = async (url, options) => {
    const route = url.split('/').at(-1);
    if (route === 'submit') {
      submits.push(JSON.parse(options.body));
      if (submits.length === 1) throw new Error('Connection lost');
      return { ok: true, json: async () => ({ status: 'correct' }) };
    }
    if (route === 'session') return { ok: true, json: async () => ({ session_id: `s${++session}` }) };
    return { ok: true, json: async () => ({ card: { ...sampleCard, attempt_id: `a${session}` } }) };
  };
  const h = practiceHarness(fetch);
  h.click('open'); h.send('setup'); await flush();
  h.send('answer'); await flush();
  h.click('options');
  assert.equal(h.get('retry').hidden, true);
  h.send('setup'); await flush();
  h.get('text').value = 'new answer'; h.send('answer'); await flush();
  assert.equal(submits[1].attempt_id, 'a2');
  assert.equal(submits[1].operation_id, 'op-2');
  assert.equal(submits[1].answer, 'new answer');
});

test('a definitive JSON 400 restores editing and permits a new submission', async () => {
  const submissions = [];
  const fetch = async (url, options) => {
    const route = url.split('/').at(-1);
    if (route === 'submit') {
      submissions.push(JSON.parse(options.body));
      return submissions.length === 1
        ? { ok: false, status: 400, json: async () => ({ error: 'Answer too long.' }) }
        : { ok: true, json: async () => ({ status: 'correct' }) };
    }
    return { ok: true, json: async () => route === 'session' ? { session_id: 's1' } : { card: sampleCard } };
  };
  const h = practiceHarness(fetch);
  h.click('open'); h.send('setup'); await flush();
  h.get('text').value = 'too long'; h.send('answer'); await flush();
  assert.equal(h.get('answer').hidden, false);
  assert.equal(h.get('retry').hidden, true);
  assert.match(h.get('status').textContent, /Answer too long/);
  h.get('text').value = 'short'; h.send('answer'); await flush();
  assert.equal(submissions[1].attempt_id, submissions[0].attempt_id);
  assert.notEqual(submissions[1].operation_id, submissions[0].operation_id);
  assert.equal(submissions[1].answer, 'short');
  assert.equal(h.get('status').textContent, 'Correct.');
});

for (const failure of ['500', 'invalid JSON on 400']) {
  test(`${failure} retains the original submission for retry`, async () => {
    const submissions = [];
    const fetch = async (url, options) => {
      const route = url.split('/').at(-1);
      if (route === 'submit') {
        submissions.push(JSON.parse(options.body));
        if (submissions.length > 1) return { ok: true, json: async () => ({ status: 'correct' }) };
        return failure === '500'
          ? { ok: false, status: 500, json: async () => ({ error: 'Server error' }) }
          : { ok: false, status: 400, json: async () => { throw new Error('Invalid response'); } };
      }
      return { ok: true, json: async () => route === 'session' ? { session_id: 's1' } : { card: sampleCard } };
    };
    const h = practiceHarness(fetch);
    h.click('open'); h.send('setup'); await flush();
    h.get('text').value = 'original'; h.send('answer'); await flush();
    assert.equal(h.get('answer').hidden, true);
    assert.equal(h.get('retry').hidden, false);
    h.click('retry'); await flush();
    assert.deepEqual(submissions[1], submissions[0]);
  });
}

test('the overview opens a whole-book session under the original book path', async () => {
  const requests = [];
  const h = practiceHarness(async (url, options) => {
    requests.push([url, JSON.parse(options.body)]);
    return { ok: true, json: async () => ({ session_id: 'session', card: null }) };
  }, '/books/id/');
  h.openScope('all');
  assert.equal(h.get('scope').value, 'all');
  h.get('direction').value = 'source_to_base';
  h.get('pool').value = 'saved';
  h.get('mode').value = 'random';
  h.send('setup');
  await flush();
  assert.deepEqual(requests[0], ['/books/id/api/practice/session', {
    chapter: null, direction: 'source_to_base', pool: 'saved', mode: 'random',
  }]);
});
