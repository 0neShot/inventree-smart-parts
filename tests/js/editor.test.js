// The parameter table of the editor. The files are plain scripts, so they are run
// in one context, as in the browser.
const assert = require('node:assert');
const { it } = require('node:test');
const fs = require('node:fs');
const path = require('node:path');
const vm = require('node:vm');

const UI = path.join(__dirname, '../../inventree_smart_parts/static/inventree_smart_parts/ui');
const context = vm.createContext({ document: { addEventListener() {} } });
vm.runInContext(fs.readFileSync(path.join(UI, 'editor_helpers.js'), 'utf8'), context);

const status = (api, db) => context.mergeParams([api], [db])[0].status;

it('marks a value as changed if the quantity is different', () => {
  const db = { name: 'Capacitance', value: '100', unit: 'nF' };

  assert.equal(status({ ...db }, db), 'existing');
  assert.equal(status({ ...db, value: '10' }, db), 'changed');
  assert.equal(status({ ...db, unit: 'µF' }, db), 'changed');
});
