/**
 * The menu that fills the screen after a label was scanned.
 *
 * Each choice has a QR code. Scanning it and clicking it do the same, and nothing is
 * booked, created or printed before. What the label stands for and all rules are on
 * the server, see services/scan.py. scanner_global.js opens the menu and passes on
 * every scan while it is open.
 */

import { element, link, request } from './panel_helpers.js';
import { has, language, number, text } from './scan_texts.js';

const API = '/plugin/smartparts/api/v1/scan/';
const MENU_CODE = /^SPM\d{8}$/i;
const PRINT_KEY = 'smartparts-print-label';
const CODES_PER_REQUEST = 40;
const RESULTS = 8; // of a search for a location or category
const PER_SCREEN = 9; // choices that fit on the screen, with large QR codes
const ORDERS = 5; // next to the other choices, the rest is one step away
const TYPING_MS = 250;
const SOURCES = { mouser: 'Mouser', digikey: 'DigiKey', lcsc: 'LCSC', element14: 'element14', tme: 'TME' };

let menu = null;

export const isMenuCode = (code) => MENU_CODE.test(code.trim());
export const isOpen = () => Boolean(menu);

/**
 * Show what can be done with a label.
 *
 * @param code the text of the label
 * @param answer what the server said about it
 * @param go called with (model, id) to open something in InvenTree
 */
export function openMenu(code, answer, go) {
    menu?.close();
    menu = new ScanMenu(code, answer, go);
    menu.start();
    return menu;
}

/** Use a scan for the open menu. */
export const scanInMenu = (code) => menu.scanned(code);

/** Ask the server, with errors that can be shown to the user. */
export async function ask(path, body) {
    try {
        return await request(path.startsWith('/') ? path : API + path, body, language());
    } catch (error) {
        // Without a status there was no answer, 404 is while InvenTree loads its plugins
        const reason = !error.status || [404, 502, 503, 504].includes(error.status) ? 'offline' : error.status;
        const key = error.code ? `error_${error.code}` : `error_${reason}`;
        error.shown = has(key) ? text(key) : text('error', { reason: error.message });
        throw error;
    }
}

/** A short message in the corner. The link is optional: { label, href }. */
export function toast(message, kind = 'info', target) {
    addStyle();
    document.querySelector('.sp-toast')?.remove();
    const box = element('div', message);
    box.className = `sp-scan sp-toast sp-${kind}`;
    box.setAttribute('role', 'status');
    if (target) {
        const anchor = link(target.label, target.href);
        anchor.target = '_blank';
        anchor.rel = 'noopener';
        box.append(anchor);
    }
    document.body.append(box);
    setTimeout(() => box.remove(), target ? 20000 : 5000);
}

/** The offer to book another bag, shown next to the bag that has the same code. */
export async function offerAnother(code, go) {
    const box = element('aside');
    box.className = 'sp-scan sp-offer';
    const answer = await ask('codes/?count=1');
    const [qr] = answer.codes;
    const again = async () => {
        close();
        try {
            openMenu(code, await ask('', { barcode: code, another: true }), go);
        } catch (error) {
            toast(error.shown, 'error');
        }
    };
    const close = () => {
        box.remove();
        if (offer?.close === close) offer = null;
    };
    offer?.close();
    offer = { text: qr.text, again, close };

    const words = element('div');
    words.append(element('strong', text('bag_booked')), element('span', text('bag_another')));
    const action = element('button');
    action.type = 'button';
    action.className = 'sp-card';
    action.append(drawCode(qr.rows), words);
    action.addEventListener('click', again);
    box.append(action, closeButton(close));
    addStyle();
    document.body.append(box);
}

let offer = null;

/** Use a scan for the offer of another bag. Any other scan closes it. */
export function scanInOffer(code) {
    if (!offer) return false;
    const mine = offer.text === code.trim().toUpperCase();
    if (mine) offer.again();
    else offer.close();
    return mine;
}

class ScanMenu {
    constructor(code, answer, go) {
        this.code = code;
        this.go = go;
        this.pool = [];
        this.actions = new Map(); // text of a QR code on the screen -> what it does
        this.drawing = 0;
        this.print = stored(PRINT_KEY) === 'yes';
        this.location = null; // chosen by the user, instead of the default
        this.found = null; // what the distributors have, for an unknown part
        this.use(answer);

        addStyle();
        this.root = element('div');
        this.root.className = 'sp-scan sp-menu';
        this.root.lang = language();
        this.root.tabIndex = -1;
        this.root.setAttribute('role', 'dialog');
        this.root.setAttribute('aria-modal', 'true');
        this.onKey = (event) => {
            if (event.key === 'Escape') this.close();
        };
        this.onLeave = () => this.close(); // The menu belongs to the page behind it
    }

    use(answer) {
        this.answer = answer;
        this.label = answer.label;
        // A second bag with the code of one that is booked already
        this.another ||= answer.another;
        this.quantity ??= answer.label.quantity;
    }

    start() {
        document.body.append(this.root);
        document.addEventListener('keydown', this.onKey);
        window.addEventListener('popstate', this.onLeave);
        // Not a choice: the Enter at the end of a scan would press it
        this.root.focus();
        this.showStart();
    }

