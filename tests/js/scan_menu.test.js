// The menu after a scan. The rules behind the choices are on the server and tested in
// tests/integration/test_scan.py.
const assert = require('node:assert');
const { describe, it, before, beforeEach } = require('node:test');

const UI = '../../inventree_smart_parts/static/inventree_smart_parts/ui';
const tick = () => new Promise((resolve) => setTimeout(resolve, 5));

/** As much of an element of a page as the menu uses. */
class Node {
  constructor(tag) {
    Object.assign(this, { tag, children: [], listeners: {}, dataset: {}, className: '', text: '' });
    this.style = { setProperty() {} };
  }
  get textContent() { return this.text + this.children.map((child) => child.textContent ?? child).join(' '); }
  set textContent(value) { this.text = value; this.children = []; }
  append(...items) { this.children.push(...items); }
  replaceChildren(...items) { this.children = items; }
  setAttribute() {}
  addEventListener(type, listener) { this.listeners[type] = listener; }
  focus() {}
  remove() { document.body.children = document.body.children.filter((child) => child !== this); }
  all(name) {
    const inside = this.children.flatMap((child) => child.all?.(name) ?? []);
    return this.className.split(' ').includes(name) ? [this, ...inside] : inside;
  }
}

const line = (reference, open, more) => ({
  line: 7, order: 1, reference, open, ordered: open, supplier: 'DigiKey', placed: true,
  location: { id: 3, path: 'Lab/Shelf' }, ...more,
});
const known = (more) => ({
  type: 'menu',
  label: { mpn: 'LM7805CT', sku: '', quantity: 100, batch: 'B1', order: '' },
  parts: [{ id: 5, name: 'LM7805CT', description: '' }],
  orders: [line('PO-0012', 100)],
  stock: [], delivered: null, stock_total: 0, location: { id: 3, path: 'Lab/Shelf' },
  can: { book: true, receive: true, create: true },
  ...more,
});

let menu;
let texts;
let requests;
let shelf;
let codes = 0;
const storage = (items) => ({ getItem: (key) => items[key] ?? null, setItem: (key, value) => { items[key] = value; } });

const screen = () => document.body.children.find((child) => child.className === 'sp-scan sp-menu');
const card = (name) => screen().all('sp-card').find((item) => item.textContent.includes(name));
const booked = () => requests.filter(({ url }) => url.endsWith('/book/')).map(({ body }) => body);

async function open(answer) {
  menu.openMenu('LABEL', answer, () => {});
  await tick();
}

