/**
 * Panel on the page of a manufacturer that sells its parts itself.
 *
 * Shows which supplier parts are missing and turns the switch on or off.
 */

import './scanner_global.js';

const REASONS = {
    no_mpn: 'the manufacturer part has no MPN',
    part_inactive: 'the part is inactive',
    part_not_purchaseable: 'the part is not purchaseable',
};

export function renderDirectSupplierPanel(target, context) {
    if (!target || !context?.id) return;

    const url = `/plugin/smartparts/api/v1/direct-suppliers/${context.id}/`;
    let busy = false;
    let message = '';

    async function request(options) {
        const response = await fetch(url, options);
        const isJson = (response.headers.get('content-type') || '').includes('json');
        const answer = isJson ? await response.json() : {};
        if (!response.ok) {
            throw new Error(answer.detail || `HTTP ${response.status}`);
        }
        return answer;
    }

    function post(enabled) {
        return request({
            method: 'POST',
            headers: { 'Content-Type': 'application/json', 'X-CSRFToken': csrfToken() },
            body: JSON.stringify({ enabled }),
        });
    }

    async function run(action) {
        if (busy) return;
        busy = true;
        for (const button of target.querySelectorAll('button')) button.disabled = true;
        try {
            show(await action());
        } catch (error) {
            const line = element('p', `SmartParts: ${error.message}`);
            line.setAttribute('role', 'alert');
            line.style.color = 'var(--mantine-color-red-text, #c92a2a)';
            target.prepend(line);
            for (const button of target.querySelectorAll('button')) button.disabled = false;
        } finally {
            busy = false;
        }
    }

    async function turnOn() {
        let created = 0;
        let reactivated = 0;
        let answer;
        do {
            answer = await post(true);
            created += answer.created;
            reactivated += answer.reactivated;
            message = `${count(created, 'supplier part')} created`;
            if (reactivated) message += `, ${reactivated} activated again`;
            if (answer.missing) show(answer, true);
        } while (answer.missing && answer.created);
        message += '.';
        return answer;
    }

    async function turnOff() {
        const answer = await post(false);
        message = `${count(answer.deactivated, 'supplier part')} deactivated.`;
        if (answer.in_open_orders) {
            message += ` ${answer.in_open_orders} stay active because of open orders.`;
        }
        return answer;
    }

    function show(state, disabled = false) {
        const root = element('div');
        root.style.cssText = 'padding:16px;max-width:760px;line-height:1.5';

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
            buttons.append(button(label, true, turnOn));
        } else {
            if (state.missing) {
                buttons.append(button(`Add ${count(state.missing, 'supplier part')}`, true, turnOn));
            }
            buttons.append(button('Turn off', false, turnOff));
        }
        for (const item of buttons.children) item.disabled = disabled;
        root.append(buttons);

        target.replaceChildren(root);
    }

    function button(label, primary, action) {
        const item = element('button', label);
        item.type = 'button';
        item.style.cssText =
            'padding:8px 16px;border-radius:4px;font:inherit;font-weight:600;cursor:pointer;' +
            (primary
                ? 'border:1px solid transparent;background:var(--mantine-primary-color-filled,#4263eb);color:#fff'
                : 'border:1px solid currentColor;background:transparent;color:inherit');
        item.addEventListener('click', () => run(action));
        return item;
    }

    target.replaceChildren(element('p', 'Loading…'));
    run(() => request());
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

function count(number, noun) {
    return `${number} ${noun}${number === 1 ? '' : 's'}`;
}

// Names come from the database, so they are only ever set as text.
function element(tag, text) {
    const item = document.createElement(tag);
    if (text) item.textContent = text;
    return item;
}

function link(text, href) {
    const item = element('a', text);
    item.href = href;
    return item;
}

function csrfToken() {
    const cookie = document.cookie.split('; ').find((entry) => entry.startsWith('csrftoken='));
    return cookie ? decodeURIComponent(cookie.slice('csrftoken='.length)) : '';
}
