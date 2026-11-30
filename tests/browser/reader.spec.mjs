import { test, expect } from '@playwright/test';
import { spawn } from 'node:child_process';
import { delimiter } from 'node:path';
import { createInterface } from 'node:readline';
import { fileURLToPath } from 'node:url';

// Run from the repository root; only authored, temporary fixtures are used.
const launcher = fileURLToPath(new URL('./fixture.py', import.meta.url));
async function serve(mode) {
  const proc = spawn(process.env.PYTHON || 'python', [launcher, mode], {
    cwd: process.cwd(),
    env: {
      ...process.env,
      PYTHONDONTWRITEBYTECODE: '1',
      PYTHONPATH: [process.cwd(), process.env.PYTHONPATH].filter(Boolean).join(delimiter),
    },
    stdio: ['pipe', 'pipe', 'inherit'],
  });
  const lines = createInterface({ input: proc.stdout });
  const closed = new Promise(resolve => proc.once('close', resolve));
  const close = async () => {
    proc.stdin.end();
    await closed;
  };
  try {
    const address = await Promise.race([
      new Promise(resolve => lines.once('line', resolve)),
      new Promise((_, reject) => proc.once('error', reject)),
      closed.then(code => { throw new Error(`fixture exited ${code}`); }),
    ]);
    if (!address.startsWith('http://127.0.0.1:')) throw new Error(`bad fixture address: ${address}`);
    return { address, close };
  } catch (error) {
    await close();
    throw error;
  }
}
async function open(page, mode, use) {
  const server = await serve(mode);
  try {
    await page.goto(server.address + (mode === 'study' ? '?read=1' : ''));
    await expect(page.locator('#passage .word').first()).toBeVisible();
    await use(server.address);
  } finally { await server.close(); }
}
const word = (page, id) => page.locator(`.word[data-surface="${id}"]`);

test('a word and its terminal period wrap onto the next line together', async ({ page }) => {
  await open(page, 'study', async () => {
    const particle = word(page, 's7');
    await expect(particle).toHaveText('auf');
    const lines = await particle.evaluate(node => {
      const cluster = node.parentElement.cloneNode(true);
      const paragraph = document.createElement('p');
      const leading = document.createTextNode('x ');
      paragraph.append(leading, cluster);
      document.querySelector('#passage').append(paragraph);
      try {
        const word = cluster.querySelector('.word');
        const leadingRange = document.createRange();
        leadingRange.setStart(leading, 0);
        leadingRange.setEnd(leading, 1);
        const period = document.createRange();
        period.selectNodeContents(cluster.lastChild);
        const current = word.getBoundingClientRect();
        const periodWidth = period.getBoundingClientRect().width;
        paragraph.style.inlineSize = (current.right - paragraph.getBoundingClientRect().left + periodWidth / 2) + 'px';
        const wordLine = word.getBoundingClientRect();
        const periodLine = period.getBoundingClientRect();
        return {
          moved: wordLine.top > leadingRange.getBoundingClientRect().bottom,
          onSameLine: periodLine.top < wordLine.bottom && periodLine.bottom > wordLine.top,
          text: cluster.textContent,
        };
      } finally {
        paragraph.remove();
      }
    });
    expect(lines).toEqual({ moved: true, onSameLine: true, text: 'auf.' });
  });
});

test('hover previews and pinning keeps the split verb while hovering another word', async ({ page }) => {
  await page.setViewportSize({ width: 1280, height: 800 });
  await open(page, 'study', async () => {
    await word(page, 's1').hover();
    await expect(page.locator('#lookup')).toContainText('aufbauen');
    await word(page, 's1').click();
    await expect(word(page, 's7')).toHaveClass(/related/);
    await word(page, 's5').hover();
    await expect(page.locator('#lookup')).toContainText('aufbauen');
    await expect(word(page, 's1')).toHaveAttribute('aria-expanded', 'true');
  });
});

