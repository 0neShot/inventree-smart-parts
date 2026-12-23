// The same samples as tests/unit/test_barcode_decoder.py, read in the browser code.
const assert = require('node:assert');
const { describe, it, before } = require('node:test');

const UI = '../../inventree_smart_parts/static/inventree_smart_parts/ui';
const samples = require('../barcodes.json');

const listeners = [];

function setUpBrowser() {
  globalThis.window = globalThis;
  globalThis.location = { pathname: '/web/home', hash: '', search: '' };
  globalThis.document = {
    activeElement: null,
    addEventListener: (_type, listener) => listeners.push(listener),
    removeEventListener: () => {},
    querySelector: () => null,
  };
}

function press(listener, key, modifiers = {}) {
  listener({ key, preventDefault() {}, stopPropagation() {}, ...modifiers });
}

// How a scanner types control characters: Ctrl+], Ctrl+^ and Ctrl+D.
const CONTROL_KEYS = {
  '\x1d': { key: ']', code: 'BracketRight' },
  '\x1e': { key: '^', code: 'Digit6', shiftKey: true },
  '\x04': { key: 'd', code: 'KeyD' },
};

function scan(listener, text, controlKeys = CONTROL_KEYS) {
  for (const char of text) {
    const control = controlKeys[char];
    if (control) {
      press(listener, 'Control', { ctrlKey: true });
      press(listener, control.key, { ...control, ctrlKey: true });
    } else {
      press(listener, char);
    }
  }
  press(listener, 'Enter');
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

  it('control characters typed with Ctrl on any InvenTree page', () => {
    let sent;
    globalThis.fetch = (_url, options) => {
      sent = JSON.parse(options.body);
      return new Promise(() => {});
    };
    document.getElementById = () => ({ appendChild() {} });
    document.createElement = () => ({ style: {}, appendChild() {} });
    globalThis.requestAnimationFrame = () => {};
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
