/**
 * Panel on the page of an assembly: reads a BOM file, creates the parts that are
 * missing, and opens InvenTree's own importer with the prepared rows.
 */

import './scanner_global.js';
import { describeJob, followJob } from './batch_progress.js';
import { button, count, element, link, openPanel, request } from './panel_helpers.js';

const PLUGIN = '/plugin/smartparts';

// What is shown of long lists
const MAX_REFERENCES = 12;

const COLUMNS = {
    mpn: 'MPN',
    manufacturer: 'Manufacturer',
    references: 'Designator',
    amount: 'Quantity',
    description: 'Description',
};

export function renderBomImportPanel(target, context) {
    if (!target || !context?.id) return;
    openPanel(target, context.id, (show) => start(context, show));
}

function start(context, showNode) {
    const failed = new Map(); // MPN -> why its part was not created
    const edits = {}; // number of a row in the file -> { mpn, manufacturer, separate_part }
    let columns = {}; // chosen by the user instead of the recognised ones
    let editing = null; // number of the first row of the line, and what was typed
    let file = null;
    let state = null;
    let status = null; // { text, kind: 'busy', 'done' or 'error', done, total }
    let busy = false;
    // To find an import again that went on without this page
    const jobKey = `smartparts-bom-import-${context.id}`;

    /** Run one action at a time and show its result or error. */
    async function run(action, text = 'Reading the file\u2026') {
        if (busy) return;
        busy = true;
        report(text);
        try {
            status = (await action()) || null;
        } catch (error) {
            status = { text: `SmartParts: ${error.message}`, kind: 'error' };
        } finally {
            busy = false;
            show();
        }
    }

    function report(text, done, total) {
        status = { text, kind: 'busy', done, total };
        show();
    }

    // The server keeps nothing, so every step sends the file
    async function send(action) {
        const form = new FormData();
        form.append('action', action);
        form.append('file', file);
        form.append('columns', JSON.stringify(columns));
        form.append('edits', JSON.stringify(edits));
        const answer = await request(`${PLUGIN}/api/v1/bom-import/${context.id}/`, form);
        state = answer;
        return answer;
    }

    async function choose(chosen) {
        file = chosen;
        state = null;
        editing = null;
        columns = {};
        for (const row of Object.keys(edits)) delete edits[row];
        failed.clear();
        if (file) await send('check');
    }

    async function chooseColumn(key, header) {
        const before = columns;
        columns = { ...columns, [key]: header };
        try {
            await send('check');
        } catch (error) {
            columns = before;
            throw error;
        }
    }

    async function correct(row, { mpn, manufacturer, separate = false }) {
        for (const number of row.rows) {
            edits[number] = { mpn, manufacturer, separate_part: separate ? 'yes' : '' };
        }
        editing = null;
        await send('check');
    }

    async function create() {
        failed.clear();
        const { job } = await send('create');
        sessionStorage.setItem(jobKey, job);
        const result = await finished(job);
        for (const { mpn, error } of result.errors) failed.set(mpn.toLowerCase(), error);
        if (!result.failed) return open('open');
        await send('check');
        return summary(result, 'The reasons are below.');
    }

    /** Show an import that was started before the page was left or loaded again. */
    async function resume(job) {
        const result = await finished(job);
        return summary(result, 'Choose the file again to go on.');
    }

    function summary(result, next) {
        return {
            text: `The parts are done: ${describeJob(result)}. ${next}`,
            kind: result.failed ? 'error' : 'done',
        };
    }

    async function finished(job) {
        try {
            return await new Promise((resolve, reject) => {
                followJob(`${PLUGIN}/batch/status/${job}/`, {
                    onProgress(progress) {
                        const { processed_rows: done, total_rows: total } = progress;
                        if (progress.status === 'completed') resolve(progress);
                        else if (progress.waiting) {
                            report('The import has started and waits for InvenTree\u2019s background worker.', done, total);
                        } else {
                            report(`The import is running: ${done} of ${count(total, 'part')} done. It goes on if you leave this page.`, done, total);
                        }
                    },
                    onInterrupted: () => report('InvenTree does not answer at the moment. The import goes on.'),
                    onError: (reason) => reject(new Error(reason)),
                });
            });
        } finally {
            sessionStorage.removeItem(jobKey);
        }
    }

    /** Open InvenTree's importer to add new lines ("open") or to "update" others. */
    async function open(action) {
        const { session, rows } = await send(action);
        const before = inBom(rows);
        // What is in the BOM changes there
        context.importer.open(session, { onClose: () => run(() => closed(before), 'Comparing with the BOM\u2026') });
        return { text: 'The rows are open in InvenTree\u2019s importer. Check and import them there.', kind: 'done' };
    }

    async function closed(before) {
        const { rows } = await send('check');
        const changed = inBom(rows) - before;
        return changed > 0
            ? { text: `Import finished: ${count(changed, 'line')} of the BOM added or updated.`, kind: 'done' }
            : { text: 'InvenTree\u2019s importer was closed. The BOM has not changed.', kind: 'error' };
    }

    function inBom(rows) {
        return rows.filter((row) => row.in_bom === 'same').length;
    }

    function show() {
        const root = element('div');
        root.style.cssText = 'padding:16px;line-height:1.5;overflow-wrap:anywhere';
        root.append(
            element('p', 'Choose a BOM from Altium or another program (.csv or .xlsx). You can check and correct what was read before anything is created.'),
            fileField()
        );
        if (state) showState(root);
        // Next to the buttons, where the user has just clicked
        const buttons = root.querySelector('[data-actions]');
        if (status && buttons) buttons.before(statusBox());
        else if (status) root.append(statusBox());
        if (busy) {
            for (const item of root.querySelectorAll('button, select, input')) {
                item.disabled = true;
                item.style.opacity = '0.5';
                item.style.cursor = 'not-allowed';
            }
        }
        showNode(root);
    }

    function statusBox() {
        const root = element('div');
        root.setAttribute('role', 'status');
        const color = { busy: 'blue', done: 'green', error: 'orange' }[status.kind];
        root.style.cssText =
            `padding:12px 16px;margin-bottom:12px;border-radius:4px;border-left:4px solid var(--mantine-color-${color}-6,${color});` +
            `background:var(--mantine-color-${color}-light,transparent)`;
        const text = element('div', status.text);
        text.style.fontWeight = '600';
        root.append(text);
        if (status.kind === 'busy') {
            // Without a value the bar only moves
            const bar = element('progress');
            bar.style.cssText = 'display:block;width:100%;margin-top:8px';
            if (status.done) {
                bar.max = status.total;
                bar.value = status.done;
            }
            root.append(bar);
        }
        return root;
    }

    function fileField() {
        const root = element('div');
        root.style.cssText = 'display:flex;flex-wrap:wrap;gap:8px 12px;align-items:center;margin-bottom:12px';
        const input = element('input');
        input.type = 'file';
        input.accept = '.csv,.txt,.xlsx';
        input.hidden = true;
        input.addEventListener('change', () => run(() => choose(input.files[0])));
        const pick = button(file ? 'Choose another file' : 'Choose file', !file, () => input.click());
        root.append(pick, input);
        if (file) root.append(element('span', file.name));
        return root;
    }

    function showState(root) {
        const rows = state.rows;
        root.append(columnFields());
        if (!rows.some((row) => row.mpn)) {
            root.append(element('p', 'No MPN was found. Please choose the column that has it.'));
        }
        if (!rows.length) return;
        const missing = rows.filter((row) => row.status === 'missing');
        const fresh = rows.filter((row) => !row.in_bom);
        const changed = rows.filter((row) => row.in_bom === 'changed').length;
        const same = rows.filter((row) => row.in_bom === 'same').length;
        const found = rows.filter((row) => row.status === 'found').length;
        root.append(element('p', `${found} of ${count(rows.length, 'line')} belong to a part in InvenTree.`));
        if (changed || same) {
            root.append(element('p', `This BOM already has some of them: ${same} unchanged, ${changed} different. Nothing is added twice.`));
        }

        const buttons = element('div');
        buttons.dataset.actions = '';
        buttons.style.cssText = 'display:flex;gap:8px;flex-wrap:wrap;margin-bottom:16px';
        // Creating is the way to go until it was tried for all of them
        const retry = missing.every((row) => failed.has(row.mpn.toLowerCase()));
        if (fresh.length) {
            const label = missing.length && !retry ? 'Open the import without them' : `Import ${count(fresh.length, 'new line')}`;
            buttons.append(button(label, retry, () => run(() => open('open'), 'Opening InvenTree\u2019s importer\u2026')));
        }
        if (changed) {
            buttons.append(button(`Update ${count(changed, 'line')}`, !fresh.length, () => run(() => open('update'), 'Opening InvenTree\u2019s importer\u2026')));
        }
        if (missing.length) {
            const parts = count(new Set(missing.map((row) => row.mpn.toLowerCase())).size, 'part');
            const label = retry ? `Try to create ${parts} again` : `Create ${parts} and open the import`;
            buttons[retry ? 'append' : 'prepend'](button(label, !retry, () => run(create, 'Starting the import\u2026')));
        }
        root.append(buttons);

        const lines = rows.map((row) => [row, remarkOf(row)]);
        showLines(root, 'Please check', lines.filter(([row]) => needsCheck(row)));
        showLines(root, 'Not in InvenTree yet', lines.filter(([row]) => !needsCheck(row) && row.status === 'missing'));
        showLines(root, 'In InvenTree', lines.filter(([row]) => !needsCheck(row) && row.status === 'found'));
        showExtra(root);
        if (state.skipped) {
            root.append(element('p', `${count(state.skipped, 'row')} without MPN and designator left out, such as the bare board.`));
        }
    }

    /** Parts may be added by hand, so they are only named and never removed. */
    function showExtra(root) {
        const items = state.not_in_file;
        // In a first import they only say what the user added before
        if (!items.length || !state.rows.some((row) => row.in_bom)) return;
        const heading = element('h4', `In the BOM, but not in the file (${items.length})`);
        heading.style.margin = '16px 0 8px';
        const names = element('ul');
        names.style.cssText = 'margin:0 0 12px;padding-left:20px';
        for (const item of items) {
            const line = element('li');
            line.append(link(item.part_name, `/web/part/${item.part}/`), ` ${item.amount}\u00d7 ${item.reference}`);
            names.append(line);
        }
        root.append(heading, element('p', 'They stay in the BOM. If they are no longer used, remove them there.'), names);
    }

    /** Which column of the file is used for what. */
    function columnFields() {
        const root = element('div');
        root.style.cssText =
            'display:grid;grid-template-columns:repeat(auto-fit,minmax(150px,1fr));gap:8px 12px;align-items:end;margin-bottom:12px';
        for (const [key, name] of Object.entries(COLUMNS)) {
            const select = element('select');
            select.append(new Option('Not in the file', ''));
            for (const header of state.headers) select.append(new Option(header, header));
            select.value = state.columns[key];
            select.addEventListener('change', () => run(() => chooseColumn(key, select.value)));
            root.append(field(`Column for ${name}`, select));
        }
        return root;
    }

    function field(name, input) {
        const root = element('label', name);
        root.style.cssText = 'display:block;min-width:0;font-size:0.875em';
        input.style.cssText =
            'display:block;box-sizing:border-box;width:100%;padding:6px 8px;border-radius:4px;' +
            'font:inherit;font-size:1rem;color:inherit;background:var(--mantine-color-body,transparent);' +
            'border:1px solid var(--mantine-color-default-border,#ccc)';
        root.append(input);
        return root;
    }

    function needsCheck(row) {
        return Boolean(
            row.doubt || row.other_manufacturer || ['changed', 'several'].includes(row.in_bom) ||
            !['found', 'missing'].includes(row.status) || failed.has(row.mpn.toLowerCase())
        );
    }

    function showLines(root, title, lines) {
        if (!lines.length) return;
        const heading = element('h4', `${title} (${lines.length})`);
        heading.style.margin = '16px 0 8px';
        root.append(heading, list(lines));
    }

    /** What the user should know about a line, or nothing. */
    function remarkOf(row) {
        const remarks = row.doubt ? [row.doubt] : [];
        if (row.status === 'missing') remarks.push(failed.get(row.mpn.toLowerCase()));
        if (row.status === 'missing' && row.separate_part) {
            remarks.push('Will be created as a separate part, because another manufacturer has this MPN too.');
        }
        if (row.status === 'ambiguous' && !row.other_manufacturer) {
            remarks.push('Several parts have this MPN. Pick one in the import.');
        }
        if (row.status === 'no_mpn') {
            remarks.push('No MPN. Enter it here, pick the part in the import, or delete the row there.');
        }
        if (row.other_manufacturer) {
            const parts = row.status === 'ambiguous' ? 'the parts with this MPN are' : 'the part is';
            remarks.push(`The file says ${row.manufacturer}, ${parts} from ${row.other_manufacturer}.`);
        }
        if (row.in_bom === 'same') remarks.push('Already in this BOM.');
        if (row.in_bom === 'changed') {
            remarks.push(`The BOM has ${row.bom_amount}\u00d7 ${row.bom_reference}`.trim() + '. "Update" changes that.');
        }
        if (row.in_bom === 'several') {
            remarks.push('This BOM has the part more than once, and not like the file. Please change it there.');
        }
        return remarks.filter(Boolean).join(' ');
    }

    /** One block per line. Its two halves stand below each other if space is short. */
    function list(lines) {
        const root = element('ul');
        root.style.cssText = 'list-style:none;margin:0 0 12px;padding:0';
        for (const [row, remark] of lines) {
            const item = element('li');
            item.style.cssText =
                'display:flex;flex-wrap:wrap;gap:4px 24px;padding:10px 0;' +
                'border-top:1px solid var(--mantine-color-default-border,#ccc)';
            const line = lineOf(row);
            const text = element('div');
            if (remark) text.append(element('div', remark));
            if (editing?.row === row.rows[0]) {
                text.append(editor(row));
            } else {
                const buttons = element('div');
                buttons.style.cssText = 'display:flex;gap:8px;flex-wrap:wrap;margin-top:4px';
                buttons.append(changeButton(row));
                if (row.other_manufacturer) buttons.append(separateButton(row));
                text.append(buttons);
            }
            line.style.cssText = 'flex:1 1 280px;min-width:0';
            text.style.cssText = 'flex:1 1 280px;min-width:0';
            item.append(line, text);
            root.append(item);
        }
        return root;
    }

    /** The user agrees that the MPN of another manufacturer is a different part. */
    function separateButton(row) {
        const { mpn, manufacturer } = row;
        const item = button('Create as a separate part', false, () =>
            run(() => correct(row, { mpn, manufacturer, separate: true }))
        );
        item.style.padding = '2px 10px';
        item.setAttribute('aria-label', `Create ${mpn} from ${manufacturer} as a separate part`);
        return item;
    }

    function changeButton(row) {
        const item = button('Change', false, () => {
            editing = { row: row.rows[0], mpn: row.mpn, manufacturer: row.manufacturer };
            show();
        });
        item.style.padding = '2px 10px';
        item.setAttribute('aria-label', `Change ${row.mpn || row.description || 'this line'}`);
        return item;
    }

    function editor(row) {
        const form = element('form');
        form.style.cssText = 'display:grid;gap:8px;margin-top:4px';
        for (const key of ['mpn', 'manufacturer']) {
            const input = element('input');
            input.value = editing[key];
            // The panel can be drawn again while someone types
            input.addEventListener('input', () => (editing[key] = input.value));
            form.append(field(COLUMNS[key], input));
        }
        const buttons = element('div');
        buttons.style.cssText = 'display:flex;gap:8px;flex-wrap:wrap';
        const apply = button('Apply', true, () => {});
        apply.type = 'submit';
        buttons.append(apply, button('Cancel', false, () => {
            editing = null;
            show();
        }));
        form.append(buttons);
        form.addEventListener('submit', (event) => {
            event.preventDefault();
            run(() => correct(row, editing));
        });
        return form;
    }

    function lineOf(row) {
        const root = element('div');
        const label = row.mpn || row.description || 'Without a name';
        const name = row.part ? link(label, `/web/part/${row.part}/`) : element('span', label);
        name.style.fontWeight = '600';
        root.append(name);
        const shown = row.references.slice(0, MAX_REFERENCES).join(', ');
        const more = row.references.length - MAX_REFERENCES;
        if (row.manufacturer) root.append(element('div', row.manufacturer));
        if (row.mpn && row.description) {
            const description = element('div', row.description);
            description.title = row.description;
            description.style.cssText = 'opacity:.7;overflow:hidden;text-overflow:ellipsis;white-space:nowrap';
            root.append(description);
        }
        const details = [`${row.amount}\u00d7`, more > 0 ? `${shown} and ${more} more` : shown];
        const line = element('div', details.filter(Boolean).join(' '));
        line.title = row.references.join(', ');
        root.append(line);
        return root;
    }

    const job = sessionStorage.getItem(jobKey);
    if (job) run(() => resume(job), 'Looking for the import that is running\u2026');
    else show();
    return show;
}
