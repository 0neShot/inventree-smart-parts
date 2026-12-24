// The lists in InvenTree's Admin Center: one entry is sent at a time, and what the
// server answers is shown.
const assert = require('node:assert');
const { beforeEach, it } = require('node:test');
const path = require('node:path');

const PANEL = path.join(__dirname, '../../inventree_smart_parts/static/inventree_smart_parts/ui/admin_page.js');

/** Just enough of a page for the panel. */
class Node {
  constructor(tag) {
    Object.assign(this, { tag, children: [], style: {}, listeners: {}, attributes: {}, own: '', value: '' });
  }
  set textContent(text) { this.own = text; this.children = []; }
  get textContent() { return this.own + this.children.map((child) => child.textContent).join(''); }
  append(...nodes) { for (const node of nodes) this.take(node, this.children.length); }
  take(node, index) {
    if (node.parent) node.parent.children = node.parent.children.filter((child) => child !== node);
    node.parent = this;
    this.children.splice(index, 0, node);
  }
  after(node) { this.parent.take(node, this.parent.children.indexOf(this) + 1); }
  replaceChildren(...nodes) { this.children = []; this.append(...nodes); }
  setAttribute(name, value) { this.attributes[name] = value; }
  addEventListener(name, listener) { this.listeners[name] = listener; }
  all(tag) { return this.children.flatMap((child) => [...(child.tag === tag ? [child] : []), ...child.all(tag)]); }
  querySelector(tag) { return this.all(tag)[0]; }
  focus() {}
}

const STATE = {
  categories: [{ name: 'MLCC', value: 'Capacitors', ignored: false, missing: true }],
  synonyms: [],
  parameters: [{ name: 'reach', value: '', ignored: true }],
  unknown_parameters: [{ name: 'esr', count: 3 }],
  category_choices: ['Capacitors'],
  parameter_choices: ['ESR'],
};

let sent;
let answer;
let target;
const settle = () => new Promise((resolve) => setImmediate(resolve));
const buttons = (label) => target.all('button').filter((item) => item.textContent === label);
const open = (label) => {
  const found = target.all('details').find((item) => item.children[0].textContent === label);
  found.open = true;
  found.listeners.toggle();
};
const click = async (item) => { await item.listeners.click(); await settle(); };

beforeEach(async () => {
  sent = [];
  answer = { ok: true, body: STATE };
  global.document = { createElement: (tag) => new Node(tag), cookie: 'csrftoken=x' };
  global.fetch = async (url, options) => {
    if (options?.body) sent.push(JSON.parse(options.body));
    const { ok, body } = options?.body ? answer : { ok: true, body: STATE };
    return { ok, status: ok ? 200 : 400, headers: new Map([['content-type', 'application/json']]), json: async () => body };
  };
  target = new Node('div');
  const { renderAdminPage } = await import(PANEL);
  const checks = [{ name: 'Event integration', ok: false, text: 'It is off' }, { name: 'Distributors', ok: true, text: '' }];
  renderAdminPage(target, { context: { checks } });
  await settle();
});

it('shows the problems, the lists and entries without an effect', () => {
  const text = target.textContent;
  for (const part of ['It is off', 'Works: Distributors', 'esr (3×)', '(1) 1 to correct', 'does not exist', 'Ignored (1)', 'No entries yet.']) {
    assert.ok(text.includes(part), part);
  }
});

it('opens one group at a time in a long list', async () => {
  const many = ['Resistors', 'Capacitors > Ceramic', 'Capacitors > Tantalum'].flatMap((value) =>
    Array.from({ length: 40 }, (_, i) => ({ name: `${value} ${i}`, value, ignored: false, missing: false })));
  answer = { ok: true, body: { ...STATE, categories: many } };
  await click(buttons('Ignore')[0]);

  assert.ok(target.textContent.includes('Learned categories (120)'));
  assert.ok(!target.textContent.includes('Ceramic'));
  open('Capacitors (80)');
  open('Ceramic (40)');
  assert.ok(target.textContent.includes('Capacitors > Ceramic 14'));
  assert.ok(!target.textContent.includes('Capacitors > Ceramic 15'));
  assert.ok(target.textContent.includes('1\u201315 of 40'));
  assert.ok(buttons('\u2039')[0].disabled);
  await click(buttons('\u203a')[0]);
  assert.ok(!target.textContent.includes('Capacitors > Ceramic 14'));
  await click(buttons('\u203a')[0]);
  assert.ok(target.textContent.includes('Capacitors > Ceramic 39'));
  assert.ok(target.textContent.includes('31\u201340 of 40'));
  assert.ok(buttons('\u203a')[0].disabled);

  const search = target.all('input').find((input) => input.attributes['aria-label'] === 'Search');
  search.value = 'tantalum 7';
  search.listeners.input();
  assert.ok(target.textContent.includes('Capacitors > Tantalum 7'));
});

it('goes to the last page if the shown one is gone', async () => {
  const unknown = (number) => Array.from({ length: number }, (_, i) => ({ name: `P${i}.`, count: 1 }));
  answer = { ok: true, body: { ...STATE, unknown_parameters: unknown(16) } };
  await click(buttons('Ignore')[0]);
  await click(buttons('\u203a')[0]);
  assert.ok(target.textContent.includes('16\u201316 of 16'));

  answer = { ok: true, body: { ...STATE, unknown_parameters: unknown(15) } };
  await click(buttons('Ignore')[0]);
  assert.ok(target.textContent.includes('P14.'));
  assert.ok(!target.textContent.includes(' of 15'));
});

it('maps an unknown parameter', async () => {
  target.all('input')[0].value = 'ESR';
  answer = { ok: true, body: { ...STATE, unknown_parameters: [] } };
  await click(buttons('Save')[0]);

  assert.deepEqual(sent, [{ list: 'parameters', name: 'esr', value: 'ESR' }]);
  assert.ok(!target.textContent.includes('esr (3×)'));
});

it('removes an entry only after a second click', async () => {
  const remove = buttons('Remove')[0];
  await click(remove);
  assert.deepEqual(sent, []);
  await click(remove);
  assert.deepEqual(sent, [{ list: 'categories', name: 'MLCC', remove: true }]);
});

it('keeps what was typed if the server refuses it', async () => {
  await click(buttons('Change')[0]);
  const field = target.all('input').find((input) => input.value === 'Capacitors');
  field.value = 'Nothing';
  answer = { ok: false, body: { value: ["There is no category 'Nothing'"] } };
  await click(buttons('Save')[1]);

  assert.ok(target.textContent.includes("Not saved: There is no category 'Nothing'"));
  assert.equal(target.all('input').find((input) => input.value === 'Nothing'), field);
});
