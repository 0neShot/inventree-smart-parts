/**
 * The page of SmartParts for everyone, in InvenTree's "System Overview" under "Plugin
 * Provided": what is missing, the distributors, the activity log and the scanner
 * test. Administrators have the same in the Admin Center, see admin_page.js.
 */

import './barcode_input.js';
import { button, DIMMED, element, input, line, onEnter, openPanel, pager, request, sectionOf, WARNING } from './panel_helpers.js';

const URL = '/plugin/smartparts/';

const GOOD = 'var(--mantine-color-green-text,#2b8a3e)';
const BAD = 'var(--mantine-color-red-text,#c92a2a)';

// Entries on one page of the log
const MAX_ENTRIES = 15;

const FIELDS = [
    ['Label format', 'source'],
    ['Part number', 'mpn'],
    ['Quantity', 'quantity'],
    ['Batch', 'batch'],
    ['Order number of the distributor', 'supplier_sku'],
    ['Purchase order', 'po_number'],
];

export function renderStatusPage(target, context) {
    if (!target) return;
    openPanel(target, 'smartparts', (show) => {
        const checks = context?.context?.checks || [];
        const root = element('div');
        root.style.cssText = 'max-width:1100px;padding:8px 0;line-height:1.5;overflow-wrap:anywhere';
        root.append(statusOf(checks));
        if (checks.some((check) => !check.ok)) {
            root.append(dimmed('Only administrators can change this.'));
        }
        root.append(distributorsView(), activityView(false), scannerView());
        const draw = () => show(root);
        draw();
        return draw;
    });
}

