/**
 * Fills in the category that SmartParts found in InvenTree's "Import Supplier Part".
 *
 * InvenTree has no way for a plugin to suggest one. The server therefore puts the ID at
 * the end of the hit's own ID, which is part of the label of its import button. The
 * field belongs to React and ignores changes to the page, so this calls the same
 * function as a choice of the user. If InvenTree changes, the field just stays as it is.
 *
 * It also asks before a part is created whose MPN another manufacturer's part has. The
 * server puts that manufacturer behind the category.
 */

const HIT_BUTTON = 'action-button-import-part-';
const NOW_LABEL = 'action-button-import-part-now';
// A tree or a list, depending on how InvenTree shows categories
const FIELD = 'input[aria-label="tree-field-field"], input[aria-label="related-field-field"]';

/** "action-button-import-part-<number>|<name>|<category>|<other manufacturer>" */
function readHit(label) {
  const parts = label?.startsWith(HIT_BUTTON) ? label.split('|') : [];
  return parts.length === 3 || parts.length === 4 ? parts : [];
}

/** The category of a hit, or null. */
export function readCategory(label) {
  const category = readHit(label)[2];
  return /^\d+$/.test(category) ? Number(category) : null;
}

/** The question before a hit is imported, or null if there is nothing to agree to. */
export function readQuestion(label) {
  const other = readHit(label)[3];
  if (!other) return null;
  return (
    `InvenTree already has a part with this MPN from ${other}. ` +
    'The same MPN from another manufacturer is a different part.\n\n' +
    'Create a separate part?'
  );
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

/**
 * Remember what a click on a hit says, and ask before the import of such a hit.
 *
 * @param state { category, question } of the hit that was clicked last
 * @param ask   shows the question and returns whether the user agrees
 */
export function handleClick(event, state, ask) {
  const button = event.target.closest?.('button');
  const label = button?.getAttribute('aria-label');
  // Its label begins like the ones of the hits
  if (label === NOW_LABEL) {
    if (state.question && !ask(state.question)) {
      event.preventDefault();
      event.stopPropagation();
    }
  } else if (label?.startsWith(HIT_BUTTON)) {
    state.category = readCategory(label);
    state.question = readQuestion(label);
  }
}

function start() {
  const state = { category: null, question: null };

  new MutationObserver(() => {
    const button = state.category && document.querySelector(`[aria-label="${NOW_LABEL}"]`);
    const input = button?.closest('[role="dialog"]')?.querySelector(FIELD);
    if (!input) return;
    const found = state.category;
    state.category = null; // only once, so that the user can pick another one
    setCategory(input, found);
  }).observe(document.body, { childList: true, subtree: true });

  // Before React gets the click
  document.addEventListener('click', (event) => handleClick(event, state, (text) => window.confirm(text)), true);
}

if (typeof document !== 'undefined' && !window._smartparts_import_dialog) {
  window._smartparts_import_dialog = true;
  start();
}
