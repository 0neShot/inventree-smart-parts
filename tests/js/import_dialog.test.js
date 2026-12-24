// InvenTree's import dialog has no way to suggest a category, so SmartParts fills in
// the field through React. If InvenTree changes, the dialog must work as without it.
const assert = require('node:assert');
const { it } = require('node:test');
const path = require('node:path');

const SCRIPT = path.join(__dirname, '../../inventree_smart_parts/static/inventree_smart_parts/ui/import_dialog.js');

const field = (definition) => ({
  '__reactFiber$x1': {
    memoizedProps: { id: 'input' },
    return: { memoizedProps: null, return: { memoizedProps: { fieldDefinition: definition }, return: null } },
  },
});

it('reads the category from the button of a hit', async () => {
  const { readCategory } = await import(SCRIPT);
  const prefix = 'action-button-import-part-';

  assert.equal(readCategory(`${prefix}C5423|LM358DR|12`), 12);
  assert.equal(readCategory(`${prefix}C5423|LM358DR|`), null);
  assert.equal(readCategory(`${prefix}12345`), null); // another plugin
  assert.equal(readCategory(null), null);
});

it('picks the category as if the user did', async () => {
  const { setCategory } = await import(SCRIPT);
  const picked = [];
  const definition = { model: 'partcategory', value: 3, onValueChange: (id) => picked.push(id) };

  assert.equal(setCategory(field(definition), 12), true);
  assert.deepEqual(picked, [12]);
});

it('leaves the dialog alone if it does not look as expected', async () => {
  const { setCategory } = await import(SCRIPT);

  assert.equal(setCategory({}, 12), false);
  assert.equal(setCategory(field({ model: 'part', onValueChange: assert.fail }), 12), false);
  assert.equal(setCategory(field({ model: 'partcategory' }), 12), false);
});

it('asks before a part is created that another manufacturer has too', async () => {
  const { readCategory, readQuestion } = await import(SCRIPT);
  const prefix = 'action-button-import-part-';

  assert.match(readQuestion(`${prefix}C5423|1N4148|12|Vishay`), /this MPN from Vishay\./);
  assert.equal(readCategory(`${prefix}C5423|1N4148|12|Vishay`), 12);
  assert.equal(readQuestion(`${prefix}C5423|1N4148|12`), null);
  assert.equal(readQuestion('another button'), null);
});

it('imports such a hit only if the user agrees', async () => {
  const { handleClick } = await import(SCRIPT);
  const state = {};
  const click = (label, answer) => {
    const asked = [];
    let stopped = false;
    const button = { getAttribute: () => label };
    handleClick(
      { target: { closest: () => button }, preventDefault() {}, stopPropagation() { stopped = true; } },
      state,
      (question) => { asked.push(question); return answer; }
    );
    return [asked.length, stopped];
  };
  const now = 'action-button-import-part-now';

  click('action-button-import-part-C1|1N4148|12|Vishay');
  assert.deepEqual(click(now, false), [1, true]);
  assert.deepEqual(click(now, true), [1, false]);
  click('action-button-import-part-C2|1N4149|12');
  assert.deepEqual(click(now, false), [0, false]);
});
