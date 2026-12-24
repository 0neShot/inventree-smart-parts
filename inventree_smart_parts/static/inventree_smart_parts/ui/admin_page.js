/**
 * The page of SmartParts in InvenTree's Admin Center, under "Plugin Provided": what
 * is missing, and the lists that SmartParts learns. Only for administrators.
 */

import { button, element, openPanel, request } from './panel_helpers.js';

const URL = '/plugin/smartparts/api/v1/mapping-lists/';

// What is shown of long lists until someone asks for all
const MAX_ROWS = 15;

const WARNING = 'var(--mantine-color-orange-text,#d9480f)';
const PROBLEMS = 'Your category does not exist any more';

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
        // "Passive > Resistors > Chip" is in the group "Passive", and there in "Resistors > Chip"
        groupsOf(entry) {
            if (entry.missing) return [PROBLEMS];
            const [top, ...below] = entry.value.split(' > ');
            return below.length ? [top, below.join(' > ')] : [top];
        },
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
        groupsOf: (entry) => [entry.ignored ? 'Ignored' : 'Assigned'],
    },
];

export function renderAdminPage(target, context) {
    if (!target) return;
    openPanel(target, 'smartparts', (show) => start(context?.context?.checks || [], show));
}

function start(checks, showNode) {
    const root = element('div');
    root.style.cssText = 'max-width:1100px;padding:8px 0;line-height:1.5;overflow-wrap:anywhere';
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
        section.after(message);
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

/** One list: a search, the entries in groups that can be opened, and a line to add one. */
function listView(list, getState, send) {
    const { root, about, setCount } = sectionOf(list.title, list.about);
    const rows = element('div');
    const filter = input('Search');
    const listId = `smartparts-${list.key}`;
    const choices = element('datalist');
    choices.id = listId;
    let changing = null; // name of the entry that is being changed
    const opened = new Map(); // key of a group -> whether someone opened or closed it
    const complete = new Set(); // keys of the groups that show all of their rows

    const valueInput = (value) => {
        const field = input(list.value, value);
        if (list.choices) field.setAttribute('list', listId);
        return field;
    };

    const save = async (name, value, ignored = false) => {
        const entry = { list: list.key, name, ...(ignored ? { ignored } : { value }) };
        return send(about, entry, `Saved: ${name}`);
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

        // The group already says it, except in the search
        const known = list.key === 'categories' && !entry.missing && !filter.value.trim();
        const value = known || entry.ignored ? null : element('div', entry.value);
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
            send(about, { list: list.key, name: entry.name, remove: true }, `Removed: ${entry.name}`);
        });
        change.setAttribute('aria-label', `Change ${entry.name}`);
        return line(element('div', entry.name), value, [change, remove]);
    }

    /** The rows, and a button for the others if there are many. */
    function rowsOf(entries, key) {
        const shown = complete.has(key) ? entries : entries.slice(0, MAX_ROWS);
        const nodes = shown.map(row);
        if (entries.length > shown.length) {
            nodes.push(
                button(`Show all ${entries.length}`, false, () => {
                    complete.add(key);
                    draw();
                })
            );
        }
        return nodes;
    }

    /** The entries below their groups. A closed group has no rows yet. */
    function groupsOf(entries, level = 0, parent = '') {
        const groups = new Map();
        const direct = [];
        for (const entry of entries) {
            const name = list.groupsOf?.(entry)[level];
            if (name === undefined) direct.push(entry);
            else groups.set(name, [...(groups.get(name) || []), entry]);
        }
        const names = [...groups.keys()].sort(
            (a, b) => (b === PROBLEMS) - (a === PROBLEMS) || a.localeCompare(b)
        );
        const nodes = names.map((name) => {
            const inside = groups.get(name);
            const key = `${parent}\n${name}`;
            const fill = () => groupsOf(inside, level + 1, key);
            return group(name, inside.length, opened.get(key) ?? name === PROBLEMS, fill, (open) =>
                opened.set(key, open)
            );
        });
        return [...rowsOf(direct, parent), ...nodes];
    }

    function draw() {
        const entries = getState()[list.key];
        const wanted = filter.value.trim().toLowerCase();
        setCount(entries.length, entries.filter((entry) => entry.missing).length);
        filter.style.display = entries.length > 10 ? '' : 'none';
        choices.replaceChildren(
            ...(getState()[list.choices] || []).map((choice) => {
                const option = element('option');
                option.value = choice;
                return option;
            })
        );
        if (wanted) {
            const found = entries.filter((entry) => `${entry.name}\n${entry.value}`.toLowerCase().includes(wanted));
            rows.replaceChildren(...rowsOf(found, 'search'));
            if (!found.length) rows.append(element('p', 'Nothing found.'));
        } else {
            rows.replaceChildren(...groupsOf(entries));
            if (!entries.length) rows.append(element('p', 'No entries yet.'));
        }
    }

    filter.style.cssText += ';margin:8px 0';
    filter.addEventListener('input', () => {
        complete.delete('search');
        draw();
    });
    root.append(choices, filter, rows, group('Add an entry', null, false, () => [addLine]));
    draw();
    return { node: root, draw };
}