export function statusOf(checks) {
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

/** Each distributor with the requests that are left, and a test of the connection. */
export function distributorsView() {
    const { root, content } = openSection('Distributors');
    const message = dimmed('Loading\u2026');
    content.append(message);

    function row(distributor) {
        const state = element('div');
        const result = element('div');
        result.setAttribute('role', 'status');

        const showState = ({ state: name, left }) => {
            if (name === 'off') state.textContent = 'Off';
            else if (name === 'no_key') state.textContent = 'The key is missing in the settings';
            else state.textContent = left?.text || '';
            state.style.color = name === 'no_key' ? WARNING : left?.low ? BAD : DIMMED;
        };
        const test = button('Test', false, async () => {
            test.disabled = true;
            result.style.color = '';
            result.textContent = 'Testing\u2026';
            try {
                const answer = await request(`${URL}api/test-connection/${distributor.source}/`);
                result.textContent = answer.message;
                result.style.color = answer.success ? GOOD : BAD;
                if (distributor.state === 'ready') showState({ state: 'ready', left: answer.usage });
            } catch (error) {
                result.textContent = `The test failed: ${error.message}`;
                result.style.color = BAD;
            }
            test.disabled = false;
        });
        test.setAttribute('aria-label', `Test ${distributor.name}`);
        showState(distributor);
        const name = element('div');
        name.append(element('strong', distributor.name), result);
        return line(name, state, [test]);
    }

    request(`${URL}api/v1/status/`).then(
        ({ distributors }) => content.replaceChildren(...distributors.map(row)),
        (error) => {
            message.textContent = `The distributors cannot be loaded: ${error.message}`;
        }
    );
    return root;
}

/** Who did what. Administrators can also clear the log. */
export function activityView(isAdmin) {
    const { root, content } = openSection('Recent activity');
    const level = element('select');
    level.setAttribute('aria-label', 'Level');
    for (const [value, label] of [['', 'All'], ['INFO', 'Info'], ['WARNING', 'Warnings'], ['ERROR', 'Errors']]) {
        const option = element('option', label);
        option.value = value;
        level.append(option);
    }
    level.style.cssText = input('').style.cssText;
    const user = input('User name');
    const refresh = button('Refresh', false, () => load());
    const buttons = [refresh];
    if (isAdmin) {
        const clear = button('Clear', false, async () => {
            // A second click, because there is no way back
            if (clear.textContent === 'Clear') {
                clear.textContent = 'Really?';
                return;
            }
            clear.textContent = 'Clear';
            try {
                await request(`${URL}api/logs/clear/`, {});
            } catch (error) {
                rows.replaceChildren(dimmed(`Not cleared: ${error.message}`));
                return;
            }
            await load();
        });
        buttons.push(clear);
    }
    const rows = element('div');
    content.append(line(level, user, buttons), rows);

    let latest = 0;

    async function load(page = 0) {
        const mine = ++latest;
        const start = page * MAX_ENTRIES;
        // One more than shown, to know whether there is another page
        const query = new URLSearchParams({
            limit: MAX_ENTRIES + 1,
            offset: start,
            level: level.value || '',
            user: user.value.trim(),
        });
        let logs;
        try {
            ({ logs } = await request(`${URL}api/logs/?${query}`));
        } catch (error) {
            const reason = error.status === 403 ? 'You need the permission to view parts.' : `The log cannot be loaded: ${error.message}`;
            if (mine === latest) rows.replaceChildren(dimmed(reason));
            return;
        }
        if (mine !== latest) return; // another filter or page was chosen meanwhile
        const shown = logs.slice(0, MAX_ENTRIES);
        const isLast = logs.length === shown.length;
        rows.replaceChildren(...shown.map(entryRow));
        if (!logs.length) rows.append(dimmed('No entries.'));
        if (page || !isLast) {
            const text = shown.length ? `${start + 1}\u2013${start + shown.length}` : '';
            rows.append(pager(text, page, isLast, load));
        }
    }

    level.addEventListener('change', () => load());
    user.addEventListener('change', () => load());
    load();
    return root;
}

function entryRow(entry) {
    const root = element('div');
    root.style.cssText =
        'display:flex;flex-wrap:wrap;gap:0 16px;padding:6px 0;' +
        'border-top:1px solid var(--mantine-color-default-border,#ccc)';
    const time = dimmed((entry.timestamp || '').replace('T', ' ').slice(0, 19));
    time.style.flex = '0 0 160px';
    const what = element('div');
    what.style.cssText = 'flex:1 1 260px;min-width:0';
    const message = element('span', entry.message);
    if (entry.level !== 'INFO') {
        const warning = entry.level === 'WARNING';
        const mark = element('strong', warning ? 'Warning: ' : 'Error: ');
        mark.style.color = warning ? WARNING : BAD;
        what.append(mark);
    }
    what.append(message);
    if (entry.details) what.append(dimmed(entry.details));
    const who = dimmed([entry.user, entry.source].filter(Boolean).join(' \u00b7 '));
    who.style.flex = '0 0 140px';
    root.append(time, what, who);
    return root;
}

/** Shows what a scanner sends, and what SmartParts reads in it. */
export function scannerView() {
    const { root } = sectionOf(
        'Scanner test',
        'Click into the field and scan a label. The test shows whether your scanner sends everything, and what SmartParts reads. Nothing is booked.'
    );
    const { keyToChar, fixLayout, isLabel, shieldKey } = window.SmartPartsBarcodeInput;
    const field = input('Scan here');
    field.setAttribute('data-smartparts-scan-test', ''); // scanner_global.js leaves it alone
    const result = element('div');
    result.setAttribute('role', 'status');

    // A field cannot hold control characters, so the keys are collected
    let typed = '';
    let timer = null;

    async function finish() {
        clearTimeout(timer);
        const visible = typed.replace(/[\x00-\x1f]/g, '');
        const raw = visible && visible === field.value ? typed : field.value || typed;
        typed = '';
        field.value = '';
        if (!raw) return;
        result.replaceChildren(dimmed('Reading\u2026'));
        const label = await window.SmartPartsBarcodeInput.read(raw);
        result.replaceChildren(...scanResult(fixLayout(raw), raw, label));
    }

    field.addEventListener('keydown', (event) => {
        if (event.key === 'Enter') {
            event.preventDefault();
            finish();
            return;
        }
        const char = keyToChar(event);
        if (!char) return;
        if (!field.value) typed = '';
        shieldKey(event, typed);
        typed += char;
        // Some scanners send no Enter after a long label. Then a pause ends the scan.
        clearTimeout(timer);
        if (isLabel(typed)) timer = setTimeout(finish, 300);
    });
    root.append(line(field, null, [button('Read', true, finish)]), result);
    return root;
}

function scanResult(text, raw, label) {
    const [verdict, isGood] = verdictOf(text);
    const heading = element('p', verdict);
    heading.style.cssText = `margin:8px 0;font-weight:600;color:${isGood ? GOOD : BAD}`;
    const fields = FIELDS.map(([name, key]) => {
        const value = label[key];
        return line(dimmed(name), element('div', value || value === 0 ? String(value) : '\u2013'), []);
    });
    const codes = [...raw].map((char) => char.charCodeAt(0).toString(16).padStart(2, '0')).join(' ');
    return [
        heading,
        ...fields,
        details('What the scanner sent', raw.replace(/[\x00-\x1f]/g, (char) => `<${CONTROL[char] || char.charCodeAt(0)}>`)),
        details('The same as hex codes', codes),
    ];
}

const CONTROL = { '\x1d': 'GS', '\x1e': 'RS', '\x04': 'EOT' };

/** What the scan says about the settings of the scanner, and whether that is good. */
function verdictOf(text) {
    if (!/^\s*\[\)>/.test(text)) return ['The scanner works. This code has no separators to check, scan a DataMatrix label for that.', true];
    if (text.includes('\x1d')) return ['The scanner sends the whole label with its separators.', true];
    return [
        'The scanner leaves out the separators (GS, ASCII 29) between the fields, so SmartParts has to guess where they end. ' +
            'Set the scanner to send control characters, or to send ~ instead of GS.',
        false,
    ];
}

function details(title, text) {
    const root = element('details');
    const content = element('pre', text);
    content.style.cssText = 'margin:4px 0;white-space:pre-wrap;overflow-wrap:anywhere';
    root.append(element('summary', title), content);
    return root;
}

function openSection(title) {
    const root = element('section');
    root.style.cssText = 'margin-top:16px';
    const heading = element('h3', title);
    heading.style.cssText = 'margin:0 0 4px;font-size:1.1em;font-weight:600';
    const content = element('div');
    root.append(heading, content);
    return { root, content };
}

function dimmed(text) {
    const root = element('div', text);
    root.style.color = DIMMED;
    return root;
}
