// How the browser code recognises a scan and passes it on. What a label contains is
// read on the server and tested in tests/unit/test_barcode_decoder.py.
const assert = require('node:assert');
const { describe, it, before } = require('node:test');

const UI = '../../inventree_smart_parts/static/inventree_smart_parts/ui';
const samples = require('../barcodes.json');

const listeners = [];

const sample = (start) => samples.find(({ name }) => name.startsWith(start)).text;
const wait = (ms) => new Promise(resolve => setTimeout(resolve, ms));

// What the server answers, and the requests it got
let requests = [];
function serverAnswers(answer) {
  requests = [];
  globalThis.fetch = (url, options) => {
    requests.push({ url, body: options.body && JSON.parse(options.body) });
    return Promise.resolve({ ok: true, json: async () => answer });
  };
}

function setUpBrowser() {
  globalThis.window = globalThis;
  globalThis.requestAnimationFrame = () => {};
  globalThis.location = { pathname: '/web/home', hash: '', search: '' };
  const node = () => ({
    style: {}, dataset: {}, append() {}, appendChild() {}, setAttribute() {}, remove() {},
  });
  globalThis.document = {
    cookie: '',
    head: node(),
    body: node(),
    getElementById: () => ({ appendChild() {} }),
    createElement: node,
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

  before(async () => {
    setUpBrowser();
    require(`${UI}/barcode_input.js`);
    scanner = require(`${UI}/scanner.js`);
    await import(`${UI}/scanner_global.js`);
  });

  const digikey = samples[0];
  const german = { ...CONTROL_KEYS, '\x1d': { key: '+', code: 'BracketRight' } };

  for (const [layout, keys] of [['US', CONTROL_KEYS], ['German', german]]) {
    it(`control characters typed with Ctrl, ${layout} keyboard`, async () => {
      serverAnswers({ mpn: '1210L005/90WR' });
      let scanned;
      scanner.init((text) => { scanned = text; });
      scan(listeners.at(-1), digikey.text, keys);
      scanner.destroy();
      await wait(0);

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
    it(`${expected ? 'recognises' : 'ignores'} ${name}`, async () => {
      serverAnswers({ mpn: '' });
      let scanned;
      scanner.init((_text, parsed) => { scanned = parsed; });
      msPerKey = ms;
      scan(listeners.at(-1), text);
      msPerKey = 5;
      scanner.destroy();
      await wait(0);

      assert.strictEqual(Boolean(scanned), expected);
    });
  }

  // Seen with a NETUM L8BL Pro: no Enter after a long label
  const withoutEnter = [
    ['a label', '{)°06±P0498030.H±1P0498030.H±K±Q10±11ZPICK±20Z0000', true],
    ['a long code', sample('Vishay'), true],
    ['a short code', 'INV-SI722', false],
  ];

  for (const [name, text, expected] of withoutEnter) {
    it(`${expected ? 'finishes' : 'does not finish'} ${name} without Enter`, async () => {
      serverAnswers({ mpn: '' });
      const scanned = [];
      scanner.init((_text, parsed) => scanned.push(parsed));
      scan(listeners.at(-1), text, CONTROL_KEYS, false);
      await wait(400);
      press(listeners.at(-1), 'Escape');
      scanner.destroy();

      assert.strictEqual(scanned.length, expected ? 1 : 0);
    });
  }

  it('finishes a label without Enter on any InvenTree page', async () => {
    serverAnswers({ type: 'unknown' });
    clock += 1000;
    scan(listeners[0], withoutEnter[0][1], CONTROL_KEYS, false);
    await wait(400);

    assert.strictEqual(requests.length, 1);
    assert.match(requests[0].body.barcode, /^\[\)>06\x1dP0498030\.H\x1d/);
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

  // These go to SmartParts at once instead of being looked up in InvenTree first
  const SCAN = '/plugin/smartparts/api/v1/scan/';
  for (const [name, typed, sent] of [
    ['a label with Ctrl keys', digikey.text, digikey.text],
    ['an LCSC QR code', sample('LCSC QR'), sample('LCSC QR')],
    ['an LCSC QR code from a German scanner on a German Mac', sample('LCSC QR, scanner'), sample('LCSC QR')],
  ]) {
    it(`sends ${name} to the server from any InvenTree page`, () => {
      serverAnswers({ type: 'unknown' });
      scan(listeners[0], typed);

      assert.deepStrictEqual(requests, [{ url: SCAN, body: { barcode: sent } }]);
    });
  }

  it('reads a second scan only after the first', async () => {
    const answers = [];
    requests = [];
    globalThis.fetch = (url) => {
      requests.push(url);
      return new Promise((resolve) => answers.push(() => resolve({
        ok: true, headers: { get: () => 'application/json' }, json: async () => ({ type: 'unknown' }),
      })));
    };
    await wait(20);
    scan(listeners[0], 'INV-SI1');
    clock += 1000;
    scan(listeners[0], 'INV-SI2');
    await wait(20);
    assert.strictEqual(requests.length, 1);

    answers[0]();
    await wait(20);
    assert.strictEqual(requests.length, 2);
    answers[1]();
    await wait(20);
  });

  it('sends a label from a German scanner on a German Mac', () => {
    serverAnswers({ type: 'unknown' });
    scan(listeners[0], sample('DigiKey, NETUM'));

    assert.strictEqual(requests[0].url, SCAN);
    assert.match(requests[0].body.barcode, /^\[\)>06\x1dP1210L005/);
  });

  it('says so when the server cannot read the scan', async () => {
    globalThis.fetch = () => Promise.resolve({ ok: false, status: 500 });
    const { mpn, source } = await SmartPartsBarcodeInput.read('LM7805CT');

    assert.strictEqual(mpn, '');
    assert.strictEqual(source, 'Server not reachable');
  });
});
