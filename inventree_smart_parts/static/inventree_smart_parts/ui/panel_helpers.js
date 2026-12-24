/** What the panels on InvenTree's own pages have in common. */

export const WARNING = 'var(--mantine-color-orange-text,#d9480f)';
export const DIMMED = 'var(--mantine-color-dimmed,inherit)';

const panels = new WeakMap(); // target -> { id, draw }

/**
 * Start a panel, or draw it again if the target already belongs to this item.
 *
 * InvenTree empties a panel and renders it again when its context changes, for
 * example with the window size. Starting over would lose search results.
 *
 * @param start called with show(node), returns the function that draws the panel.
 *     show() does nothing once the target belongs to another item.
 */
export function openPanel(target, id, start) {
    const open = panels.get(target);
    if (open?.id === id) {
        open.draw();
        return;
    }
    const panel = { id, draw() {} };
    panels.set(target, panel);
    panel.draw = start((node) => {
        if (panels.get(target) === panel) target.replaceChildren(node);
    });
}

/**
 * GET the address, or POST the body to it, an object or a FormData. Throws an Error
 * with the reason, the HTTP status, and the code of the error if the server sent one.
 */
export async function request(url, body, language) {
    const languageHeader = language && { 'Accept-Language': language };
    const response = await fetch(
        url,
        !body ? languageHeader && { headers: languageHeader } : {
            method: 'POST',
            headers: {
                // The browser sets the type of a form, which can hold files
                ...(body instanceof FormData ? {} : { 'Content-Type': 'application/json' }),
                'X-CSRFToken': csrfToken(),
                ...languageHeader,
            },
            body: body instanceof FormData ? body : JSON.stringify(body),
        }
    );
    const isJson = (response.headers.get('content-type') || '').includes('json');
    const answer = isJson ? await response.json() : {};
    if (!response.ok) {
        // Errors of a field come as {"name": ["..."]}
        const [first] = Object.values(answer);
        const reason = answer.detail || answer.error || (Array.isArray(first) ? first[0] : Array.isArray(answer) && first) || `HTTP ${response.status}`;
        throw Object.assign(new Error(reason), { status: response.status, code: String(answer.code || '') });
    }
    return answer;
}

export function button(label, primary, action) {
    const item = element('button', label);
    item.type = 'button';
    item.style.cssText =
        'padding:8px 16px;border-radius:4px;font:inherit;font-weight:600;cursor:pointer;' +
        (primary
            ? 'border:1px solid transparent;background:var(--mantine-primary-color-filled,#4263eb);color:#fff'
            : 'border:1px solid currentColor;background:transparent;color:inherit');
    item.addEventListener('click', action);
    return item;
}

/**
 * A line with the buttons to turn pages. The text says what is shown, "16-30 of 40".
 *
 * @param last whether there is no page after this one
 * @param go called with the number of the wanted page, the first one is 0
 */
export function pager(text, page, last, go) {
    const root = element('div');
    root.style.cssText = 'display:flex;gap:12px;align-items:center;padding:8px 0';
    const turn = (label, name, wanted, disabled) => {
        const item = button(label, false, () => go(wanted));
        item.disabled = disabled;
        item.setAttribute('aria-label', name);
        item.style.padding = '4px 12px';
        if (disabled) item.style.cssText += ';opacity:.4;cursor:default';
        return item;
    };
    root.append(
        turn('\u2039', 'Previous page', page - 1, page === 0),
        element('span', text),
        turn('\u203a', 'Next page', page + 1, last)
    );
    return root;
}

/** The nodes of one page, and a pager if there are more. A page that is gone becomes the last one. */
export function pageOf(entries, wanted, size, draw, go) {
    const pages = Math.max(1, Math.ceil(entries.length / size));
    const page = Math.min(wanted, pages - 1);
    const start = page * size;
    const nodes = entries.slice(start, start + size).map(draw);
    if (pages > 1) {
        const text = `${start + 1}\u2013${start + nodes.length} of ${entries.length}`;
        nodes.push(pager(text, page, page === pages - 1, go));
    }
    return nodes;
}

export function count(number, noun) {
    return `${number} ${noun}${number === 1 ? '' : 's'}`;
}

// Names come from the database, so they are only ever set as text.
export function element(tag, text) {
    const item = document.createElement(tag);
    if (text) item.textContent = text;
    return item;
}

export function link(text, href) {
    const item = element('a', text);
    item.href = href;
    return item;
}

/** A small line of text below a name. */
export function note(text, color = DIMMED) {
    const root = element('div', text);
    root.style.cssText = `font-size:.9em;color:${color}`;
    return root;
}

/** A list that is closed at first, so that all lists fit on the screen. */
export function sectionOf(title, description) {
    const root = element('details');
    root.style.cssText = 'margin-top:8px;padding:8px 0;border-top:1px solid var(--mantine-color-default-border,#ccc)';
    const heading = element('summary', title);
    heading.style.cssText = 'cursor:pointer;font-size:1.1em;font-weight:600';
    const about = element('p', description);
    about.style.cssText = 'margin:4px 0 8px;color:var(--mantine-color-dimmed,inherit)';
    root.append(heading, about);
    return {
        root,
        about,
        setCount(number, wrong = 0) {
            heading.replaceChildren(element('span', title), countOf(number));
            if (!wrong) return;
            const note = element('span', ` ${wrong} to correct`);
            note.style.cssText = `font-weight:400;color:${WARNING}`;
            heading.append(note);
        },
    };
}

export function countOf(number) {
    const root = element('span', ` (${number})`);
    root.style.cssText = 'font-weight:400;color:var(--mantine-color-dimmed,inherit)';
    return root;
}

/** Name, value if there is one, and buttons. They stand below each other if space is short. */
export function line(name, value, buttons) {
    const root = element('div');
    root.style.cssText =
        'display:flex;flex-wrap:wrap;gap:8px 16px;align-items:center;' +
        'padding:8px 0;border-top:1px solid var(--mantine-color-default-border,#ccc)';
    name.style.flex = '1 1 220px';
    if (value) value.style.flex = '1 1 220px';
    const parts = value ? [name, value] : [name];
    for (const part of parts) part.style.minWidth = '0';
    const actions = element('div');
    actions.style.cssText = 'display:flex;flex-wrap:wrap;gap:8px;flex:0 0 190px';
    for (const item of buttons) item.style.padding = '4px 12px';
    actions.append(...buttons);
    root.append(...parts, ...(buttons.length ? [actions] : []));
    return root;
}

export function input(label, value = '') {
    const field = element('input');
    field.type = 'text';
    field.value = value;
    field.placeholder = label;
    field.setAttribute('aria-label', label);
    field.style.cssText =
        'padding:6px 10px;border-radius:4px;font:inherit;color:inherit;box-sizing:border-box;width:100%;' +
        'border:1px solid var(--mantine-color-default-border,#ccc);background:var(--mantine-color-default,transparent)';
    return field;
}

export function onEnter(field, action) {
    field.addEventListener('keydown', (event) => {
        if (event.key === 'Enter') action();
    });
}

function csrfToken() {
    const cookie = document.cookie.split('; ').find((entry) => entry.startsWith('csrftoken='));
    return cookie ? decodeURIComponent(cookie.slice('csrftoken='.length)) : '';
}