describe('scan menu', () => {
  before(async () => {
    globalThis.window = globalThis;
    Object.defineProperty(globalThis, 'localStorage', { value: storage({}), configurable: true });
    globalThis.document = {
      cookie: '', head: new Node('head'), body: new Node('body'),
      createElement: (tag) => new Node(tag), createElementNS: (_space, tag) => new Node(tag),
      getElementById: () => null, querySelector: () => null,
      addEventListener() {}, removeEventListener() {},
    };
    globalThis.addEventListener = () => {};
    globalThis.removeEventListener = () => {};
    globalThis.fetch = async (url, options) => {
      const body = options?.body && JSON.parse(options.body);
      requests.push({ url, body });
      let answer = shelf;
      if (url.includes('/codes/')) {
        answer = { codes: Array.from({ length: 40 }, () => ({ text: `SPM${String(codes += 1).padStart(8, '0')}`, rows: ['101'] })) };
      } else if (url.endsWith('/book/')) {
        answer = { stock: [9], location: 'Lab/Shelf' };
      }
      return { ok: true, headers: { get: () => 'application/json' }, json: async () => answer };
    };
    menu = await import(`${UI}/scan_menu.js`);
    texts = await import(`${UI}/scan_texts.js`);
  });

  beforeEach(() => {
    requests = [];
    localStorage.setItem('session-settings', JSON.stringify({ state: { language: 'en' } }));
  });

  /** The QR code of a card. The menu uses the codes in the order of the cards. */
  const codeOf = (name) => {
    const cards = screen().all('sp-card');
    const last = codes - 40;
    return `SPM${String(last + cards.indexOf(card(name)) + 1).padStart(8, '0')}`;
  };

  it('books nothing before something is chosen', async () => {
    await open(known());

    assert.ok(card('Receive on PO\u20110012'));
    assert.deepStrictEqual(booked(), []);
  });

  it('does the same for a click and for a scan', async () => {
    await open(known());
    card('Receive on').listeners.click();
    await tick();
    const [clicked] = booked();
    assert.ok(!screen(), 'the menu closes');

    requests = [];
    await open(known());
    await menu.scanInMenu(`${codeOf('Receive on').toLowerCase()} `);
    await tick();

    assert.deepStrictEqual(booked(), [clicked]);
    assert.deepStrictEqual(clicked, {
      action: 'receive', line: 7, rest_free: false, quantity: 100, batch: 'B1', barcode: 'LABEL', location: 3, another: false,
    });
  });

  it('does nothing for the code of an earlier menu', async () => {
    await open(known());
    const old = codeOf('Receive on');
    menu.openMenu('LABEL', known(), () => {});
    await tick();
    await menu.scanInMenu(old);

    assert.deepStrictEqual(booked(), []);
    assert.match(screen().textContent, /no longer valid/);
  });

  it('uses a shelf that is scanned while the menu is open', async () => {
    await open(known());
    shelf = { type: 'open', model: 'stocklocation', id: 8, path: 'Lab/Box' };
    await menu.scanInMenu('INV-SL8');
    await tick();
    assert.match(screen().textContent, /Lab\/Box/);
    card('Receive on').listeners.click();
    await tick();

    assert.strictEqual(booked()[0].location, 8);
  });

  it('keeps the menu when another bag is scanned', async () => {
    await open(known());
    shelf = known();
    await menu.scanInMenu('OTHER LABEL');

    assert.match(screen().textContent, /Finish or cancel this bag first/);
  });

  it('asks how to book more than is open', async () => {
    await open(known({ orders: [line('PO-0012', 60)] }));

    assert.ok(card('Receive all 100 on'));
    card('40 as free stock').listeners.click();
    await tick();
    assert.strictEqual(booked()[0].rest_free, true);
  });

  it('says so when InvenTree does not answer, and can book again', async () => {
    await open(known());
    const { fetch } = globalThis;
    globalThis.fetch = async () => { throw new TypeError('Failed to fetch'); };
    card('Receive on').listeners.click();
    await tick();
    globalThis.fetch = fetch;
    assert.match(screen().textContent, /InvenTree does not answer/);

    card('Receive on').listeners.click();
    await tick();
    assert.strictEqual(booked().length, 1);
    assert.ok(!screen());
  });

  it('names a second bag with the same label', async () => {
    await open(known({ another: true }));
    card('Receive on').listeners.click();
    await tick();
    assert.strictEqual(booked()[0].another, true);
  });

  it('asks for a missing quantity and location before it books', async () => {
    const answer = known({ orders: [], location: null });
    answer.label.quantity = null;
    await open(answer);
    card('Book as new stock').listeners.click();
    assert.match(screen().textContent, /How many pieces/);
    assert.deepStrictEqual(booked(), []);
  });

  it('says only once how to choose, in every language', async () => {
    for (const [language, hint] of [['en', 'click it'], ['de', 'anklicken'], ['de-at', 'anklicken'], ['fr', 'click it']]) {
      localStorage.setItem('session-settings', JSON.stringify({ state: { language } }));
      await open(known());
      assert.strictEqual(screen().textContent.split(hint).length, 2, language);
    }
  });

  it('has the same texts and placeholders in German and English', () => {
    const { en, de } = texts.TEXTS;
    const placeholders = (words) => (words.match(/\{\w+\}/g) || []).sort();
    assert.deepStrictEqual(Object.keys(de).sort(), Object.keys(en).sort());
    for (const key of Object.keys(en)) assert.deepStrictEqual(placeholders(de[key]), placeholders(en[key]), key);
  });

  it('uses rows of three from five choices on', () => {
    assert.deepStrictEqual([1, 4, 5, 6, 9].map(menu.columns), [1, 4, 3, 3, 3]);
  });

  it('never shows more choices than fit, but all can be reached', async () => {
    const orders = Array.from({ length: 20 }, (_, i) => line(`PO-${100 + i}`, 100, { line: i }));
    await open(known({ orders }));
    const cards = () => screen().all('sp-cards')[0].all('sp-card').map((item) => item.textContent);
    assert.strictEqual(cards().length, 8);
    card('Another order').listeners.click();
    const seen = [];
    for (let page = 0; page < 2; page += 1) {
      assert.ok(cards().length <= 9);
      seen.push(...cards().filter((words) => words.includes('Receive on')));
      card(page ? 'Back to the first' : 'Show more').listeners.click();
    }
    assert.strictEqual(new Set(seen).size, 15);
  });

  it('asks which part it is if several manufacturers use the number', async () => {
    const part = (mpn, manufacturer) => ({ mpn, manufacturer, description: '' });
    shelf = { found: false, candidates: [part('1N4148W', 'Vishay'), part('1n4148', 'onsemi'), part('1N4148', 'Vishay')] };
    const unknown = known({ parts: [], orders: [], location: null });
    unknown.label.mpn = '1N4148';
    await open(unknown);
    await tick();
    assert.match(screen().textContent, /Several parts have this number/);
    assert.match(screen().all('sp-card')[0].textContent, /1n4148 onsemi/);

    shelf = { found: false, candidates: [part('1N4148W', 'Vishay')] };
    await open(unknown);
    await tick();
    assert.match(screen().textContent, /No exact match/);
  });

  it('asks before a part is created whose MPN another manufacturer has', async () => {
    shelf = {
      found: true, candidates: [], mpn: '1N4148', manufacturer: 'onsemi', code: 'C',
      category: { id: 5, path: 'Diodes' }, location: null,
      existing_part: { id: 2, name: '1N4148', manufacturer: 'Vishay', other_manufacturer: true },
    };
    const unknown = known({ parts: [], orders: [], location: null });
    const created = () => requests.filter(({ url }) => url.endsWith('/create/')).map(({ body }) => body.separate_part);
    await open(unknown);
    await tick();
    assert.match(screen().textContent, /InvenTree has 1N4148 from Vishay/);
    assert.ok(!card('Only create'));

    card('Yes, create a separate part').listeners.click();
    await tick();
    card('Only create').listeners.click();
    await tick();
    assert.deepStrictEqual(created(), [true]);

    await open(unknown);
    await tick();
    shelf = known();
    card('No, use the existing part').listeners.click();
    await tick();
    assert.deepStrictEqual(created(), [true]);
    assert.ok(requests.some(({ body }) => body?.part === 2));
    assert.ok(card('Receive on'));
  });
});
