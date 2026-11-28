'use strict';

function setupPractice(book, currentChapter, openVocabulary, bookPath = '/') {
  const get = id => document.getElementById('practice-' + id);
  const open = get('open');
  const close = get('close');
  const dialog = document.getElementById('practice');
  const setup = get('setup');
  const direction = get('direction');
  const options = get('options');
  const next = get('next');
  const extra = get('extra');
  const retry = get('retry');
  const vocabulary = get('vocabulary');
  const card = get('card');
  const status = get('status');
  const answer = get('answer');
  const text = get('text');
  const gender = get('gender');
  const context = get('context');
  let session = null;
  let attempt = null;
  let pendingSubmit = null;
  let requestVersion = 0;
  let busy = false;

  const from = book.source_language.toUpperCase();
  const to = book.base_language.toUpperCase();
  direction.append(new Option(from + ' → ' + to, 'source_to_base'),
                   new Option(to + ' → ' + from, 'base_to_source'));
  open.hidden = false;

  function reset() {
    requestVersion += 1;
    busy = false;
    session = null;
    attempt = null;
    pendingSubmit = null;
    setup.hidden = false;
    card.hidden = true;
    options.hidden = next.hidden = extra.hidden = retry.hidden = vocabulary.hidden = true;
    answer.hidden = true;
    status.textContent = '';
  }

  async function call(route, body, onSuccess, onError = null) {
    if (busy) return;
    busy = true;
    const version = ++requestVersion;
    status.textContent = 'Loading…';
    try {
      const response = await fetch(bookPath + 'api/practice/' + route, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify(body),
      });
      const result = await response.json();
      if (version !== requestVersion) return;
      if (!response.ok) {
        const error = new Error(result.error || 'Practice is unavailable.');
        error.httpStatus = response.status;
        throw error;
      }
      busy = false;
      status.textContent = '';
      onSuccess(result);
    } catch (error) {
      if (version === requestVersion) {
        busy = false;
        status.textContent = error.message;
        if (onError) onError(error);
      }
    }
  }

  function showCard(result) {
    next.hidden = true;
    next.textContent = 'Next';
    extra.hidden = true;
    vocabulary.hidden = true;
    options.hidden = false;
    const item = result.card;
    attempt = item?.attempt_id || null;
    card.hidden = !item;
    answer.hidden = !item;
    if (!item) {
      if (result.next_due_at) {
        status.textContent = 'Next review ' + new Date(result.next_due_at).toLocaleString();
        next.textContent = 'Check for due cards';
        next.hidden = false;
      } else {
        status.textContent = 'No words or expressions in this practice pool.';
        vocabulary.hidden = false;
      }
      extra.hidden = !result.extra_practice_available;
      return;
    }
    get('prompt').textContent = item.prompt.text;
    get('cue').textContent = item.prompt.cue || '';
    context.replaceChildren(...item.context.map(value => {
      const paragraph = document.createElement('p');
      paragraph.textContent = value;
      paragraph.lang = book.source_language;
      return paragraph;
    }));
    text.lang = item.input_language;
    text.value = '';
    const choices = item.gender_options || [];
    get('gender-field').hidden = choices.length === 0;
    gender.required = choices.length > 0;
    gender.replaceChildren(new Option('Choose gender', ''), ...choices.map(value =>
      new Option(value.replaceAll('_', ' '), value)));
    text.focus();
  }

  function getNext(isExtra = false) {
    return call('next', { session_id: session, extra: isExtra }, showCard);
  }

  function sendPendingSubmit() {
    if (!pendingSubmit || busy) return;
    retry.hidden = true;
    return call('submit', pendingSubmit, result => {
      pendingSubmit = null;
      attempt = null;
      answer.hidden = true;
      next.hidden = false;
      let feedback = result.status === 'correct' ? 'Correct.'
        : result.status === 'cancelled' ? 'This card was cancelled because its state changed.'
        : !result.expected ? 'Skipped.'
        : 'Expected ' + result.expected + (result.expected_gender
          ? ' (' + result.expected_gender.replaceAll('_', ' ') + ')' : '') + '.';
      status.textContent = feedback;
      next.focus();
    }, error => {
      if (error.httpStatus === 400) {
        pendingSubmit = null;
        answer.hidden = false;
        text.focus();
        return;
      }
      status.textContent += ' Retry the same submission.';
      retry.hidden = false;
      retry.focus();
    });
  }

  function submit(outcome) {
    if (!attempt || pendingSubmit || busy) return;
    pendingSubmit = {
      attempt_id: attempt, operation_id: crypto.randomUUID(),
      answer: text.value, gender: gender.value || null, outcome,
    };
    answer.hidden = true;
    return sendPendingSubmit();
  }

  function show(scope = 'chapter') {
    get('scope').value = scope;
    reset();
    dialog.showModal();
  }
  open.addEventListener('click', () => show());
  close.addEventListener('click', () => dialog.close());
  dialog.addEventListener('close', reset);
  options.addEventListener('click', reset);
  setup.addEventListener('submit', event => {
    event.preventDefault();
    call('session', {
      chapter: get('scope').value === 'all' ? null : currentChapter(),
      direction: direction.value, pool: get('pool').value, mode: get('mode').value,
    }, result => {
      session = result.session_id;
      setup.hidden = true;
      options.hidden = false;
      next.hidden = false;
      getNext();
    });
  });
  answer.addEventListener('submit', event => {
    event.preventDefault();
    submit('answer');
  });
  get('reveal').addEventListener('click', () => submit('reveal'));
  get('skip').addEventListener('click', () => submit('skip'));
  next.addEventListener('click', () => getNext());
  extra.addEventListener('click', () => getNext(true));
  retry.addEventListener('click', sendPendingSubmit);
  vocabulary.addEventListener('click', () => {
    dialog.close();
    openVocabulary(get('scope').value);
  });
  return show;
}
