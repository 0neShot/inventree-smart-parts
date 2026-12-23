// The same samples as tests/unit/test_barcode_decoder.py, read in the browser code.
const assert = require('node:assert');
const { describe, it, before } = require('node:test');

const UI = '../../inventree_smart_parts/static/inventree_smart_parts/ui';
const samples = require('../barcodes.json');

const listeners = [];

function setUpBrowser() {
  globalThis.window = globalThis;
  globalThis.requestAnimationFrame = () => {};
  globalThis.location = { pathname: '/web/home', hash: '', search: '' };
  globalThis.document = {
    getElementById: () => ({ appendChild() {} }),
    createElement: () => ({ style: {}, appendChild() {} }),
    activeElement: null,
    addEventListener: (_type, listener) => listeners.push(listener),
    removeEventListener: () => {},
    querySelector: () => null,
  };
}

let clock = 1000;
let msPerKey = 5;

function press(listener, key, modifiers = {}) {
  clock += msPerKey;
  listener({ key, timeStamp: clock, preventDefault() {}, stopPropagation() {}, ...modifiers });
}

// How a scanner types control characters: Ctrl+], Ctrl+^ and Ctrl+D.
const CONTROL_KEYS = {
  '\x1d': { key: ']', code: 'BracketRight' },
  '\x1e': { key: '^', code: 'Digit6', shiftKey: true },
  '\x04': { key: 'd', code: 'KeyD' },
};

function scan(listener, text, controlKeys = CONTROL_KEYS, enter = true) {
  for (const char of text) {
    const control = controlKeys[char];
    if (control) {
      press(listener, 'Control', { ctrlKey: true });
      press(listener, control.key, { ...control, ctrlKey: true });
    } else {
      press(listener, char);
    }
  }
  if (enter) press(listener, 'Enter');
}

describe('browser', () => {
  let scanner;
  let globalScanner;

  before(async () => {
    setUpBrowser();
    require(`${UI}/barcode_parser.js`);
    scanner = require(`${UI}/scanner.js`);
    await import(`${UI}/scanner_global.js`);
    globalScanner = globalThis.SmartPartsGlobalScanner;
  });

  for (const { name, text, expected } of samples) {
    it(name, () => {
      for (const parse of [scanner.parse, globalScanner.parseBarcode]) {
        const { supplierSku, poNumber, ...rest } = parse(text);
        const result = { ...rest, supplier_sku: supplierSku, po_number: poNumber };
        for (const key of Object.keys(expected)) {
          assert.strictEqual(result[key], expected[key], key);
        }
      }
    });
  }

  const digikey = samples[0];
  const german = { ...CONTROL_KEYS, '\x1d': { key: '+', code: 'BracketRight' } };

  for (const [layout, keys] of [['US', CONTROL_KEYS], ['German', german]]) {
    it(`control characters typed with Ctrl, ${layout} keyboard`, () => {
      let scanned;
      scanner.init((text) => { scanned = text; });
      scan(listeners.at(-1), digikey.text, keys);
      scanner.destroy();

      assert.strictEqual(scanned, digikey.text);
    });
  }

  // Text, time per character, and whether it counts as a scan
  const speeds = [
    ['a label, from a slow Bluetooth scanner', digikey.text.replace(/[\x00-\x1f]/g, ''), 120, true],
    ['a long code without label header', 'B2040212130' + '1234567890'.repeat(5), 60, true],
    ['a short code', 'INV-SI722', 5, true],
    ['a short word typed by hand', 'LM7805CT', 120, false],
    ['a long text typed by hand', 'a note about this part that somebody types', 110, false],
  ];

  for (const [name, text, ms, expected] of speeds) {
    it(`${expected ? 'recognises' : 'ignores'} ${name}`, () => {
      let scanned;
      scanner.init((_text, parsed) => { scanned = parsed; });
      msPerKey = ms;
      scan(listeners.at(-1), text);
      msPerKey = 5;
      scanner.destroy();

      assert.strictEqual(Boolean(scanned), expected);
    });
  }

  // Seen with a NETUM L8BL Pro: no Enter after a long label
  const withoutEnter = [
    ['a label', '{)°06±P0498030.H±1P0498030.H±K±Q10±11ZPICK±20Z0000', true],
    ['a long code', samples.find(({ name }) => name.startsWith('Vishay')).text, true],
    ['a short code', 'INV-SI722', false],
  ];

  for (const [name, text, expected] of withoutEnter) {
    it(`${expected ? 'finishes' : 'does not finish'} ${name} without Enter`, async () => {
      const scanned = [];
      scanner.init((_text, parsed) => scanned.push(parsed));
      scan(listeners.at(-1), text, CONTROL_KEYS, false);
      await new Promise(resolve => setTimeout(resolve, 400));
      press(listeners.at(-1), 'Escape');
      scanner.destroy();

      assert.strictEqual(scanned.length, expected ? 1 : 0);
    });
  }

  it('finishes a label without Enter on any InvenTree page', async () => {
    const sent = [];
    globalThis.fetch = (_url, options) => {
      sent.push(JSON.parse(options.body).mpn);
      return new Promise(() => {});
    };
    clock += 1000;
    scan(listeners[0], withoutEnter[0][1], CONTROL_KEYS, false);
    await new Promise(resolve => setTimeout(resolve, 400));

    assert.deepStrictEqual(sent, ['0498030.H']);
  });

  it('keeps Firefox from opening its quick find during a scan', () => {
    const kept = [];
    const type = (text, target) => {
      for (const char of text) {
        press(listeners[0], char, { target, preventDefault: () => kept.push(char) });
      }
      press(listeners[0], 'Escape');
      clock += 1000;
    };
    type("/AB/C'D", { tagName: 'BODY' });
    assert.deepStrictEqual(kept, ['/', "'"]);  // the first / may be a person

    kept.length = 0;
    type('AB/C', { tagName: 'INPUT' });
    assert.deepStrictEqual(kept, []);
  });

  it('asks for the MPN when the code has none', () => {
    const vishay = samples.find(({ name }) => name.startsWith('Vishay')).text;
    const urls = [];
    let html = '';
    globalThis.fetch = (url) => {
      urls.push(url);
      return Promise.resolve({ ok: false, json: () => ({}) });
    };
    const createElement = document.createElement;
    document.body = { appendChild() {} };
    document.createElement = () => ({
      style: {}, appendChild() {}, addEventListener() {}, querySelector: () => null,
      set innerHTML(value) { html += value; },
    });
    scan(listeners[0], vishay);

    return new Promise(resolve => setTimeout(resolve, 20)).then(() => {
      document.createElement = createElement;
      assert.match(html, /sp-modal-mpn/);
      assert.match(html, /202040DE/);
      assert.ok(!urls.some(url => url.includes('smartparts')));
    });
  });

  it('control characters typed with Ctrl on any InvenTree page', () => {
    let sent;
    globalThis.fetch = (_url, options) => {
      sent = JSON.parse(options.body);
      return new Promise(() => {});
    };
    scan(listeners[0], digikey.text);

    assert.strictEqual(sent.barcode, digikey.text);
    assert.strictEqual(sent.mpn, '1210L005/90WR');
  });

  it('label scanned with a German scanner on a German Mac', () => {
    const text = samples.find(({ name }) => name.includes('macOS')).text;
    let url;
    globalThis.fetch = (target) => {
      url = target;
      return new Promise(() => {});
    };
    scan(listeners[0], text);

    // Goes to SmartParts at once instead of being looked up as an unknown code
    assert.strictEqual(url, '/plugin/smartparts/api/barcode/lookup/');
  });
});
