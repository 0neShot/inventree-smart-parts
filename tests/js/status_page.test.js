// The page for everyone: distributors with a test, the activity log and the scanner test.
const assert = require('node:assert');
const { beforeEach, it } = require('node:test');
const path = require('node:path');
const { Node } = require('./fake_page.js');

const PAGE = path.join(__dirname, '../../inventree_smart_parts/static/inventree_smart_parts/ui/status_page.js');

const DISTRIBUTORS = [
  { source: 'mouser', name: 'Mouser', state: 'ready', left: { text: '990 of 1000 requests left today', low: false } },
  { source: 'tme', name: 'TME', state: 'no_key', left: null },
  { source: 'lcsc', name: 'LCSC', state: 'off', left: null },
];
const entry = (i) => ({ timestamp: '2026-01-02T03:04:05', level: 'INFO', user: 'ada', source: 'MCP', message: `Entry ${i}.`, details: '' });

let page;
let target;
let asked;
let answers;
const settle = () => new Promise((resolve) => setImmediate(resolve));
const button = (label) => target.all('button').find((item) => item.textContent === label);
const click = async (item) => { await item.listeners.click(); await settle(); };
const field = (label) => target.all('input').find((item) => item.attributes['aria-label'] === label);

function show(name, isAdmin) {
  target = new Node('div');
  target.append(page[name](isAdmin));
  return settle();
}

/** The log is only loaded once it is opened. */
async function showLog(isAdmin) {
  await show('activityView', isAdmin);
  await toggle(true);
}

async function toggle(open) {
  const [section] = target.all('details');
  section.open = open;
  section.listeners.toggle();
  await settle();
}

beforeEach(async () => {
  asked = [];
  answers = {
    'api/v1/status/': { distributors: DISTRIBUTORS },
    'api/logs/': { logs: Array.from({ length: 16 }, (_, i) => entry(i)) },
    'api/logs/clear/': { success: true },
    'api/test-connection/mouser/': { success: true, message: 'Connected', usage: { text: '989 of 1000 requests left today' } },
    'api/barcode/parse/': { source: 'ANSI', mpn: 'LM358', quantity: 0, batch: '' },
  };
  global.window = globalThis;
  global.document = { createElement: (tag) => new Node(tag), cookie: 'csrftoken=x' };
  global.fetch = async (url, options) => {
    asked.push([options?.method || 'GET', url]);
    const body = answers[url.split('?')[0].replace('/plugin/smartparts/', '')];
    const ok = !body.error;
    return { ok, status: ok ? 200 : 403, headers: new Map([['content-type', 'application/json']]), json: async () => body };
  };
  page = await import(PAGE);
});

it('shows each distributor and tests one', async () => {
  await show('distributorsView');
  for (const part of ['Mouser', '990 of 1000', 'The key is missing', 'LCSCOff']) {
    assert.ok(target.textContent.includes(part), part);
  }
  await click(button('Test'));
  assert.ok(target.textContent.includes('Connected'));
  assert.ok(target.textContent.includes('989 of 1000'));
});

it('shows the log page by page', async () => {
  await showLog(false);
  assert.ok(target.textContent.includes('Entry 14.'));
  assert.ok(target.textContent.includes('1\u201315'));
  assert.ok(target.textContent.includes('ada \u00b7 MCP'));
  assert.ok(!target.textContent.includes('Entry 15.'));
  assert.equal(button('Clear'), undefined);

  answers['api/logs/'] = { logs: [entry(15)] };
  await click(button('\u203a'));
  assert.match(asked.at(-1)[1], /limit=16&offset=15&/);
  assert.ok(target.textContent.includes('Entry 15.'));
  assert.ok(target.textContent.includes('16\u201316'));
  assert.ok(button('\u203a').disabled);

  field('User name').value = 'grace';
  field('User name').listeners.change();
  await settle();
  assert.match(asked.at(-1)[1], /limit=16&offset=0&level=&user=grace/);
});

it('folds the log at first and loads it when it is opened', async () => {
  await show('activityView', false);
  assert.ok(!target.all('details')[0].open);
  assert.deepEqual(asked, []);
  await toggle(true);
  assert.equal(asked.length, 1);
  await toggle(false);
  assert.equal(asked.length, 1);
});

it('folds the distributors, but shows them at first', async () => {
  await show('distributorsView');
  assert.equal(target.all('details')[0].open, true);
});

it('says why the log cannot be shown', async () => {
  answers['api/logs/'] = { error: 'Permission denied' };
  await showLog(false);
  assert.ok(target.textContent.includes('You need the permission to view parts.'));
});

it('clears the log only after a second click', async () => {
  await showLog(true);
  await click(button('Clear'));
  assert.ok(asked.every(([method]) => method === 'GET'));
  await click(button('Really?'));
  assert.equal(asked.filter(([method]) => method === 'POST').length, 1);
});

/** Type into the field like a scanner: control characters are keys without text. */
async function scan(keys) {
  await show('scannerView');
  const input = field('Scan here');
  for (const key of keys) {
    const control = key === 'GS';
    const event = control ? { key: ']', code: 'BracketRight', ctrlKey: true } : { key };
    input.listeners.keydown({ ...event, target: input, preventDefault() {} });
    if (!control && key !== 'Enter') input.value += key;
  }
  await settle();
  return target.textContent;
}

it('sees the separators that the field cannot hold', async () => {
  const text = await scan([...'[)>06', 'GS', ...'PLM358', 'Enter']);
  assert.ok(text.includes('sends the whole label with its separators'));
  assert.ok(text.includes('[)>06<GS>PLM358'));
  assert.ok(text.includes('Part numberLM358'));
  assert.ok(text.includes('Quantity0'));
  assert.match(asked.at(-1)[1], /%1DPLM358$/);
});

it('warns if the scanner leaves out the separators', async () => {
  assert.ok((await scan([...'[)>06PLM358', 'Enter'])).includes('leaves out the separators'));
  assert.ok((await scan([...'LM358', 'Enter'])).includes('The scanner works.'));
});