test('Escape restores the originating word and arrow keys reach every word', async ({ page }) => {
  await open(page, 'study', async () => {
    const words = page.locator('#passage .word');
    await expect(words).toHaveCount(4);
    await expect(page.locator('#passage .word[tabindex="0"]')).toHaveCount(1);
    await words.first().focus();
    for (let i = 1; i < 4; i++) {
      await page.keyboard.press('ArrowRight');
      await expect(words.nth(i)).toBeFocused();
    }
    await page.keyboard.press('Enter');
    await expect(page.locator('#lookup')).toContainText('aufbauen');
    await page.keyboard.press('Tab');
    await expect(page.locator('#dismiss')).toBeFocused();
    await page.keyboard.press('Escape');
    await expect(words.last()).toBeFocused();
    await expect(words.last()).toHaveAttribute('aria-expanded', 'false');
  });
});

test('fused form exposes both components and sense and phrase save independently', async ({ page }) => {
  await open(page, 'study', async address => {
    await word(page, 's3').click();
    const lookup = page.locator('#lookup');
    await expect(lookup.locator('h3')).toHaveCount(3);
    for (const term of ['in', 'der', 'im Hof']) await expect(lookup.getByRole('heading', { name: term, exact: true })).toBeVisible();
    await lookup.getByRole('button', { name: 'v, add to practice' }).click();
    await lookup.getByRole('button', { name: 'na dvoře, add to practice' }).click();
    await expect.poll(async () => {
      const data = await (await page.request.get(address + '/api/vocabulary/all')).json();
      return data.entries.filter(row => ['m-prep', 'phrase'].includes(row.id)).map(row => row.state).sort();
    }).toEqual(['to_practise', 'to_practise']);
  });
});

test('reader and chapter review share saved state across browser tabs', async ({ page }) => {
  await open(page, 'study', async address => {
    const other = await page.context().newPage();
    try {
      await other.goto(address + '?read=1');
      await word(page, 's1').click();
      const lookup = page.locator('#lookup');
      await lookup.getByRole('button', { name: 'postavit, add to practice' }).click();
      await expect(lookup.getByRole('status')).toHaveText('To practise');

      await other.getByRole('button', { name: 'Chapter vocabulary' }).click();
      const entry = other.locator('#vocabulary-list li').filter({
        has: other.getByRole('button', { name: 'Show aufbauen in the passage' }),
      });
      await expect(entry.getByRole('status')).toHaveText('To practise');
      await entry.getByRole('button', { name: 'Mark known' }).click();
      await expect(entry).toHaveCount(0);

      await page.reload();
      await word(page, 's1').click();
      await expect(lookup.getByRole('status')).toHaveText('Known');
    } finally {
      await other.close();
    }
  });
});

test('the book overview opens whole-book practice and alphabetical vocabulary', async ({ page }) => {
  await open(page, 'study', async () => {
    await word(page, 's1').click();
    await page.getByRole('button', { name: 'postavit, add to practice' }).click();
    await expect(page.locator('#lookup').getByRole('status')).toHaveText('To practise');
    await page.getByRole('link', { name: 'Book overview' }).click();
    await page.getByRole('link', { name: 'Practise whole book' }).click();
    await expect(page.locator('#practice-scope')).toHaveValue('all');
    await page.getByRole('button', { name: 'Close practice' }).click();
    await page.getByRole('link', { name: 'Book overview' }).click();
    await page.getByRole('link', { name: 'Vocabulary A–Z' }).click();
    await expect(page.locator('#vocabulary-scope')).toHaveValue('all');
    const names = page.locator('#vocabulary-list .vocabulary-term');
    await expect(names).toHaveText(['aufbauen']);
    const vocabulary = page.locator('#vocabulary');
    await vocabulary.getByLabel('Direction').selectOption('base_to_source');
    await expect(names).toHaveText(['postavit']);
    await vocabulary.getByRole('button', { name: 'Hide answers' }).click();
    await expect(vocabulary.locator('.vocabulary-meaning')).toHaveCount(0);
  });
});

test('annotated link supports word lookup, separate footnote navigation and return', async ({ page }) => {
  await open(page, 'links', async () => {
    await word(page, 's1').click();
    await expect(page.locator('#lookup')).toContainText('aufbauen');
    await page.getByRole('button', { name: 'Read footnote' }).click();
    await expect(page.locator('#passage')).toContainText('Anmerkung.');
    await page.getByRole('button', { name: 'Back to reference' }).click();
    await expect(word(page, 's1')).toBeVisible();
    await expect(page.getByRole('button', { name: 'Read footnote' })).toBeFocused();
    await page.locator('#chapters').selectOption({ index: 1 });
    await expect(page.locator('#passage')).toContainText('Anmerkung.');
    await page.getByRole('button', { name: 'Previous chapter' }).click();
    await expect(word(page, 's1')).toBeVisible();
  });
});

