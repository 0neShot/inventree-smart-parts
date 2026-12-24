/**
 * The lists of SmartParts in InvenTree's Admin Center, below the settings of the
 * plugin. InvenTree only shows them to administrators.
 */

import { button, element, openPanel, request } from './panel_helpers.js';

const URL = '/plugin/smartparts/api/v1/mapping-lists/';

// What is shown of long lists
const MAX_ROWS = 15;

const LISTS = [
    {
        key: 'categories',
        title: 'Learned categories',
        about:
            'Which category of a distributor belongs to which one of yours. ' +
            'SmartParts adds entries when you choose a category or move an imported part.',
        name: 'Category of the distributor',
        value: 'Your category',
        choices: 'category_choices',
    },
    {
        key: 'synonyms',
        title: 'Synonyms for categories',
        about: 'Words that distributors use, and yours. The common ones are built in.',
        name: 'For example: Bead',
        value: 'For example: Ferrite',
    },
    {
        key: 'parameters',
        title: 'Names of parameters',
        about: 'What distributors call a parameter, and which one of yours it is. Ignored ones are never imported.',
        name: 'Name at the distributor',
        value: 'Your parameter',
        choices: 'parameter_choices',
        canIgnore: true,
    },
];

export function renderPluginSettings(target, context) {
    if (!target) return;
    openPanel(target, 'smartparts', (show) => start(context?.context?.checks || [], show));
}

function start(checks, showNode) {
    const root = element('div');
    root.style.cssText = 'line-height:1.5;overflow-wrap:anywhere';
    const message = element('p');
    message.setAttribute('role', 'status');
    message.style.cssText = 'font-weight:600;margin:8px 0';
    const body = element('div');
    root.append(statusOf(checks), message, body);

    const views = [];
    let state = null;

    /**
     * Send one change and show the lists as they are now. The result is written into
     * the section that was used. Returns true if it worked.
     */
    async function send(section, change, done) {
        section.querySelector('p').after(message);
        message.textContent = 'Saving\u2026';
        try {
            state = await request(URL, change);
        } catch (error) {
            message.textContent = `Not saved: ${error.message}`;
            return false;
        }
        message.textContent = done;
        for (const view of views) view.draw();
        return true;
    }

    async function load() {
        message.textContent = 'Loading\u2026';
        try {
            state = await request(URL);
        } catch (error) {
            message.textContent = `The lists cannot be loaded: ${error.message}`;
            return;
        }
        message.textContent = '';
        views.push(unknownView(() => state, send));
        views.push(...LISTS.map((list) => listView(list, () => state, send)));
        body.append(...views.map((view) => view.node));
    }

    load();
    const draw = () => showNode(root);
    draw();
    return draw;
}

function statusOf(checks) {
    const root = element('div');
    const problems = checks.filter((check) => !check.ok);
    for (const problem of problems) {
        const box = element('div');
        box.style.cssText =
            'padding:8px 12px;margin-bottom:8px;border-radius:4px;border:1px solid var(--mantine-color-orange-6,#fd7e14)';
        const name = element('strong', problem.name);
        box.append(name, element('div', problem.text));
        root.append(box);
    }
    const working = checks.filter((check) => check.ok).map((check) => check.name);
    if (working.length) root.append(element('div', `Works: ${working.join(', ')}`));
    return root;
}

