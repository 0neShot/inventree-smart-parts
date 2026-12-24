/**
 * "Direct Suppliers" under "Purchasing": all companies that sell their parts
 * themselves, for example sponsors. They are added and removed here. The tab on the
 * page of a manufacturer does the same for one, see direct_supplier_panel.js.
 */

import { mergeView } from './company_merge_view.js';
import { addParts } from './direct_supplier_panel.js';
import { button, count, DIMMED, element, input, line, link, note, onEnter, openPanel, pageOf, request, WARNING } from './panel_helpers.js';

const URL = '/plugin/smartparts/api/v1/direct-suppliers/';

// Companies on one page of the list
const PAGE_SIZE = 15;

// While someone types, the search waits for this long
const TYPING_MS = 250;

export function renderDirectSuppliersPage(target, context) {
    if (!target) return;
    openPanel(target, 'direct-suppliers', (show) => {
        const root = directSuppliers(context?.context);
        const draw = () => show(root);
        draw();
        return draw;
    });
}

export function directSuppliers({ can_change: canChange = false, can_merge: canMerge = false } = {}) {
    const page = element('div');
    page.style.cssText = 'max-width:900px;padding:8px 0;line-height:1.5;overflow-wrap:anywhere';
    const status = element('p');
    status.setAttribute('role', 'status');
    status.style.cssText = 'min-height:1.5em;margin:8px 0;font-weight:600';
    const field = input('Name of the company');
    const found = element('div');
    found.style.marginTop = '8px';
    const hint = element('div');
    const list = element('div');

    let companies = null;
    let matches = null; // { text, companies } of the last search
    let shown = 0; // page of the list
    let busy = false;
    let timer;
    let asked = 0;

    /** Run one action at a time and show its result or error. */
    async function run(action) {
        if (busy) return;
        busy = true;
        status.textContent = '';
        draw();
        try {
            await action();
        } catch (error) {
            status.textContent = error.message;
        }
        busy = false;
        await load();
    }

    async function load() {
        try {
            const answer = await request(URL);
            companies = answer.companies.filter((company) => company.enabled);
            hint.replaceChildren(
                ...(answer.events_enabled
                    ? []
                    : [
                          note(
                              'Parts that are added by hand are not completed automatically, because "Enable event integration" is off in the plugin settings of InvenTree.',
                              WARNING
                          ),
                      ])
            );
        } catch (error) {
            status.textContent = error.message;
        }
        draw();
    }

    async function search() {
        clearTimeout(timer);
        const text = field.value.trim();
        const mine = ++asked;
        let answer = null;
        if (text) {
            try {
                answer = (await request(`${URL}?search=${encodeURIComponent(text)}`)).companies;
            } catch (error) {
                if (mine === asked) status.textContent = error.message;
            }
        }
        if (mine !== asked) return; // something else was typed meanwhile
        matches = answer && { text, companies: answer };
        draw();
    }

    function clearSearch() {
        clearTimeout(timer);
        asked += 1;
        field.value = '';
        matches = null;
    }

    const add = (company) =>
        run(async () => {
            await addParts(company.id, (answer, text) => {
                status.textContent = `${company.name}: ${text}`;
            });
            clearSearch();
        });

    const create = (name) =>
        run(async () => {
            const answer = await request(URL, { name });
            status.textContent = `${answer.name} is created and can be chosen in purchase orders.`;
            clearSearch();
        });

    const remove = (company) =>
        run(async () => {
            const answer = await request(`${URL}${company.id}/`, { enabled: false });
            const text = [`${company.name} is removed, ${count(answer.deactivated, 'supplier part')} deactivated.`];
            if (answer.in_open_orders) text.push(`${answer.in_open_orders} stay active because of open orders.`);
            if (answer.is_supplier) text.push('The company stays a supplier in InvenTree.');
            status.textContent = text.join(' ');
        });

    /** Show the merge in place of the page, until it is done or cancelled. */
    function openMerge(company) {
        const view = mergeView(company, async (text) => {
            page.replaceChildren(...content);
            if (!text) return;
            clearSearch();
            status.textContent = text;
            await load();
        });
        page.replaceChildren(view);
    }

    function mergeButton(company) {
        return canMerge ? [action('Merge', false, () => openMerge(company), company.name)] : [];
    }

    function action(label, primary, does, name) {
        const item = button(label, primary, does);
        item.disabled = busy;
        if (busy) item.style.opacity = '.5';
        item.setAttribute('aria-label', `${label}: ${name}`);
        return item;
    }

    function draw() {
        found.replaceChildren(...(matches ? drawMatches() : []));
        if (!companies) {
            list.replaceChildren(element('p', 'Loading…'));
        } else if (!companies.length) {
            list.replaceChildren(note('There are none yet.'));
        } else {
            list.replaceChildren(
                ...pageOf(companies, shown, PAGE_SIZE, drawCompany, (wanted) => {
                    shown = wanted;
                    draw();
                })
            );
        }
    }

    function drawMatches() {
        const { text, companies: hits } = matches;
        const rows = hits.map((company) =>
            line(
                nameOf(company, count(company.manufacturer_parts, 'part')),
                null,
                [
                    company.enabled
                        ? element('span', 'Already in the list')
                        : action('Add', true, () => add(company), company.name),
                    ...mergeButton(company),
                ]
            )
        );
        if (!hits.some((company) => company.same_name)) {
            const name = element('div');
            name.append(
                element('strong', text),
                note(
                    hits.length
                        ? 'Not in InvenTree yet. Only create it if it is none of the companies above.'
                        : 'Not in InvenTree yet. Write it as the distributors write the manufacturer.'
                )
            );
            rows.push(line(name, null, [action('Create and add', !hits.length, () => create(text), text)]));
        }
        return rows;
    }

    function drawCompany(company) {
        const parts = count(company.manufacturer_parts, 'part');
        const name = nameOf(company, company.missing ? `${parts}, ${company.missing} cannot be ordered yet` : parts);
        if (company.similar_companies.length) {
            const similar = note('Not included, but similar: ', WARNING);
            company.similar_companies.forEach((other, index) => {
                if (index) similar.append(element('span', ', '));
                similar.append(link(other.name, `/web/purchasing/manufacturer/${other.id}/`));
            });
            name.append(similar);
        }
        const buttons = [];
        if (canChange && company.missing) {
            buttons.push(action(`Add ${company.missing}`, true, () => add(company), company.name));
        }
        if (canChange) buttons.push(action('Remove', false, () => remove(company), company.name));
        buttons.push(...mergeButton(company));
        return line(name, null, buttons);
    }

    const content = [
        element(
            'p',
            'Companies that sell their parts to you themselves, for example sponsors. You can choose them as supplier in a purchase order. All their parts get a supplier part with the MPN as order number, new ones too.'
        ),
        hint,
    ];
    if (canChange) {
        field.addEventListener('input', () => {
            clearTimeout(timer);
            if (!busy) status.textContent = '';
            timer = setTimeout(search, TYPING_MS);
        });
        onEnter(field, search);
        field.style.maxWidth = '420px';
        const label = element('label', 'Add a company');
        label.style.cssText = 'display:block;font-weight:600;max-width:420px';
        label.append(field);
        content.push(label, found);
    }
    const title = element('strong', 'Your direct suppliers');
    title.style.cssText = 'display:block;margin-bottom:4px';
    content.push(status, title, list);
    page.append(...content);
    load();
    return page;
}

function nameOf(company, text) {
    const root = element('div');
    root.append(link(company.name, `/web/purchasing/manufacturer/${company.id}/`), note(text));
    return root;
}