/** Parameters that distributors sent and SmartParts does not know. */
function unknownView(getState, send) {
    const { root, about, setCount } = sectionOf(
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
        const save = () => send(about, { ...change, value: field.value }, `Saved: ${entry.name}`);
        onEnter(field, save);
        return line(name, field, [
            button('Save', true, save),
            button('Ignore', false, () => send(about, { ...change, ignored: true }, `Ignored: ${entry.name}`)),
        ]);
    }

    function draw() {
        const entries = getState().unknown_parameters;
        root.style.display = entries.length ? '' : 'none';
        setCount(entries.length);
        rows.replaceChildren(...entries.slice(0, MAX_ROWS).map(row));
        if (entries.length > MAX_ROWS) {
            rows.append(element('p', `${entries.length - MAX_ROWS} more, the most frequent ones are shown first.`));
        }
    }

    draw();
    return { node: root, draw };
}

/** A list that is closed at first, so that all lists fit on the screen. */
function sectionOf(title, description) {
    const root = element('details');
    root.style.cssText = 'margin-top:8px;padding:8px 0;border-top:1px solid var(--mantine-color-default-border,#ccc)';
    const heading = element('summary');
    heading.style.cssText = 'cursor:pointer;font-size:1.1em;font-weight:600';
    const about = element('p', description);
    about.style.cssText = 'margin:4px 0 8px;color:var(--mantine-color-dimmed,inherit)';
    root.append(heading, about);
    return {
        root,
        about,
        setCount(number, wrong = 0) {
            heading.replaceChildren(element('span', title), countOf(number));
            if (!wrong) return;
            const note = element('span', ` ${wrong} to correct`);
            note.style.cssText = `font-weight:400;color:${WARNING}`;
            heading.append(note);
        },
    };
}

/** A group that gets its content when it is opened. */
function group(name, number, open, fill, onToggle) {
    const root = element('details');
    root.style.cssText = 'padding:6px 0 6px 16px;border-top:1px solid var(--mantine-color-default-border,#ccc)';
    const heading = element('summary');
    heading.style.cssText = 'cursor:pointer;padding:2px 0';
    heading.append(element('span', name));
    if (number !== null) heading.append(countOf(number));
    if (name === PROBLEMS) heading.style.color = WARNING;
    const content = element('div');
    root.append(heading, content);
    let filled = false;
    const show = () => {
        if (root.open && !filled) {
            filled = true;
            content.append(...fill());
        }
    };
    root.open = open;
    show();
    root.addEventListener('toggle', () => {
        onToggle?.(root.open);
        show();
    });
    return root;
}

function countOf(number) {
    const root = element('span', ` (${number})`);
    root.style.cssText = 'font-weight:400;color:var(--mantine-color-dimmed,inherit)';
    return root;
}

/** Name, value if there is one, and buttons. They stand below each other if space is short. */
function line(name, value, buttons) {
    const root = element('div');
    root.style.cssText =
        'display:flex;flex-wrap:wrap;gap:8px 16px;align-items:center;' +
        'padding:8px 0;border-top:1px solid var(--mantine-color-default-border,#ccc)';
    name.style.flex = '1 1 220px';
    if (value) value.style.flex = '1 1 220px';
    const parts = value ? [name, value] : [name];
    for (const part of parts) part.style.minWidth = '0';
    const actions = element('div');
    actions.style.cssText = 'display:flex;gap:8px;flex:0 0 190px';
    for (const item of buttons) item.style.padding = '4px 12px';
    actions.append(...buttons);
    root.append(...parts, actions);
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
