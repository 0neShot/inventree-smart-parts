/**
 * Fills in the category that SmartParts found in InvenTree's "Import Supplier Part".
 *
 * InvenTree has no way for a plugin to suggest one. The server therefore puts the ID at
 * the end of the hit's own ID, which is part of the label of its import button. The
 * field belongs to React and ignores changes to the page, so this calls the same
 * function as a choice of the user. If InvenTree changes, the field just stays as it is.
 */

const HIT_BUTTON = 'action-button-import-part-';
const NOW_BUTTON = '[aria-label="action-button-import-part-now"]';
// A tree or a list, depending on how InvenTree shows categories
const FIELD = 'input[aria-label="tree-field-field"], input[aria-label="related-field-field"]';

/** The category in "action-button-import-part-<number>|<name>|<category>", or null. */
export function readCategory(label) {
  if (!label?.startsWith(HIT_BUTTON)) return null;
  const parts = label.split('|');
  return parts.length === 3 && /^\d+$/.test(parts[2]) ? Number(parts[2]) : null;
}

/** Returns whether the field was found. */
export function setCategory(input, category) {
  const key = Object.keys(input).find((name) => name.startsWith('__reactFiber$'));
  for (let fiber = key && input[key]; fiber; fiber = fiber.return) {
    const definition = fiber.memoizedProps?.fieldDefinition;
    if (definition) {
      if (definition.model !== 'partcategory' || !definition.onValueChange) return false;
      definition.onValueChange(category);
      return true;
    }
  }
  return false;
}

function start() {
  let category = null;

  new MutationObserver(() => {
    const button = category && document.querySelector(NOW_BUTTON);
    const input = button?.closest('[role="dialog"]')?.querySelector(FIELD);
    if (!input) return;
    const found = category;
    category = null; // only once, so that the user can pick another one
    setCategory(input, found);
  }).observe(document.body, { childList: true, subtree: true });

  document.addEventListener(
    'click',
    (event) => {
      const label = event.target.closest?.('button')?.getAttribute('aria-label');
      if (label?.startsWith(HIT_BUTTON)) category = readCategory(label);
    },
    true
  );
}

if (typeof document !== 'undefined' && !window._smartparts_import_dialog) {
  window._smartparts_import_dialog = true;
  start();
}
