/** What the panels on InvenTree's own pages have in common. */

/** GET the address, or POST the body to it. Throws an Error with the reason. */
export async function request(url, body) {
    const response = await fetch(
        url,
        body && {
            method: 'POST',
            headers: { 'Content-Type': 'application/json', 'X-CSRFToken': csrfToken() },
            body: JSON.stringify(body),
        }
    );
    const isJson = (response.headers.get('content-type') || '').includes('json');
    const answer = isJson ? await response.json() : {};
    if (!response.ok) {
        throw new Error(answer.detail || (Array.isArray(answer) && answer[0]) || `HTTP ${response.status}`);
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