/** One list: a line to add an entry, a filter, and the entries. */
function listView(list, getState, send) {
    const root = sectionOf(list.title, list.about);
    const rows = element('div');
    const filter = input('Filter');
    const listId = `smartparts-${list.key}`;
    const choices = element('datalist');
    choices.id = listId;
    let changing = null; // name of the entry that is being changed

    const valueInput = (value) => {
        const field = input(list.value, value);
        if (list.choices) field.setAttribute('list', listId);
        return field;
    };

    const save = async (name, value, ignored = false) => {
        const entry = { list: list.key, name, ...(ignored ? { ignored } : { value }) };
        return send(root, entry, `Saved: ${name}`);
    };

    const newName = input(list.name);
    const newValue = valueInput('');
    const add = async (ignored) => {
        if (await save(newName.value, newValue.value, ignored)) {
            newName.value = '';
            newValue.value = '';
        }
    };
    const addLine = line(newName, newValue, [
        button('Add', true, () => add(false)),
        ...(list.canIgnore ? [button('Ignore', false, () => add(true))] : []),
    ]);
    onEnter(newValue, () => add(false));

    function row(entry) {
        if (changing === entry.name) {
            const field = valueInput(entry.value);
            const finish = async () => {
                changing = null;
                if (!(await save(entry.name, field.value))) {
                    changing = entry.name;
                }
            };
            const cancel = () => {
                changing = null;
                draw();
            };
            onEnter(field, finish);
            return line(element('div', entry.name), field, [
                button('Save', true, finish),
                button('Cancel', false, cancel),
            ]);
        }

        const value = element('div', entry.ignored ? 'Ignored' : entry.value);
        if (entry.missing) {
            const note = element('div', 'This category does not exist, the entry has no effect.');
            note.style.cssText = 'font-size:0.85em;color:var(--mantine-color-orange-text,#d9480f)';
            value.append(note);
        }
        const change = button('Change', false, () => {
            changing = entry.name;
            draw();
            rows.querySelector('input')?.focus();
        });
        const remove = button('Remove', false, () => {
            // A second click, because there is no way back
            if (remove.textContent === 'Remove') {
                remove.textContent = 'Really?';
                return;
            }
            send(root, { list: list.key, name: entry.name, remove: true }, `Removed: ${entry.name}`);
        });
        change.setAttribute('aria-label', `Change ${entry.name}`);
        return line(element('div', entry.name), value, [change, remove]);
    }

    function draw() {
        const entries = getState()[list.key];
        const wanted = filter.value.trim().toLowerCase();
        const found = entries.filter((entry) => `${entry.name}\n${entry.value}`.toLowerCase().includes(wanted));
        filter.style.display = entries.length > 10 ? '' : 'none';
        choices.replaceChildren(
            ...(getState()[list.choices] || []).map((choice) => {
                const option = element('option');
                option.value = choice;
                return option;
            })
        );
        rows.replaceChildren(...found.slice(0, MAX_ROWS).map(row));
        if (!found.length) rows.append(element('p', entries.length ? 'Nothing found.' : 'No entries yet.'));
        if (found.length > MAX_ROWS) {
            rows.append(element('p', `${found.length - MAX_ROWS} more. Use the filter to find them.`));
        }
    }

    filter.style.cssText += ';margin:8px 0';
    filter.addEventListener('input', draw);
    root.append(choices, addLine, filter, rows);
    draw();
    return { node: root, draw };
}

/** Parameters that distributors sent and SmartParts does not know. */
function unknownView(getState, send) {
    const root = sectionOf(
        'Unknown parameters',
        'Distributors sent these, and SmartParts does not know them. Choose one of your parameters, or ignore them.'
    );
    const rows = element('div');
    root.append(rows);

    function row(entry) {
        const name = element('div', entry.name);
        const times = element('span', ` (${entry.count}\u00d7)`);
        times.style.color = 'var(--mantine-color-dimmed,inherit)';
        name.append(times);
        const field = input('Your parameter');
        field.setAttribute('list', 'smartparts-parameters');
        const change = { list: 'parameters', name: entry.name };
        const save = () => send(root, { ...change, value: field.value }, `Saved: ${entry.name}`);
        onEnter(field, save);
        return line(name, field, [
            button('Save', true, save),
            button('Ignore', false, () => send(root, { ...change, ignored: true }, `Ignored: ${entry.name}`)),
        ]);
    }

    function draw() {
        const entries = getState().unknown_parameters;
        root.style.display = entries.length ? '' : 'none';
        rows.replaceChildren(...entries.slice(0, MAX_ROWS).map(row));
        if (entries.length > MAX_ROWS) {
            rows.append(element('p', `${entries.length - MAX_ROWS} more, the most frequent ones are shown first.`));
        }
    }

    draw();
    return { node: root, draw };
}

function sectionOf(title, about) {
    const root = element('section');
    root.style.marginTop = '24px';
    const heading = element('h4', title);
    heading.style.cssText = 'margin:0;font-size:1.1em';
    const text = element('p', about);
    text.style.cssText = 'margin:0 0 8px;color:var(--mantine-color-dimmed,inherit)';
    root.append(heading, text);
    return root;
}

/** Name, value and buttons. They stand below each other if space is short. */
function line(name, value, buttons) {
    const root = element('div');
    root.style.cssText =
        'display:flex;flex-wrap:wrap;gap:8px 16px;align-items:center;' +
        'padding:8px 0;border-top:1px solid var(--mantine-color-default-border,#ccc)';
    name.style.flex = '1 1 220px';
    value.style.flex = '1 1 220px';
    for (const part of [name, value]) part.style.minWidth = '0';
    const actions = element('div');
    actions.style.cssText = 'display:flex;gap:8px;flex:0 0 190px';
    for (const item of buttons) item.style.padding = '4px 12px';
    actions.append(...buttons);
    root.append(name, value, actions);
    return root;
}

function input(label, value = '') {
    const field = element('input');
    field.type = 'text';
    field.value = value;
    field.placeholder = label;
    field.setAttribute('aria-label', label);
    field.style.cssText =
        'padding:6px 10px;border-radius:4px;font:inherit;color:inherit;box-sizing:border-box;width:100%;' +
        'border:1px solid var(--mantine-color-default-border,#ccc);background:var(--mantine-color-default,transparent)';
    return field;
}

function onEnter(field, action) {
    field.addEventListener('keydown', (event) => {
        if (event.key === 'Enter') action();
    });
}