    close() {
        this.root.remove();
        document.removeEventListener('keydown', this.onKey);
        window.removeEventListener('popstate', this.onLeave);
        clearTimeout(this.typing);
        this.closed = true;
        if (menu === this) menu = null;
    }

    // ── Scans while the menu is open ────────────────────────────────

    async scanned(code) {
        if (this.busy) return;
        const action = this.actions.get(code.trim().toUpperCase());
        if (action) {
            action();
        } else if (isMenuCode(code)) {
            this.say(text('old_code'));
        } else {
            await this.run('reading', async () => {
                const answer = await ask('', { barcode: code });
                if (answer.model !== 'stocklocation' || this.screen.final) this.say(text('finish_first'));
                else if (answer.structural) this.say(text('structural', { location: answer.path }));
                else this.setLocation(answer);
            });
        }
    }

    setLocation(location) {
        this.location = { id: location.id, path: location.path };
        const then = this.screen.withLocation;
        if (then) return then();
        this.say(text('location_set', { location: location.path }), 'info');
        return undefined;
    }

    // ── What to show ────────────────────────────────────────────────

    showStart() {
        const { parts, can } = this.answer;
        if (parts.length > 1) return this.showParts();
        if (parts.length === 1) return this.showKnown();
        if (!can.create) return this.show({ question: text('cannot_create') });
        const number = this.label.mpn || this.label.sku;
        return number ? this.search({ mpn: number }) : this.showMpn(text('enter_mpn'));
    }

    showParts() {
        this.show({
            question: text('choose_part'),
            choices: this.answer.parts.map((part) => ({
                title: part.name,
                hint: part.description,
                action: () => this.reload(part.id),
            })),
        });
    }

    /** Get everything about a part that is in InvenTree, and show it. */
    reload(part, notice) {
        return this.run('reading', async () => {
            this.use(await ask('', { barcode: this.code, part }));
            this.found = null;
            this.showKnown();
            if (notice) this.say(notice);
        });
    }

    showKnown() {
        const { can, orders, stock, delivered, parts } = this.answer;
        const placed = can.receive && can.book ? orders.filter((line) => line.placed) : [];
        const waiting = orders.find((line) => !line.placed);
        const choices = [];

        if (placed.length === 1) choices.push(...this.receiveChoices(placed[0]));
        else choices.push(...this.orderChoices(placed));

        const add = this.addChoices(stock, placed.length > 0);
        const addNew = {
            title: text('new'),
            hint: placed.length ? text('order_stays_open') : '',
            action: () => this.bookNew(),
        };
        if (can.book) choices.push(...(orders.length ? [...add, addNew] : [addNew, ...add]));
        if (choices.length) choices[0].main = true;
        choices.push({
            title: text('open_part'),
            hint: text('books_nothing'),
            action: () => this.leave('part', parts[0].id),
        });

        let notice = '';
        if (!can.book) notice = text('no_right');
        else if (!placed.length && waiting) notice = text('not_placed', { order: whole(waiting.reference) });
        else if (delivered) notice = text('delivered', { order: whole(delivered.reference) });
        this.show({
            question: text(placed.length > 1 ? 'choose_order' : 'choose_action'),
            notice,
            noticeLink: waiting && !placed.length ? ['purchaseorder', waiting.order, waiting.reference] : null,
            choices,
            settings: can.book,
            again: () => this.showKnown(),
        });
    }

    orderChoices(lines) {
        const choices = lines.map((line) => this.orderChoice(line));
        if (choices.length <= ORDERS + 1) return choices;
        const rest = choices.slice(ORDERS);
        const more = {
            title: text('other_order'),
            hint: text('more', { count: rest.length }),
            action: () =>
                this.show({
                    question: text('choose_order'),
                    choices: rest,
                    back: () => this.showKnown(),
                }),
        };
        return [...choices.slice(0, ORDERS), more];
    }

    /** The choices for the only order: as it is, or how to split what is too much. */
    receiveChoices(line) {
        const order = whole(line.reference);
        const values = {
            order,
            quantity: number(this.quantity || 0),
            open: number(line.open),
            ordered: number(line.ordered),
            rest: number(Math.abs((this.quantity || 0) - line.open)),
        };
        if (!this.quantity || this.quantity === line.open) return [this.orderChoice(line)];
        if (this.quantity < line.open) {
            return [
                {
                    title: text('receive_part', values),
                    hint: text('receive_part_hint', values),
                    action: () => this.receive(line, false),
                },
            ];
        }
        return [
            {
                title: text('receive_all', values),
                hint: text('receive_all_hint', values),
                action: () => this.receive(line, false),
            },
            {
                title: text('receive_split', values),
                hint: text('receive_split_hint'),
                action: () => this.receive(line, true),
            },
        ];
    }

    orderChoice(line) {
        const open = text('receive_open', { open: number(line.open), ordered: number(line.ordered) });
        return {
            title: text('receive', { order: whole(line.reference) }),
            hint: line.supplier ? `${line.supplier}, ${open}` : open,
            action: () => this.receive(line),
        };
    }

