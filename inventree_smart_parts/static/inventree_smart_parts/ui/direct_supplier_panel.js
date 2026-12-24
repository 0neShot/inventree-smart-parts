/**
 * Panel on the page of a manufacturer that sells its parts itself.
 *
 * Shows which supplier parts are missing and turns the switch on or off.
 */

import './scanner_global.js';
import { button, count, element, link, openPanel, request } from './panel_helpers.js';

const REASONS = {
    no_mpn: 'the manufacturer part has no MPN',
    part_inactive: 'the part is inactive',
    part_not_purchaseable: 'the part is not purchaseable',
};

export function renderDirectSupplierPanel(target, context) {
    if (!target || !context?.id) return;
    openPanel(target, context.id, (show) => start(context.id, show));
}

function start(id, showNode) {
    const url = `/plugin/smartparts/api/v1/direct-suppliers/${id}/`;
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

    async function load() {
        state = await request(url);
    }

    async function turnOn() {
        await addParts(id, (answer, text) => {
            state = answer;
            message = text;
            show();
        });
    }

    async function turnOff() {
        state = await request(url, { enabled: false });
        message = `${count(state.deactivated, 'supplier part')} deactivated.`;
        if (state.in_open_orders) {
            message += ` ${state.in_open_orders} stay active because of open orders.`;
        }
    }

    function show() {
        const root = element('div');
        root.style.cssText = 'padding:16px;max-width:760px;line-height:1.5;overflow-wrap:anywhere';

        if (!state) {
            root.append(element('p', message || 'Loading…'));
            showNode(root);
            return;
        }

        root.append(
            element(
                'p',
                state.enabled
                    ? `${state.name} sells its parts itself. New manufacturer parts get a supplier part with the MPN as SKU.`
                    : `Does ${state.name} sell its parts itself, for example as a sponsor? Then SmartParts can create the supplier parts, with the MPN as SKU.`
            )
        );
        if (message) {
            const line = element('p', message);
            line.setAttribute('role', 'status');
            line.style.fontWeight = '600';
            root.append(line);
        }

        if (state.missing) {
            root.append(element('p', `${count(state.missing, 'part')} cannot be ordered from ${state.name} yet:`));
            root.append(partList(state.missing_parts, state.missing));
        } else {
            root.append(element('p', 'No supplier part is missing.'));
        }
        if (state.skipped) {
            root.append(element('p', `${count(state.skipped, 'part')} left out:`));
            root.append(partList(state.skipped_parts, state.skipped));
        }
        if (state.similar_companies.length) {
            const line = element('p', 'Companies with a similar name have their own switch: ');
            state.similar_companies.forEach((company, index) => {
                if (index) line.append(', ');
                line.append(link(company.name, `/web/purchasing/manufacturer/${company.id}/`));
            });
            root.append(line);
        }
        if (state.enabled && !state.events_enabled) {
            root.append(
                element(
                    'p',
                    'Parts added outside SmartParts are not completed automatically, because "Enable event integration" is off in the plugin settings of InvenTree.'
                )
            );
        }

        const buttons = element('div');
        buttons.style.cssText = 'display:flex;gap:8px;flex-wrap:wrap;margin-top:16px';
        if (!state.enabled) {
            const todo = state.missing + state.paused;
            const label = todo ? `Turn on and add ${count(todo, 'supplier part')}` : 'Turn on';
            buttons.append(button(label, true, () => run(turnOn)));
        } else {
            if (state.missing) {
                buttons.append(button(`Add ${count(state.missing, 'supplier part')}`, true, () => run(turnOn)));
            }
            buttons.append(button('Turn off', false, () => run(turnOff)));
        }
        for (const item of buttons.children) item.disabled = busy;
        root.append(buttons);

        showNode(root);
    }

    run(load);
    return show;
}

/** Turn a company on, in steps because it can have many parts. Calls onStep(answer, message). */
export async function addParts(id, onStep) {
    let created = 0;
    let reactivated = 0;
    let answer;
    do {
        answer = await request(`/plugin/smartparts/api/v1/direct-suppliers/${id}/`, { enabled: true });
        created += answer.created;
        reactivated += answer.reactivated;
        const again = reactivated ? `, ${reactivated} activated again` : '';
        onStep(answer, `${count(created, 'supplier part')} created${again}.`);
    } while (answer.missing && answer.created);
}

function partList(rows, total) {
    const list = element('ul');
    list.style.cssText = 'max-height:260px;overflow:auto;margin:0 0 12px;padding-left:20px';
    for (const row of rows) {
        const item = element('li');
        item.append(link(row.mpn || row.part_name, `/web/part/${row.part}/`));
        if (row.reason) item.append(`: ${REASONS[row.reason] || row.reason}`);
        else if (row.part_name !== row.mpn) item.append(` (${row.part_name})`);
        list.append(item);
    }
    if (total > rows.length) list.append(element('li', `and ${total - rows.length} more`));
    return list;
}
