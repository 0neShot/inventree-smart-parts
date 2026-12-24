// "Direct Suppliers" under "Purchasing": the list, and adding a company.
const assert = require('node:assert');
const { beforeEach, it } = require('node:test');
const path = require('node:path');
const { Node } = require('./fake_page.js');

const PAGE = path.join(__dirname, '../../inventree_smart_parts/static/inventree_smart_parts/ui/direct_suppliers_page.js');

const company = (id, name, more) => ({ id, name, enabled: false, manufacturer_parts: 3, ...more });
const listed = (id, name, more) => company(id, name, { enabled: true, missing: 0, similar_companies: [], ...more });

let target;
let sent;
let answers;
const settle = async () => { for (let i = 0; i < 5; i++) await new Promise((resolve) => setImmediate(resolve)); };
const button = (label) => target.all('button').find((item) => item.textContent === label);
const click = async (label) => { button(label).listeners.click(); await settle(); };

async function show(rights = { can_change: true, can_merge: true }) {
  const { directSuppliers } = await import(PAGE);
  target = new Node('div');
  target.append(directSuppliers(rights));
  await settle();
}

async function type(text) {
  const field = target.querySelector('input');
  field.value = text;
  field.listeners.keydown({ key: 'Enter' });
  await settle();
}

beforeEach(() => {
  sent = [];
  answers = {
    'GET ': { companies: [listed(1, 'Würth'), company(2, 'TI')], events_enabled: true },
    'POST 2/': { created: 3, reactivated: 0, missing: 0 },
    'POST ': { name: 'Molex' },
  };
  global.window = globalThis;
  global.document = { createElement: (tag) => new Node(tag), cookie: 'csrftoken=x', addEventListener() {} };
  global.fetch = async (url, options) => {
    const method = options?.method || 'GET';
    const key = `${method} ${decodeURIComponent(url.split('direct-suppliers/')[1])}`;
    if (method === 'POST') sent.push([key, JSON.parse(options.body)]);
    const answer = await answers[key];
    const ok = !answer.detail;
    return { ok, status: ok ? 200 : 400, headers: new Map([['content-type', 'application/json']]), json: async () => answer };
  };
});

it('lists only direct suppliers and what is wrong with them', async () => {
  answers['GET '] = {
    companies: [listed(1, 'Würth', { missing: 2, similar_companies: [{ id: 5, name: 'Wurth eiSos' }] }), company(2, 'TI')],
    events_enabled: false,
  };
  await show();
  for (const part of ['Würth', '2 cannot be ordered yet', 'Wurth eiSos', 'Enable event integration']) {
    assert.ok(target.textContent.includes(part), part);
  }
  assert.ok(!target.textContent.includes('TI'));
  assert.ok(button('Add 2') && button('Remove'));
});

it('shows no buttons without the rights', async () => {
  await show({});
  assert.ok(target.textContent.includes('Würth'));
  assert.equal(target.all('button').length + target.all('input').length, 0);
});

it('adds a company that was found', async () => {
  answers['GET ?search=texas'] = { companies: [company(2, 'TI', { same_name: true })] };
  await show();
  await type('texas');
  assert.ok(!button('Create and add'), 'it is there already');

  await click('Add');
  assert.deepEqual(sent, [['POST 2/', { enabled: true }]]);
  assert.ok(target.textContent.includes('TI: 3 supplier parts created.'));
  assert.ok(!button('Add'), 'the search is closed');
});

it('creates a company, and warns if a similar one exists', async () => {
  answers['GET ?search=Molex'] = { companies: [company(3, 'Molex Germany', { same_name: false })] };
  await show();
  await type('Molex');
  assert.ok(target.textContent.includes('none of the companies above'));

  await click('Create and add');
  assert.deepEqual(sent, [['POST ', { name: 'Molex' }]]);
  assert.ok(target.textContent.includes('Molex is created'));
});

it('ignores a late answer to an older search', async () => {
  let answerOld;
  answers['GET ?search=a'] = new Promise((resolve) => { answerOld = resolve; });
  answers['GET ?search=ab'] = { companies: [company(4, 'ABB', { same_name: false })] };
  await show();
  await type('a');
  await type('ab');
  answerOld({ companies: [company(6, 'Analog', { same_name: false })] });
  await settle();
  assert.ok(target.textContent.includes('ABB'));
  assert.ok(!target.textContent.includes('Analog'));
});

it('keeps the reason if something fails', async () => {
  answers['GET ?search=Molex'] = { companies: [] };
  answers['POST '] = { detail: 'Molex is in InvenTree already, but it is inactive' };
  await show();
  await type('Molex');
  await click('Create and add');
  assert.ok(target.textContent.includes('but it is inactive'));
  assert.ok(button('Create and add'), 'the search stays open');
});

const plan = (source, target, more) => ({
  source, target, manufacturer_parts: 3, combined_manufacturer_parts: 1, supplier_parts: 0, addresses: 2, problems: [], ...more,
});
const WURTH = { id: 1, name: 'Würth' };
const OLD = { id: 7, name: 'Wuerth' };

async function openMerge(more) {
  answers['GET ?search=Würth'] = { companies: [company(1, 'Würth'), company(7, 'Wuerth')] };
  answers['GET 1/merge/?source=7'] = plan(OLD, WURTH, more);
  answers['GET 7/merge/?source=1'] = plan(WURTH, OLD);
  await show();
  await click('Merge');
  assert.equal(target.all('button').filter((item) => item.textContent === 'Choose').length, 1, 'not itself');
  await click('Choose');
}

it('merges the similar company after a preview', async () => {
  answers['POST 1/merge/'] = { enabled: true, missing: 0 };
  await openMerge();
  for (const part of ['Wuerth is merged into Würth.', '3 manufacturer parts, 1 of them', '2 addresses', 'set inactive']) {
    assert.ok(target.textContent.includes(part), part);
  }
  assert.ok(!target.textContent.includes('0 supplier'));
  assert.deepEqual(sent, []);

  await click('Merge into Würth');
  assert.deepEqual(sent, [['POST 1/merge/', { source: 7 }]]);
  assert.ok(target.textContent.includes('Wuerth is merged into Würth.'));
  assert.ok(button('Remove'), 'the list is back');
});

it('can keep the other company', async () => {
  answers['POST 7/merge/'] = { enabled: true, missing: 2 };
  answers['POST 7/'] = { created: 2, reactivated: 0, missing: 0 };
  await openMerge();
  await click('Keep Wuerth instead');
  await click('Merge into Wuerth');
  assert.deepEqual(sent, [['POST 7/merge/', { source: 1 }], ['POST 7/', { enabled: true }]]);
});

it('does not merge while there is a problem', async () => {
  await openMerge({ problems: ['A1 has different pack quantities'] });
  assert.ok(target.textContent.includes('A1 has different pack quantities.'));
  assert.ok(button('Merge into Würth').disabled);
  await click('Cancel');
  assert.ok(button('Remove'));
});