    addChoices(stock, inOneStep) {
        const single = stock.map((item) => {
            const batch = item.batch ? `, ${text('add_batch', { batch: item.batch })}` : '';
            const location = item.location || text('no_location');
            return {
                title: text('add'),
                hint: text('add_hint', { quantity: number(item.quantity), location }) + batch,
                location,
                pieces: text('pieces', { quantity: number(item.quantity) }) + batch,
                action: () => this.addTo(item),
            };
        });
        if (single.length < 2 || !inOneStep) return single;
        return [
            {
                title: text('add'),
                hint: text('add_choose', { count: stock.length }),
                action: () =>
                    this.show({
                        question: text('choose_stock'),
                        choices: single.map((item) => ({ ...item, title: item.location, hint: item.pieces })),
                        back: () => this.showKnown(),
                    }),
            },
        ];
    }

    // ── Booking a known part ────────────────────────────────────────

    receive(line, split) {
        const again = () => this.receive(line, split);
        if (!this.quantity) return this.showQuantity(again);
        if (split === undefined && this.quantity > line.open) {
            return this.show({
                question: text('choose_over'),
                choices: this.receiveChoices(line),
                back: () => this.showKnown(),
            });
        }
        const place = this.location || usable(line.location);
        if (!place) return this.showLocation(again);
        return this.book({ action: 'receive', line: line.line, rest_free: Boolean(split) }, place);
    }

    bookNew() {
        if (!this.quantity) return this.showQuantity(() => this.bookNew());
        const place = this.location || usable(this.answer.location);
        if (!place) return this.showLocation(() => this.bookNew());
        return this.book({ action: 'new', part: this.answer.parts[0].id }, place);
    }

    addTo(item) {
        if (!this.quantity) return this.showQuantity(() => this.addTo(item));
        return this.book({ action: 'add', stock: item.id }, null);
    }

    book(what, place) {
        return this.run('booking', async () => {
            const booked = await ask('book/', {
                ...what,
                quantity: this.quantity,
                batch: this.label.batch,
                barcode: this.code,
                another: Boolean(this.another),
                location: place?.id ?? null,
            });
            const values = {
                quantity: number(this.quantity),
                part: this.answer.parts[0].name,
                location: booked.location,
            };
            const message = text(booked.location ? 'booked_in' : 'booked', values);
            if (this.print && booked.stock.length) await this.printLabel(booked.stock[0], message);
            else this.finish(message);
        });
    }

    finish(message, target) {
        this.close();
        toast(message, 'success', target);
    }

    /** The stock is booked at this point. A failed print must not book it again. */
    async printLabel(stock, message) {
        try {
            const { url } = await ask('print/', { stock });
            if (url) this.finish(message, { label: text('open_label'), href: url });
            else this.finish(`${message} ${text('printed')}`);
        } catch (error) {
            this.show({
                question: text('print_failed'),
                notice: error.shown,
                choices: [
                    {
                        title: text('print_again'),
                        action: () => this.run('booking', () => this.printLabel(stock, message)),
                        main: true,
                    },
                    { title: text('done'), action: () => this.finish(message) },
                ],
                final: true,
            });
        }
    }

    // ── A part that InvenTree does not have ─────────────────────────

    /** @param wanted { mpn, manufacturer, category }; learn: the user chose the category */
    search(wanted, learn = false) {
        return this.run('searching', async () => {
            const query = new URLSearchParams(Object.entries(wanted).filter(([, value]) => value));
            let found = await ask(`search/?${query}`);
            const { mpn, sku } = this.label;
            if (!found.found && !found.candidates.length && sku && wanted.mpn === mpn && sku !== mpn) {
                wanted = { mpn: sku };
                found = await ask(`search/?${new URLSearchParams(wanted)}`);
            }
            const known = found.existing_part;
            if (known?.other_manufacturer) {
                // Not asked again after another category was chosen
                if (this.separate !== found.manufacturer) {
                    this.showOther(found, () => this.showFound(found, wanted, learn));
                    return;
                }
            } else if (known) {
                await this.useExisting(known);
                return;
            }
            this.found = found.found ? found : null;
            this.showFound(found, wanted, learn);
        });
    }

    async useExisting(part) {
        this.use(await ask('', { barcode: this.code, part: part.id }));
        this.showKnown();
    }

    /** The same MPN from another manufacturer is a different part, but the user decides. */
    showOther(found, next) {
        const known = found.existing_part;
        this.show({
            question: text('other_manufacturer', { mpn: found.mpn, manufacturer: known.manufacturer }),
            choices: [
                {
                    title: text('create_separate'),
                    hint: found.manufacturer,
                    action: () => {
                        this.separate = found.manufacturer;
                        this.found = found;
                        next();
                    },
                    main: true,
                },
                {
                    title: text('use_existing'),
                    hint: [known.name, known.manufacturer].join(', '),
                    action: () => this.run('searching', () => this.useExisting(known)),
                },
            ],
        });
    }

