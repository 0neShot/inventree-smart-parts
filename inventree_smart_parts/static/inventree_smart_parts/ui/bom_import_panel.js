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

export function renderBomImportPanel(target, context) {
    if (!target || !context?.id) return;
    openPanel(target, context.id, (show) => start(context, show));
}

function start(context, showNode) {
    const failed = new Map(); // MPN -> why its part was not created
    let file = null;
    let state = null;
    let message = '';
    let busy = false;

    /** Run one action at a time and show its result or error. */
    async function run(action) {
        if (busy) return;
        busy = true;
        message = '';
        show();
        try {
            await action();
        } catch (error) {
            message = `SmartParts: ${error.message}`;
        } finally {
            busy = false;
            show();
        }
    }

    // The server keeps nothing, so every step sends the file
    async function send(action) {
        const form = new FormData();
        form.append('action', action);
        form.append('file', file);
        const answer = await request(`${PLUGIN}/api/v1/bom-import/${context.id}/`, form);
        state = answer;
        return answer;
    }

    async function choose(chosen) {
        file = chosen;
        state = null;
        failed.clear();
        if (file) await send('check');
    }

    async function create() {
        failed.clear();
        const { job } = await send('create');
        const result = await finished(job);
        for (const { mpn, error } of result.errors) failed.set(mpn.toLowerCase(), error);
        if (!result.failed) return open();
        await send('check');
        message = `${count(result.failed, 'part')} could not be created. The reasons are below.`;
    }

    function finished(job) {
        return new Promise((resolve, reject) => {
            followJob(`${PLUGIN}/batch/status/${job}/`, {
                onProgress(progress) {
                    message = `Creating parts: ${describeJob(progress)}`;
                    if (progress.waiting) message += '. Is InvenTree\u2019s background worker running?';
                    show();
                    if (progress.status === 'completed') resolve(progress);
                },
                onInterrupted() {
                    message = 'InvenTree does not answer at the moment. The import goes on.';
                    show();
                },
                onError: (reason) => reject(new Error(reason)),
            });
        });
    }

    async function open() {
        const { session } = await send('open');
        message = 'The rows are open in InvenTree\u2019s importer. Check and import them there.';
        // What is in the BOM changes there
        context.importer.open(session, { onClose: () => run(() => send('check')) });
    }

    function show() {
        const root = element('div');
        root.style.cssText = 'padding:16px;line-height:1.5;overflow-wrap:anywhere';
        root.append(
            element('p', 'Choose a BOM from Altium or another program (.csv or .xlsx). It needs a column with the MPN, and designators or quantities.'),
            fileField()
        );
        const status = message || (busy ? 'Reading the file\u2026' : '');
        if (status) {
            const line = element('p', status);
            line.setAttribute('role', 'status');
            line.style.fontWeight = '600';
            root.append(line);
        }
        if (state) showState(root);
        if (busy) for (const item of root.querySelectorAll('button')) item.disabled = true;
        showNode(root);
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
        const missing = rows.filter((row) => row.status === 'missing');
        const known = rows.filter((row) => row.status === 'found').length;
        root.append(element('p', `${known} of ${count(rows.length, 'line')} belong to a part in InvenTree.`));

        const buttons = element('div');
        buttons.style.cssText = 'display:flex;gap:8px;flex-wrap:wrap;margin-bottom:16px';
        // Creating is the way to go until it was tried for all of them
        const retry = missing.every((row) => failed.has(row.mpn.toLowerCase()));
        const openButton = button(missing.length && !retry ? 'Open the import without them' : 'Open the import', retry, () => run(open));
        buttons.append(openButton);
        if (missing.length) {
            const parts = count(new Set(missing.map((row) => row.mpn.toLowerCase())).size, 'part');
            const label = retry ? `Try to create ${parts} again` : `Create ${parts} and open the import`;
            buttons[retry ? 'append' : 'prepend'](button(label, !retry, () => run(create)));
        }
        root.append(buttons);

        const remarks = rows.map((row) => [row, remarkOf(row)]).filter(([, remark]) => remark);
        if (remarks.length) root.append(list(remarks));
        if (state.skipped) {
            root.append(element('p', `${count(state.skipped, 'row')} without MPN and designator left out, such as the bare board.`));
        }
    }

    /** What the user should know about a line, or nothing. */
    function remarkOf(row) {
        if (row.status === 'missing') {
            return failed.get(row.mpn.toLowerCase()) || 'Not in InvenTree yet';
        }
        if (row.status === 'ambiguous') return 'Several parts have this MPN. Pick one in the import.';
        if (row.status === 'no_mpn') return 'No MPN. Pick the part in the import, or delete the row there.';
        const remarks = [];
        if (row.other_manufacturer) {
            remarks.push(`The file says ${row.manufacturer}, the part is from ${row.other_manufacturer}.`);
        }
        if (row.in_bom) remarks.push('Already in this BOM. The import would add it again.');
        return remarks.join(' ');
    }

    /** One block per line. Its two halves stand below each other if space is short. */
    function list(remarks) {
        const root = element('ul');
        root.style.cssText = 'list-style:none;margin:0 0 12px;padding:0';
        for (const [row, remark] of remarks) {
            const item = element('li');
            item.style.cssText =
                'display:flex;flex-wrap:wrap;gap:4px 24px;padding:10px 0;' +
                'border-top:1px solid var(--mantine-color-default-border,#ccc)';
            const line = lineOf(row);
            const text = element('div', remark);
            line.style.cssText = 'flex:1 1 280px;min-width:0';
            text.style.cssText = 'flex:1 1 280px;min-width:0';
            item.append(line, text);
            root.append(item);
        }
        return root;
    }

    function lineOf(row) {
        const root = element('div');
        const label = row.mpn || row.description || 'Without a name';
        const name = row.part ? link(label, `/web/part/${row.part}/`) : element('span', label);
        name.style.fontWeight = '600';
        root.append(name);
        const shown = row.references.slice(0, MAX_REFERENCES).join(', ');
        const more = row.references.length - MAX_REFERENCES;
        const details = [`${row.amount}\u00d7`, more > 0 ? `${shown} and ${more} more` : shown];
        const line = element('div', details.filter(Boolean).join(' '));
        line.title = row.references.join(', ');
        root.append(line);
        return root;
    }

    show();
    return show;
}
