/**
 * Merge a company into another one that is the same, such as "Wuerth" and "Würth":
 * choose the other one, see what moves, choose which one stays, merge.
 */

import { addParts } from './direct_supplier_panel.js';
import { button, count, element, input, line, link, note, onEnter, request, WARNING } from './panel_helpers.js';

const URL = '/plugin/smartparts/api/v1/direct-suppliers/';

const hrefOf = (company) => `/web/purchasing/manufacturer/${company.id}/`;

/** @param close called with the result, or without anything if nothing was merged */
export function mergeView(company, close) {
    const root = element('div');
    const status = element('p');
    status.setAttribute('role', 'status');
    status.style.cssText = `margin:8px 0;font-weight:600;color:${WARNING}`;
    const content = element('div');
    let asked = 0;

    /** Draw the answer, unless something else was asked meanwhile. */
    async function show(ask, draw) {
        const mine = ++asked;
        status.textContent = '';
        try {
            const answer = await ask();
            if (mine === asked) draw(answer);
        } catch (error) {
            if (mine === asked) status.textContent = error.message;
        }
    }

    function choose() {
        const field = input('Name of the other company', company.name);
        field.style.maxWidth = '420px';
        const found = element('div');
        found.style.marginTop = '8px';
        const search = () =>
            show(
                () => request(`${URL}?search=${encodeURIComponent(field.value.trim() || company.name)}`),
                (answer) => {
                    const others = answer.companies.filter((other) => other.id !== company.id);
                    found.replaceChildren(
                        ...others.map((other) => {
                            const name = element('div');
                            name.append(link(other.name, hrefOf(other)), note(count(other.manufacturer_parts, 'part')));
                            return line(name, null, [button('Choose', false, () => preview(other.id, company.id))]);
                        })
                    );
                    if (!others.length) found.append(note('No other company found. Search for another name.'));
                }
            );
        onEnter(field, search);
        const bar = element('div');
        bar.style.cssText = 'display:flex;flex-wrap:wrap;gap:8px';
        field.style.flex = '1 1 220px';
        bar.append(field, button('Search', true, search), button('Cancel', false, () => close()));
        content.replaceChildren(element('p', `Which company is the same as ${company.name}?`), bar, found);
        search();
    }

    function preview(source, target) {
        return show(() => request(`${URL}${target}/merge/?source=${source}`), drawPreview);
    }

    function drawPreview(plan) {
        const { source, target, problems } = plan;
        const text = element('p');
        text.append(link(source.name, hrefOf(source)), element('span', ' is merged into '), link(target.name, hrefOf(target)), element('span', '.'));

        const list = element('ul');
        const rows = [
            [plan.manufacturer_parts, 'manufacturer part', plan.combined_manufacturer_parts],
            [plan.supplier_parts, 'supplier part', plan.combined_supplier_parts],
            [plan.purchase_orders, 'purchase order'],
            [plan.other_orders, 'sales or return order'],
            [plan.stock_items, 'stock item'],
            [plan.contacts, 'contact'],
            [plan.addresses, 'address', 0, 'addresses'],
        ];
        for (const [number, noun, combined, plural] of rows) {
            if (!number) continue;
            const amount = number > 1 && plural ? `${number} ${plural}` : count(number, noun);
            const both = combined ? `, ${combined} of them at both companies and combined into one` : '';
            list.append(element('li', `${amount}${both}`));
        }
        const moves = list.children.length;

        const parts = [text, element('p', moves ? `This moves to ${target.name}:` : 'No parts or orders have to move.')];
        if (moves) parts.push(list);
        if (plan.combined_manufacturer_parts || plan.combined_supplier_parts) {
            parts.push(note(`If the details of a combined part differ, those of ${target.name} are kept.`));
        }
        if (plan.becomes_direct_supplier) parts.push(note(`${target.name} becomes a direct supplier.`));
        parts.push(note(`${source.name} is set inactive, not deleted. Later imports with this name use ${target.name}. You cannot undo the merge.`));
        for (const problem of problems) parts.push(note(`${problem}.`, WARNING));

        const bar = element('div');
        bar.style.cssText = 'display:flex;flex-wrap:wrap;gap:8px;margin-top:16px';
        const go = button(`Merge into ${target.name}`, true, () => merge(source, target, bar));
        go.disabled = problems.length > 0;
        if (go.disabled) go.style.opacity = '.5';
        bar.append(
            go,
            button(`Keep ${source.name} instead`, false, () => preview(target.id, source.id)),
            button('Back', false, choose),
            button('Cancel', false, () => close())
        );
        parts.push(bar);
        content.replaceChildren(...parts);
    }

    async function merge(source, target, bar) {
        for (const item of bar.children) item.disabled = true;
        bar.style.opacity = '.5';
        status.textContent = '';
        try {
            const answer = await request(`${URL}${target.id}/merge/`, { source: source.id });
            let text = `${source.name} is merged into ${target.name}.`;
            // Many parts need a supplier part, which is done in steps
            if (answer.enabled && answer.missing) {
                try {
                    await addParts(target.id, () => {});
                } catch (error) {
                    text += ` Some supplier parts are still missing: ${error.message}`;
                }
            }
            close(text);
        } catch (error) {
            status.textContent = error.message;
            for (const item of bar.children) item.disabled = false;
            bar.style.opacity = '1';
        }
    }

    const title = element('strong', 'Merge two companies');
    title.style.fontSize = '1.1em';
    root.append(title, status, content);
    choose();
    return root;
}