    showFound(found, wanted, learn) {
        const failed = Object.entries(found.failed || {});
        const nothing = !found.found && !found.candidates.length;
        const notice = failed
            .map(([source, reason]) => text('source_failed', { source: SOURCES[source] || source, reason }))
            .concat(failed.length && !nothing ? text('source_others') : [])
            .join(' ');
        const again = { title: text('search_again'), action: () => this.search(wanted, learn) };
        const retry = failed.length ? [again] : [];
        const other = { title: text('type_mpn'), action: () => this.showMpn('', wanted.mpn) };

        if (nothing) {
            const mpn = whole(wanted.mpn);
            const choices = [{ ...again, main: true }, other];
            if (failed.length) this.show({ question: text('not_searched', { mpn }), notice, choices });
            else this.showMpn(text('not_found', { mpn }), wanted.mpn);
        } else if (!found.found) {
            // Several manufacturers can use the same number
            const isExact = (part) => part.mpn.toUpperCase() === wanted.mpn.toUpperCase();
            const exact = found.candidates.filter(isExact);
            const similar = found.candidates.filter((part) => !isExact(part));
            this.show({
                question: text(exact.length ? 'choose_part' : 'choose_similar'),
                notice,
                choices: [
                    ...[...exact, ...similar].slice(0, RESULTS).map((part) => ({
                        title: part.mpn,
                        hint: [part.manufacturer, part.description].filter(Boolean).join(', '),
                        action: () => this.search({ mpn: part.mpn, manufacturer: part.manufacturer }),
                    })),
                    other,
                    ...retry,
                ],
            });
        } else if (!found.code) {
            this.showCategories(found, notice, retry);
        } else {
            this.show({
                question: text('choose_create'),
                notice,
                choices: [
                    ...(this.answer.can.book
                        ? [
                              {
                                  title: text('create_book'),
                                  hint: found.category.path,
                                  action: () => this.create(found, learn, true),
                                  main: true,
                              },
                          ]
                        : []),
                    {
                        title: text('create_only'),
                        hint: text('create_only_hint'),
                        action: () => this.create(found, learn, false),
                    },
                    { title: text('other_category'), action: () => this.showCategorySearch(found) },
                    ...retry,
                ],
                settings: this.answer.can.book,
                again: () => this.showFound(found, wanted, learn),
            });
        }
    }

    showCategories(found, notice, retry = []) {
        const { candidates, id, path } = found.category;
        const choose = (category, name, hint = '', learn = true) => ({
            title: name,
            hint,
            action: () => this.chooseCategory(found, category, learn),
        });
        this.show({
            question: text('choose_category'),
            notice,
            choices: [
                ...candidates.slice(0, RESULTS).map((item) => choose(item.id, item.path)),
                { title: text('other_category'), action: () => this.showCategorySearch(found) },
                ...(id ? [choose(id, path, text('default_category'), false)] : []),
                ...retry,
            ],
        });
    }

    chooseCategory(found, category, learn) {
        return this.search({ mpn: found.mpn, manufacturer: found.manufacturer, category }, learn);
    }

    showCategorySearch(found) {
        this.showSearch({
            question: text('find_category'),
            placeholder: text('search_category'),
            url: '/api/part/category/',
            choose: (item) => this.chooseCategory(found, item.id, true),
            back: () => this.showCategories(found, ''),
        });
    }

    create(found, learn, withStock) {
        const again = () => this.create(found, learn, withStock);
        const place = this.location || usable(found.location);
        // A part must not be left without its stock because something was missing
        if (withStock && !this.quantity) return this.showQuantity(again);
        if (withStock && !place) return this.showLocation(again);
        return this.run('creating', async () => {
            const created = await ask('create/', {
                mpn: found.mpn,
                manufacturer: found.manufacturer,
                category: found.category.id,
                code: found.code,
                separate_part: this.separate === found.manufacturer,
                learn,
            });
            if (!withStock) {
                toast(text('created', { part: created.name }), 'success');
                this.leave('part', created.part);
                return;
            }
            // From here on the part exists, also if booking fails
            this.use(await ask('', { barcode: this.code, part: created.part }));
            this.found = null;
            this.location = place;
            this.showKnown();
            if (created.action === 'created') await this.book({ action: 'new', part: created.part }, place);
            else this.say(text('exists'));
        });
    }

    // ── Values that the user enters ─────────────────────────────────

    showMpn(question, value = '') {
        this.show({
            question: question || text('type_mpn'),
            hint: 'instruction_type',
            input: { label: text('mpn'), value, submit: (mpn) => mpn && this.search({ mpn }) },
            submitLabel: text('search'),
        });
    }

    showQuantity(then) {
        this.show({
            question: text('enter_quantity'),
            hint: 'instruction_type',
            input: {
                label: text('quantity'),
                value: this.quantity ?? '',
                numeric: true,
                submit: (value) => {
                    const quantity = Number(value.replace(',', '.'));
                    if (!(quantity > 0 && Number.isFinite(quantity))) {
                        this.say(text('error_quantity'));
                        return;
                    }
                    this.quantity = quantity;
                    then();
                },
            },
            submitLabel: text('ok'),
            back: this.backTo(),
        });
    }

    showLocation(then) {
        this.showSearch({
            question: text('enter_location'),
            hint: 'instruction_location',
            placeholder: text('search_location'),
            url: '/api/stock/location/',
            choose: (item) => this.setLocation(item),
            withLocation: then,
            back: this.backTo(),
        });
    }

    /** Back to the last screen that has the settings, from where values are changed. */
    backTo() {
        return this.last ? () => this.last() : undefined;
    }

