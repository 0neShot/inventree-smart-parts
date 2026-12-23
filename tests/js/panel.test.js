// InvenTree empties a panel and renders it again, for example when the window
// is resized. The panel must then show what it had, not start over.
const assert = require('node:assert');
const { it } = require('node:test');
const path = require('node:path');

const HELPERS = path.join(__dirname, '../../inventree_smart_parts/static/inventree_smart_parts/ui/panel_helpers.js');
const newTarget = () => ({ shown: null, replaceChildren(node) { this.shown = node; } });

it('draws a panel again without starting over', async () => {
  const { openPanel } = await import(HELPERS);
  const target = newTarget();
  let starts = 0;
  const start = (show) => {
    starts += 1;
    show('results');
    return () => show('results');
  };

  openPanel(target, 1, start);
  target.shown = null;
  openPanel(target, 1, start);

  assert.equal(target.shown, 'results');
  assert.equal(starts, 1);
});

it('ignores late results of the item that was shown before', async () => {
  const { openPanel } = await import(HELPERS);
  const target = newTarget();
  let showFirst;

  openPanel(target, 1, (show) => { showFirst = show; return () => {}; });
  openPanel(target, 2, (show) => { show('second'); return () => {}; });
  showFirst('first');

  assert.equal(target.shown, 'second');
});