test('mobile panel closes and reflows after resize while practice controls remain available', async ({ page }) => {
  await page.setViewportSize({ width: 390, height: 844 });
  await open(page, 'study', async () => {
    await expect(page.locator('#lookup')).toBeHidden();
    await word(page, 's1').click();
    await expect(page.locator('#lookup')).toBeVisible();
    await page.locator('#dismiss').click();
    await expect(page.locator('#lookup')).toBeHidden();
    const before = await page.locator('#passage').evaluate(el => parseFloat(getComputedStyle(el).fontSize));
    await page.getByRole('button', { name: 'Larger reading text' }).click();
    const after = await page.locator('#passage').evaluate(el => parseFloat(getComputedStyle(el).fontSize));
    expect(after).toBeGreaterThan(before);
    await page.setViewportSize({ width: 844, height: 390 });
    expect(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth)).toBeTruthy();
    await page.getByRole('button', { name: 'Practice', exact: true }).click();
    await page.locator('#practice-pool').selectOption('all_not_known');
    await page.locator('#practice-setup').getByRole('button', { name: 'Start' }).click();
    await expect(page.locator('#practice-text')).toBeVisible();
    await page.locator('#practice-text').focus();
    await expect(page.locator('#practice-answer button[type="submit"]')).toBeVisible();
    await expect(page.locator('#practice-reveal')).toBeVisible();
    for (const selector of ['#practice-reveal', '#practice-skip', '#practice-answer button[type="submit"]']) {
      const box = await page.locator(selector).boundingBox();
      expect(box.height).toBeGreaterThanOrEqual(44);
      expect(box.width).toBeGreaterThanOrEqual(44);
    }
  });
});

test('horizontal touch swipe changes chapter and small movement does not', async ({ page }) => {
  await page.setViewportSize({ width: 390, height: 844 });
  await open(page, 'links', async () => {
    // Synthetic pointer events check the gesture handler; they do not prove native touch behaviour.
    async function swipe(dx) {
      await page.locator('#passage').evaluate((el, delta) => {
        for (const [type, x] of [['pointerdown', 260], ['pointermove', 260 + delta], ['pointerup', 260 + delta]]) {
          (type === 'pointerdown' ? el : window).dispatchEvent(new PointerEvent(type, {
            bubbles: true, pointerType: 'touch', isPrimary: true, pointerId: 4, clientX: x, clientY: 200,
          }));
        }
      }, dx);
    }
    await swipe(-30);
    await expect(word(page, 's1')).toBeVisible();
    await swipe(-100);
    await expect(page.locator('#passage')).toContainText('Anmerkung.');
  });
});

test('reader interaction makes no non-loopback request', async ({ page }) => {
  const external = [];
  await page.route('**/*', async route => {
    const url = new URL(route.request().url());
    if (!['127.0.0.1', 'localhost', '[::1]'].includes(url.hostname)) {
      external.push(url.href);
      await route.abort();
    } else await route.continue();
  });
  await open(page, 'study', async () => {
    await word(page, 's3').click();
    await expect(page.locator('#lookup')).toContainText('im Hof');
    await page.getByRole('button', { name: 'Chapter vocabulary' }).click();
    await expect(page.locator('#vocabulary-status')).toContainText('No words or expressions marked To practise');
    await page.keyboard.press('Escape');
    await word(page, 's1').click();
    const lookup = page.locator('#lookup');
    await lookup.getByRole('button', { name: 'postavit, add to practice' }).click();
    await expect(lookup.getByRole('status')).toHaveText('To practise');
    await page.getByRole('button', { name: 'Practice', exact: true }).click();
    await page.locator('#practice-direction').selectOption('source_to_base');
    await page.locator('#practice-setup').getByRole('button', { name: 'Start' }).click();
    await page.getByLabel('Your answer').fill('postavit');
    await page.locator('#practice-answer button[type="submit"]').click();
    await expect(page.locator('#practice-status')).toContainText('Correct.');
    expect(external).toEqual([]);
  });
});