    /** Search something in InvenTree by name while the user types. */
    showSearch({ question, hint, placeholder, url, choose, back, withLocation }) {
        const find = async (term) => {
            const query = new URLSearchParams({ search: term, structural: false, limit: RESULTS });
            const { results } = await ask(`${url}?${query}`);
            return results.map((item) => ({
                title: item.pathstring,
                hint: item.description,
                action: () => choose({ id: item.pk, path: item.pathstring }),
            }));
        };
        const screen = {
            question,
            hint: hint || 'instruction_search',
            input: { label: placeholder, value: '', changed: (term) => this.update(screen, find, term) },
            choices: [],
            back,
            withLocation,
        };
        this.show(screen);
        this.update(screen, find, '');
    }

    async update(screen, find, term) {
        clearTimeout(this.typing);
        await new Promise((done) => {
            this.typing = setTimeout(done, term ? TYPING_MS : 0);
        });
        try {
            const choices = await find(term);
            // Something else can have been typed or chosen in the meantime
            if (this.screen !== screen || (screen.field?.value ?? '').trim() !== term) return;
            screen.choices = choices;
            screen.page = 0;
            this.drawChoices();
            this.say(choices.length ? '' : text('nothing_found'));
        } catch (error) {
            if (this.screen === screen) this.say(error.shown);
        }
    }

    // ── Drawing ─────────────────────────────────────────────────────

    /** Do something that takes a moment. Meanwhile nothing else can be chosen. */
    async run(busy, action) {
        // create() books in the same step
        const outer = this.busy;
        this.busy = true;
        this.wait(text(busy));
        try {
            await action();
        } catch (error) {
            if (!error.shown) console.error('SmartParts:', error);
            if (outer) throw error;
            if (!this.screen) this.show({ question: error.shown || String(error), choices: [this.retry()] });
            else this.say(error.shown || text('error', { reason: error.message }));
        } finally {
            this.busy = outer;
            if (!outer) this.wait('');
        }
    }

    retry() {
        return { title: text('search_again'), action: () => this.showStart(), main: true };
    }

    leave(model, id) {
        this.close();
        this.go(model, id);
    }

    show(screen) {
        if (this.closed) return;
        this.screen = screen;
        if (screen.again) this.last = screen.again;

        const main = element('main');
        const question = element('div');
        question.className = 'sp-question';
        question.append(element('h2', screen.question));
        this.notice = element('p');
        this.notice.className = 'sp-notice';
        this.notice.setAttribute('role', 'status');
        main.append(question, this.notice);
        if (screen.input) main.append(this.drawInput(screen));
        else if (screen.choices?.length) question.append(this.hintLine(screen));
        this.cards = element('div');
        this.cards.className = 'sp-cards';
        main.append(this.cards);

        this.footer = element('footer');
        this.root.replaceChildren(this.drawHeader(), main, this.footer, this.drawBusy());
        this.say(screen.notice || '');
        if (screen.noticeLink) {
            const [model, id, name] = screen.noticeLink;
            const open = element('button', whole(name));
            open.type = 'button';
            open.className = 'sp-link';
            open.addEventListener('click', () => this.leave(model, id));
            this.notice.append(' ', open);
        }
        this.drawChoices();
        if (screen.field) screen.field.focus();
        else this.root.focus();
    }

    say(message, kind = 'warning') {
        this.notice.textContent = message;
        this.notice.dataset.kind = kind;
        this.notice.hidden = !message;
        if (kind === 'info') this.drawChoices();
    }

    drawHeader() {
        const { label, answer, found } = this;
        const part = answer.parts.length === 1 ? answer.parts[0] : null;
        const header = element('header');
        const title = element('div');
        title.append(element('h1', part?.name || found?.mpn || label.mpn || label.sku || text('mpn')));
        const description = part?.description || found?.description;
        if (description) title.append(element('p', description));

        const facts = element('dl');
        const fact = (key, value) => {
            if (!value) return;
            const item = element('div');
            item.append(element('dt', text(key)), element('dd', value));
            facts.append(item);
        };
        fact('quantity', this.quantity ? number(this.quantity) : text('missing'));
        fact('batch', label.batch);
        fact('sku', label.sku);
        fact('order', label.order);
        if (part && answer.stock_total !== undefined) fact('in_stock', number(answer.stock_total));
        fact('manufacturer', found?.manufacturer);
        fact('category', found?.code ? found.category.path : '');
        header.append(title, facts, closeButton(() => this.close()));
        return header;
    }

    hintLine(screen) {
        const line = element('p', text(screen.hint || 'instruction'));
        line.className = 'sp-hint';
        return line;
    }

    drawInput(screen) {
        const { input } = screen;
        const form = element('form');
        const label = element('label', input.label);
        const field = element('input');
        field.value = input.value;
        field.autocomplete = 'off';
        if (input.numeric) field.inputMode = 'decimal';
        label.append(field);
        form.append(label);
        if (input.submit) {
            const button = element('button', screen.submitLabel);
            button.className = 'sp-primary';
            form.append(button);
        }
        form.append(this.hintLine(screen));
        form.addEventListener('submit', (event) => {
            event.preventDefault();
            input.submit?.(field.value.trim());
        });
        if (input.changed) field.addEventListener('input', () => input.changed(field.value.trim()));
        screen.field = field;
        return form;
    }

    drawBusy() {
        this.waiting = element('div');
        this.waiting.className = 'sp-busy';
        this.waiting.hidden = true;
        return this.waiting;
    }

    wait(message) {
        if (!this.waiting) {
            this.root.replaceChildren(this.drawHeader(), this.drawBusy());
        }
        this.waiting.textContent = message;
        this.waiting.hidden = !message;
    }

