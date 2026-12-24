/** What the panels on InvenTree's own pages have in common. */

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
        const reason = answer.detail || (Array.isArray(first) ? first[0] : Array.isArray(answer) && first) || `HTTP ${response.status}`;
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

function csrfToken() {
    const cookie = document.cookie.split('; ').find((entry) => entry.startsWith('csrftoken='));
    return cookie ? decodeURIComponent(cookie.slice('csrftoken='.length)) : '';
}
