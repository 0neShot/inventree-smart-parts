/**
 * Panel on the page of an assembly: which parts of its BOM cannot be ordered yet,
 * and the supplier parts that direct suppliers and distributors can add.
 */

import './scanner_global.js';
import { button, count, element, link, request } from './panel_helpers.js';

const API = '/plugin/smartparts/api/v1';

const REASONS = {
    direct_supplier: 'Can be added, the manufacturer is a direct supplier',
    no_supplier_part: 'No supplier part',
    supplier_parts_inactive: 'All supplier parts or suppliers are inactive',
    no_mpn: 'No supplier part, and no MPN to search for',
    part_inactive: 'The part is inactive',
    part_not_purchaseable: 'The part is not purchaseable',
    empty_assembly: 'An assembly without a BOM and without a supplier part',
};

export function renderOrderCheckPanel(target, context) {
    if (!target || !context?.id) return;

    const url = `${API}/bom-check/${context.id}/`;
    const found = new Map(); // part id -> { offers, errors } or { failed }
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

    async function addDirect() {
        state = await request(url, {});
        message = `${count(state.created, 'supplier part')} created.`;
    }

    // One request per part, so that a long BOM does not time out
    async function search(rows) {
        for (const [index, row] of rows.entries()) {
            message = `Searching ${index + 1} of ${rows.length}: ${row.name}`;
            show();
            try {
                found.set(row.part, await request(`${API}/find-suppliers/${row.part}/`, {}));
            } catch (error) {
                found.set(row.part, { offers: [], errors: {}, failed: error.message });
            }
        }
        const hits = rows.filter((row) => found.get(row.part).offers.length).length;
        message = `Offers found for ${hits} of ${count(rows.length, 'part')}.`;
    }

    async function add(rows, sources) {
        let created = 0;
        let problem = '';
        for (const row of rows) {
            const body = sources ? { add: true, sources } : { add: true };
            try {
                created += (await request(`${API}/find-suppliers/${row.part}/`, body)).created;
            } catch (error) {
                problem = ` ${row.name}: ${error.message}`;
            }
        }
        await load();
        message = `${count(created, 'supplier part')} created.${problem}`;
    }

    function show() {
        const root = element('div');
        root.style.cssText = 'padding:16px;line-height:1.5';
        const status = message || (busy && !state ? 'Loading\u2026' : '');
        if (status) {
            const line = element('p', status);
            line.setAttribute('role', 'status');
            line.style.fontWeight = '600';
            root.append(line);
        }
        if (state) showState(root);
        if (busy) for (const item of root.querySelectorAll('button')) item.disabled = true;
        target.replaceChildren(root);
    }

    function showState(root) {
        if (!state.missing) {
            root.append(
                element('p', state.parts ? 'Every part of this BOM has an active supplier part.' : 'This BOM has no parts to order.')
            );
            return;
        }
        root.append(element('p', `${state.missing} of ${count(state.parts, 'part')} cannot be ordered yet.`));

        const rows = state.missing_parts;
        const direct = rows.filter((row) => row.reason === 'direct_supplier');
        const searchable = rows.filter((row) => row.reason === 'no_supplier_part');
        const ready = searchable.filter((row) =>
            found.get(row.part)?.offers.some((offer) => offer.same_manufacturer)
        );
        const buttons = element('div');
        buttons.style.cssText = 'display:flex;gap:8px;flex-wrap:wrap;margin-bottom:16px';
        if (direct.length) {
            buttons.append(
                button(`Add ${count(direct.length, 'part')} from direct suppliers`, true, () => run(addDirect))
            );
        }
        if (ready.length) {
            buttons.append(button(`Add offers for ${count(ready.length, 'part')}`, true, () => run(() => add(ready))));
        }
        if (searchable.length) {
            buttons.append(
                button(`Search distributors for ${count(searchable.length, 'part')}`, false, () => run(() => search(searchable)))
            );
        }
        root.append(buttons, table(rows));
    }

    function table(rows) {
        const wrapper = element('div');
        wrapper.style.overflowX = 'auto';
        const item = element('table');
        item.style.cssText = 'border-collapse:collapse;width:100%';
        item.append(line('th', ['Part', 'MPN', 'References', 'Status']));
        for (const row of rows) {
            item.append(
                line('td', [
                    link(row.name, `/web/part/${row.part}/`),
                    row.mpns.join(', '),
                    row.references.join(', '),
                    statusOf(row),
                ])
            );
        }
        wrapper.append(item);
        return wrapper;
    }

    function statusOf(row) {
        const cell = element('div', REASONS[row.reason] || row.reason);
        const result = found.get(row.part);
        if (!result) return cell;
        cell.textContent = '';

        for (const offer of result.offers) {
            const entry = element('div');
            entry.style.marginBottom = '4px';
            entry.append(
                /^https?:/.test(offer.url) ? link(`${offer.supplier} ${offer.sku}`, offer.url) : `${offer.supplier} ${offer.sku}`
            );
            if (offer.stock != null) entry.append(`, ${offer.stock} in stock`);
            if (!offer.same_manufacturer) {
                entry.append(`, manufacturer: ${offer.manufacturer || 'unknown'} `);
                entry.append(button(`Add ${offer.supplier}`, false, () => run(() => add([row], [offer.source]))));
            }
            cell.append(entry);
        }
        if (result.failed) cell.append(element('div', result.failed));
        else if (!result.offers.length) cell.append(element('div', 'No offer found'));
        const errors = Object.keys(result.errors);
        if (errors.length) cell.append(element('div', `No answer from: ${errors.join(', ')}`));
        return cell;
    }

    run(load);
}

function line(tag, cells) {
    const row = element('tr');
    for (const content of cells) {
        const cell = element(tag);
        cell.style.cssText =
            'text-align:left;vertical-align:top;padding:8px;border-bottom:1px solid var(--mantine-color-default-border,#ccc)';
        cell.append(content);
        row.append(cell);
    }
    return row;
}