    /** Draw the cards and the settings, each with a new QR code. */
    drawChoices() {
        const { screen } = this;
        this.actions = new Map();
        const wanted = [];
        const card = (choice, small) => {
            const item = element('button');
            item.type = 'button';
            item.className = `sp-card${choice.main ? ' sp-main' : ''}${small ? ' sp-small' : ''}`;
            const code = element('span');
            code.className = 'sp-code';
            const words = element('span');
            words.className = 'sp-words';
            words.append(element('strong', choice.title));
            if (choice.hint) words.append(element('span', choice.hint));
            item.append(code, words);
            const action = () => {
                if (!this.busy && !this.closed) choice.action();
            };
            item.addEventListener('click', action);
            wanted.push({ code, action });
            return item;
        };

        const choices = this.choicesOnPage(screen);
        this.cards.replaceChildren(...choices.map((choice) => card(choice)));
        this.cards.style.setProperty('--columns', columns(choices.length));
        this.cards.className = `sp-cards${columns(choices.length) < choices.length ? ' sp-rows' : ''}${choices.length > 6 ? ' sp-many' : ''}`;

        const settings = screen.settings ? this.settings() : [];
        if (screen.back) settings.push({ title: text('back'), action: screen.back });
        if (!screen.final) settings.push({ title: text('cancel'), action: () => this.close() });
        this.footer.replaceChildren(...settings.map((choice) => card(choice, true)));
        this.assignCodes(wanted);
    }

    /** Not more than fit, with a last one that shows the next. */
    choicesOnPage(screen) {
        const { choices = [], page = 0 } = screen;
        if (choices.length <= PER_SCREEN) return choices;
        const size = PER_SCREEN - 1;
        const rest = choices.length - (page + 1) * size;
        const turn = (to) => () => {
            screen.page = to;
            this.drawChoices();
        };
        const next =
            rest > 0
                ? { title: text('show_more'), hint: text('more', { count: rest }), action: turn(page + 1) }
                : { title: text('show_first'), action: turn(0) };
        return [...choices.slice(page * size, (page + 1) * size), next];
    }

    settings() {
        const places = this.answer.orders?.filter((line) => line.placed).map((line) => line.location);
        const fallback = usable(this.found ? this.found.location : this.answer.location);
        const same = !places?.length || places.every((place) => place?.id === fallback?.id);
        const location = this.location || (same || places.length > 1 ? fallback : usable(places[0]));
        const place = this.location || same || places.length === 1 ? location?.path : text('location_order');
        return [
            {
                title: text('quantity'),
                hint: this.quantity ? number(this.quantity) : text('missing'),
                action: () => this.showQuantity(this.last),
            },
            {
                title: text('location'),
                hint: place || text('location_missing'),
                action: () => this.showLocation(this.last),
            },
            {
                title: text('print'),
                hint: text(this.print ? 'yes' : 'no'),
                action: () => {
                    this.print = !this.print;
                    store(PRINT_KEY, this.print ? 'yes' : 'no');
                    this.drawChoices();
                },
            },
        ];
    }

    async assignCodes(wanted) {
        this.drawing += 1;
        const drawing = this.drawing;
        while (this.pool.length < wanted.length) {
            try {
                const { codes } = await ask(`codes/?count=${CODES_PER_REQUEST}`);
                this.pool.push(...codes);
            } catch (error) {
                // The mouse still works
                if (drawing === this.drawing) this.say(error.shown);
                return;
            }
        }
        if (drawing !== this.drawing) return;
        for (const { code, action } of wanted) {
            const qr = this.pool.shift();
            this.actions.set(qr.text, action);
            code.replaceChildren(drawCode(qr.rows));
        }
    }
}

/** Rows of three from five cards on, so that the QR codes and texts stay large. */
export function columns(count) {
    return count <= 4 ? Math.max(count, 1) : 3;
}

/** A QR code from rows of 0 and 1, with the white margin that scanners need. */
export function drawCode(rows) {
    const size = rows.length + 8;
    let path = '';
    rows.forEach((row, y) => {
        for (const { 0: run, index } of row.matchAll(/1+/g)) {
            path += `M${index + 4} ${y + 4}h${run.length}v1h-${run.length}z`;
        }
    });
    const svg = (tag, attributes) => {
        const item = document.createElementNS('http://www.w3.org/2000/svg', tag);
        Object.entries(attributes).forEach(([name, value]) => item.setAttribute(name, value));
        return item;
    };
    const image = svg('svg', { viewBox: `0 0 ${size} ${size}`, 'aria-hidden': 'true', 'shape-rendering': 'crispEdges' });
    // Always black on white, also in the dark theme
    image.append(svg('rect', { width: size, height: size, fill: '#fff' }), svg('path', { d: path, fill: '#000' }));
    return image;
}

function closeButton(action) {
    const item = element('button', '✕');
    item.type = 'button';
    item.className = 'sp-close';
    item.title = text('close');
    item.setAttribute('aria-label', text('close'));
    item.addEventListener('click', action);
    return item;
}

/** Keep a number such as PO-0012 on one line. */
const whole = (name) => String(name).replace(/-/g, '\u2011');

const usable = (location) => (location && !location.structural ? location : null);

