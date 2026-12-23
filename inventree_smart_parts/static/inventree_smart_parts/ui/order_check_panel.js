/**
 * Panel on the page of an assembly: which parts of its BOM cannot be ordered yet,
 * and the supplier parts that direct suppliers and distributors can add.
 */

import './scanner_global.js';
import { button, count, element, link, openPanel, request } from './panel_helpers.js';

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

// What is shown of long lists
const MAX_REFERENCES = 12;
const MAX_OFFERS = 5;

export function renderOrderCheckPanel(target, context) {
    if (!target || !context?.id) return;
    openPanel(target, context.id, (show) => start(context.id, show));
}

function start(id, showNode) {
    const url = `${API}/bom-check/${id}/`;
    const found = new Map(); // part id -> { offers, errors } or { failed }
    const expanded = new Set(); // parts whose further offers are open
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

    async function add(rows, skus) {
        let created = 0;
        let problem = '';
        for (const row of rows) {
            const body = skus ? { add: true, skus } : { add: true };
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
        root.style.cssText = 'padding:16px;line-height:1.5;overflow-wrap:anywhere';
        const status = message || (busy && !state ? 'Loading\u2026' : '');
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
        root.append(buttons, list(rows));
    }

    /** One block per part. Its two halves stand below each other if space is short. */
    function list(rows) {
        const root = element('ul');
        root.style.cssText = 'list-style:none;margin:0;padding:0';
        for (const row of rows) {
            const item = element('li');
            item.style.cssText =
                'display:flex;flex-wrap:wrap;gap:8px 24px;' +
                'padding:12px 0;border-top:1px solid var(--mantine-color-default-border,#ccc)';
            const part = partOf(row);
            const status = statusOf(row);
            part.style.cssText = 'flex:1 1 240px;min-width:0';
            status.style.cssText = 'flex:1.5 1 460px;min-width:0';
            item.append(part, status);
            root.append(item);
        }
        return root;
    }

    function partOf(row) {
        const root = element('div');
        const name = link(row.name, `/web/part/${row.part}/`);
        name.style.fontWeight = '600';
        root.append(name);
        const mpns = row.mpns.filter((mpn) => mpn !== row.name);
        if (mpns.length) root.append(element('div', `MPN: ${mpns.join(', ')}`));
        if (row.references.length) {
            const shown = row.references.slice(0, MAX_REFERENCES).join(', ');
            const more = row.references.length - MAX_REFERENCES;
            const line = element('div', more > 0 ? `${shown} and ${more} more` : shown);
            line.title = row.references.join(', ');
            root.append(line);
        }
        return root;
    }

    function statusOf(row) {
        const result = found.get(row.part);
        if (!result) return element('div', REASONS[row.reason] || row.reason);

        const root = element('div');
        const offers = result.offers.map((offer) => offerOf(row, offer));
        root.append(...offers.slice(0, MAX_OFFERS));
        if (offers.length > MAX_OFFERS) {
            const more = element('details');
            more.append(element('summary', `${count(offers.length - MAX_OFFERS, 'more offer')}`), ...offers.slice(MAX_OFFERS));
            more.open = expanded.has(row.part);
            more.addEventListener('toggle', () => expanded[more.open ? 'add' : 'delete'](row.part));
            root.append(more);
        }
        if (result.failed) root.append(element('div', result.failed));
        else if (!offers.length) root.append(element('div', 'No offer found'));
        const errors = Object.keys(result.errors);
        if (errors.length) root.append(element('div', `No answer from: ${errors.join(', ')}`));
        return root;
    }

    /** Fixed columns, so that order number, stock and button line up in all offers. */
    function offerOf(row, offer) {
        const root = element('div');
        root.style.cssText =
            'display:grid;grid-template-columns:minmax(0,1fr) 7.5em 3.5em;gap:0 12px;align-items:start;margin-bottom:6px';

        const label = `${offer.supplier} ${offer.sku}`;
        const name = element('div');
        name.append(/^https?:/.test(offer.url) ? link(label, offer.url) : element('span', label));
        if (!offer.same_manufacturer) {
            const manufacturer = element('div', `Other manufacturer: ${offer.manufacturer || 'unknown'}`);
            manufacturer.style.cssText = 'font-size:0.85em;color:var(--mantine-color-dimmed,inherit)';
            name.append(manufacturer);
        }

        const stock = element('div', offer.stock == null ? '' : `${offer.stock.toLocaleString()} in stock`);
        stock.style.cssText = 'text-align:right;font-variant-numeric:tabular-nums';
        root.append(name, stock);

        if (!offer.same_manufacturer) {
            const addOne = button('Add', false, () => run(() => add([row], [offer.sku])));
            addOne.style.padding = '0 10px';
            addOne.setAttribute('aria-label', `Add ${label}`);
            root.append(addOne);
        }
        return root;
    }

    run(load);
    return show;
}
