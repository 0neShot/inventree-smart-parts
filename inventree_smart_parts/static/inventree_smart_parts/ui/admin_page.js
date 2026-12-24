/**
 * The page of SmartParts in InvenTree's Admin Center, under "Plugin Provided": all
 * that status_page.js has for everyone, and the lists that SmartParts learns.
 */

import { button, countOf, element, input, line, link, onEnter, openPanel, pageOf, request, sectionOf, WARNING } from './panel_helpers.js';
import { activityView, distributorsView, scannerView, statusOf } from './status_page.js';

const URL = '/plugin/smartparts/api/v1/mapping-lists/';

// Entries on one page of a list
const MAX_ROWS = 15;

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
    openPanel(target, 'smartparts', (show) => start(context?.context || {}, show));
}

function start({ checks = [], settings_url: settingsUrl }, showNode) {
    const root = element('div');
    root.style.cssText = 'max-width:1100px;padding:8px 0;line-height:1.5;overflow-wrap:anywhere';
    const message = element('p');
    message.setAttribute('role', 'status');
    message.style.cssText = 'font-weight:600;margin:8px 0';
    const body = element('div');
    root.append(statusOf(checks));
    if (settingsUrl) root.append(link('Settings of SmartParts', settingsUrl));
    root.append(distributorsView(), message, body, activityView(true), scannerView());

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
    const pages = new Map(); // key of a group -> the page of it that is shown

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

    /** One page of the rows. */
    function rowsOf(entries, key) {
        return pageOf(entries, pages.get(key) || 0, MAX_ROWS, row, (page) => {
            pages.set(key, page);
            draw();
        });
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
        pages.delete('search');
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
        'Distributors sent these, and SmartParts does not know them. Choose one of your parameters, or ignore them. The most frequent ones come first.'
    );
    const rows = element('div');
    root.append(rows);
    let shown = 0; // the page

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
        const turn = (page) => {
            shown = page;
            draw();
        };
        rows.replaceChildren(...pageOf(entries, shown, MAX_ROWS, row, turn));
    }

    draw();
    return { node: root, draw };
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