function stored(key) {
    try {
        return localStorage.getItem(key);
    } catch {
        return null;
    }
}

function store(key, value) {
    try {
        localStorage.setItem(key, value);
    } catch {
        // Only remembered until the menu closes
    }
}

function addStyle() {
    if (document.getElementById('sp-scan-style')) return;
    const style = element('style', STYLE);
    style.id = 'sp-scan-style';
    document.head.append(style);
}

const STYLE = `
.sp-scan, .sp-scan * { box-sizing: border-box; }
.sp-scan {
    --unit: min(1vh, .62vw); /* texts grow with the screen */
    --line: var(--mantine-color-default-border, #ced4da);
    --quiet: var(--mantine-color-dimmed, #868e96);
    --accent: var(--mantine-primary-color-filled, #228be6);
    color: var(--mantine-color-text, #212529);
    background: var(--mantine-color-body, #fff);
    font-family: var(--mantine-font-family, system-ui, sans-serif);
    line-height: 1.35;
    overflow-wrap: anywhere;
}
.sp-scan [hidden] { display: none !important; }
.sp-scan button { font: inherit; color: inherit; cursor: pointer; }
.sp-scan :focus-visible { outline: 3px solid var(--accent); outline-offset: 2px; }
.sp-menu {
    position: fixed; inset: 0; z-index: 100000; outline: none;
    display: flex; flex-direction: column; gap: clamp(10px, 2vh, 22px);
    padding: clamp(14px, 2.5vh, 30px) clamp(16px, 2.5vw, 44px); overflow: auto;
}
.sp-menu header { display: flex; flex-wrap: wrap; align-items: flex-start; gap: 12px 40px; padding-right: 64px; }
.sp-menu header > div { flex: 1 1 320px; min-width: 0; }
.sp-menu h1 { margin: 0; font-size: clamp(30px, calc(4.6 * var(--unit)), 54px); line-height: 1.15; }
.sp-menu header p { margin: 4px 0 0; color: var(--quiet); font-size: clamp(17px, calc(2.3 * var(--unit)), 26px); }
/* Next to the title if there is room, else below it */
.sp-menu dl { display: flex; flex-wrap: wrap; gap: 8px; margin: 0; flex: 0 1 auto; }
.sp-menu dl > div {
    display: flex; flex-wrap: wrap; align-items: baseline; gap: 0 8px; max-width: 100%; padding: 6px 16px;
    border-radius: 24px; background: color-mix(in srgb, var(--accent) 14%, transparent);
}
.sp-menu dt { font-size: clamp(15px, calc(1.8 * var(--unit)), 20px); }
.sp-menu dd { margin: 0; font-size: clamp(18px, calc(2.4 * var(--unit)), 27px); font-weight: 600; line-height: 1.3; }
.sp-close {
    width: 48px; height: 48px; flex: none; border: 1px solid var(--line); border-radius: 8px;
    background: transparent; font-size: 22px !important; line-height: 1;
}
.sp-menu .sp-close { position: absolute; top: clamp(14px, 2.5vh, 30px); right: clamp(16px, 2.5vw, 44px); }
.sp-menu main { flex: 1 0 auto; display: flex; flex-direction: column; gap: 10px; }
.sp-menu h2 { margin: 0; font-size: clamp(25px, calc(3.8 * var(--unit)), 44px); line-height: 1.2; text-wrap: balance; }
.sp-question { display: flex; flex-wrap: wrap; align-items: baseline; gap: 6px 24px; }
.sp-menu .sp-hint { margin: 0; color: var(--quiet); font-size: clamp(19px, calc(2.6 * var(--unit)), 28px); }
.sp-menu .sp-notice { margin: 0; padding: 10px 14px; border-radius: 8px; border: 1px solid #f08c00; font-size: clamp(19px, calc(2.5 * var(--unit)), 27px); }
.sp-menu .sp-notice[data-kind=info] { border-color: var(--accent); }
.sp-scan .sp-link { border: 0; padding: 0; background: none; text-decoration: underline; font-weight: 600; }
.sp-cards {
    flex: 1 0 auto; display: grid; gap: clamp(12px, 1.6vw, 28px); min-height: 0;
    grid-template-columns: repeat(var(--columns), minmax(0, 1fr)); grid-auto-rows: 1fr auto auto 1fr; row-gap: 12px;
}
.sp-cards:empty { display: none; }
.sp-card {
    display: flex; flex-direction: column; align-items: center; justify-content: center; gap: 12px;
    min-width: 0; padding: 16px; text-align: center;
    border: 1px solid var(--line); border-radius: 10px; background: transparent;
}
/* All QR codes and texts in a row are at the same height, with the free space above and below */
.sp-cards .sp-card {
    display: grid; grid-row: span 4; grid-template: subgrid / minmax(0, 1fr); row-gap: 0;
    align-items: start; justify-content: stretch;
}
.sp-cards .sp-code { grid-row: 2; height: auto; aspect-ratio: 1; max-height: max(150px, 34vh); }
.sp-cards .sp-words { grid-row: 3; }
/* In the dark theme the white margin of the QR code is no distance to the text */
[data-mantine-color-scheme=dark] .sp-cards:not(.sp-rows) .sp-words { padding-top: 14px; }
.sp-card:hover { border-color: var(--accent); }
.sp-main { border: 3px solid var(--accent); padding: 14px; }
.sp-code { min-height: 0; height: 100%; width: 100%; display: flex; justify-content: center; align-items: center; position: relative; }
.sp-code svg { position: absolute; width: 100%; height: 100%; }
.sp-words { display: flex; flex-direction: column; gap: clamp(8px, 1.3vh, 14px); max-width: 100%; min-width: 0; }
.sp-words strong { font-size: clamp(21px, calc(3.3 * var(--unit)), 38px); line-height: 1.2; text-wrap: balance; }
.sp-words span { color: var(--quiet); font-size: clamp(17px, calc(2.4 * var(--unit)), 27px); text-wrap: balance; }
.sp-many .sp-words { gap: 4px; }
.sp-many .sp-words strong { font-size: clamp(18px, calc(2.4 * var(--unit)), 30px); }
.sp-many .sp-words span { font-size: clamp(15px, calc(1.9 * var(--unit)), 22px); }
.sp-menu footer { display: flex; flex-wrap: wrap; gap: 12px; }
.sp-small { flex: 1 1 210px; max-width: max(420px, 25%); flex-direction: row; justify-content: flex-start; text-align: left; padding: 10px; }
.sp-small .sp-code { flex: none; width: 92px; height: 92px; min-height: 0; }
.sp-small strong { font-size: clamp(20px, calc(2.7 * var(--unit)), 30px); }
.sp-small .sp-words { min-width: 0; gap: 4px; }
.sp-small .sp-words span { text-wrap: wrap; }
.sp-menu form { display: flex; flex-wrap: wrap; align-items: flex-end; gap: 10px 14px; }
.sp-menu form .sp-hint { flex-basis: 100%; }
.sp-menu label { display: flex; flex-direction: column; gap: 4px; flex: 0 1 560px; color: var(--quiet); font-size: clamp(17px, calc(2.2 * var(--unit)), 24px); }
.sp-menu input {
    font: inherit; font-size: clamp(24px, calc(3 * var(--unit)), 34px); padding: 10px 14px; border: 1px solid var(--line); border-radius: 8px;
    background: transparent; color: var(--mantine-color-text, #212529); width: 100%;
}
.sp-scan .sp-primary {
    border: 0; border-radius: 8px; padding: 14px 24px; font-size: clamp(21px, calc(2.8 * var(--unit)), 30px); font-weight: 600;
    background: var(--accent); color: #fff;
}
.sp-busy {
    position: absolute; inset: 0; display: flex; align-items: center; justify-content: center;
    font-size: clamp(30px, calc(4.5 * var(--unit)), 50px); font-weight: 600; background: var(--mantine-color-body, #fff);
}
.sp-toast {
    position: fixed; right: 24px; bottom: 24px; z-index: 100001; max-width: min(460px, calc(100vw - 48px));
    padding: 14px 18px; border: 1px solid var(--line); border-left: 6px solid var(--accent); border-radius: 8px;
    font-size: 20px; box-shadow: 0 4px 16px rgba(0, 0, 0, .2);
}
.sp-toast a { margin-left: 8px; color: inherit; font-weight: 600; }
.sp-success { border-left-color: #2f9e44; }
.sp-error { border-left-color: #e03131; }
.sp-offer {
    position: fixed; right: 24px; bottom: 24px; z-index: 99999; display: flex; gap: 8px; align-items: flex-start;
    max-width: min(480px, calc(100vw - 48px)); padding: 12px; border: 1px solid var(--line); border-radius: 10px;
    box-shadow: 0 4px 16px rgba(0, 0, 0, .2);
}
.sp-offer .sp-card { flex-direction: row; border: 0; padding: 0; text-align: left; }
.sp-offer svg { width: 120px; flex: none; }
.sp-offer { font-size: 19px; }
.sp-offer div { display: flex; flex-direction: column; gap: 4px; }
/* From two rows on, the text goes next to the QR code, so that both stay large */
@media (min-width: 801px) {
    .sp-rows { grid-auto-rows: minmax(112px, 1fr); }
    .sp-rows .sp-card {
        grid-row: auto; grid-template: minmax(0, 1fr) / minmax(0, 9fr) minmax(0, 11fr);
        align-items: center; text-align: left; padding: 4px 8px;
    }
    .sp-rows .sp-code { grid-row: 1; height: 100%; aspect-ratio: auto; max-height: none; }
    .sp-rows .sp-words { grid-row: 1; }
}
@media (max-height: 850px) and (min-width: 801px) {
    .sp-cards:not(.sp-rows) .sp-code { max-height: max(150px, 30vh); }
    .sp-small { padding: 4px 8px; }
    .sp-small .sp-code { width: 76px; height: 76px; }
}
@media (min-width: 801px) and (max-width: 1050px) {
    .sp-rows .sp-card { grid-template-columns: minmax(0, 2fr) minmax(0, 3fr); }
    .sp-words strong { font-size: 18px; }
    .sp-small { flex-basis: 190px; gap: 6px; }
    .sp-small strong { font-size: 17px; }
    .sp-small .sp-words span { font-size: 15px; }
}
@media (max-width: 800px) {
    .sp-cards { grid-template-columns: repeat(auto-fit, minmax(min(100%, 230px), 1fr)); }
}
`;
