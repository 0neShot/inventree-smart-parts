/**
 * SmartParts candidate list
 * =========================
 * The parts to choose from when a search has no exact match. Used by the dashboard
 * and the panel.
 *
 * Exported as SmartPartsCandidateList:
 *   .create(data, onChoose) an element with the candidates of a search answer.
 *                           onChoose gets the chosen one: { mpn, manufacturer, ... }
 */
(function (global) {
  'use strict';

  // Distributor data is only ever set as text, never as HTML
  function element(tag, css, text) {
    const node = document.createElement(tag);
    node.style.cssText = css || '';
    if (text) node.textContent = text;
    return node;
  }

  function offerText(offer) {
    const stock = offer.stock == null ? '' : ` (${offer.stock.toLocaleString()} in stock)`;
    return `${offer.supplier}${stock}`;
  }

  function row(candidate, onChoose) {
    const root = element('li',
      'display:flex;flex-wrap:wrap;align-items:center;gap:8px 16px;padding:12px 0;border-top:1px solid #e5e7eb');

    const picture = element('div', 'flex:0 0 48px;height:48px');
    if (/^https?:/i.test(candidate.image_url || '')) {
      const image = element('img', 'width:48px;height:48px;object-fit:contain');
      image.alt = '';
      image.addEventListener('error', () => image.remove());
      image.src = candidate.image_url;
      picture.append(image);
    }

    const text = element('div', 'flex:1 1 160px;min-width:0;overflow-wrap:anywhere');
    text.append(
      element('strong', 'display:block', candidate.mpn),
      element('div', 'font-size:.85rem',
        [candidate.manufacturer, candidate.package].filter(Boolean).join(' \u00b7 ')),
      element('div', 'font-size:.85rem;color:#6b7280', candidate.description),
      element('div', 'font-size:.85rem;color:#6b7280', candidate.offers.map(offerText).join(', ')),
    );

    const choose = element('button',
      'padding:8px 16px;background:#6366f1;color:#fff;border:none;border-radius:6px;font-weight:600;cursor:pointer', 'Select');
    choose.type = 'button';
    choose.setAttribute('aria-label',
      ['Select', candidate.mpn, candidate.manufacturer].filter(Boolean).join(' '));
    choose.addEventListener('click', () => onChoose(candidate));

    root.append(picture, text, choose);
    return root;
  }

  function create(data, onChoose) {
    const root = element('div');
    const list = element('ul', 'list-style:none;margin:12px 0 0;padding:0');
    list.append(...data.candidates.map((candidate) => row(candidate, onChoose)));
    const wanted = String(data.mpn).trim().toLowerCase();
    const isExact = data.candidates.every((candidate) => candidate.mpn.toLowerCase() === wanted);
    root.append(
      element('strong', '', isExact ? `Which manufacturer of ${data.mpn}?` : `No exact match for ${data.mpn}`),
      element('div', 'font-size:.9rem;color:#6b7280',
        isExact ? 'This MPN is used by several manufacturers. Select the part you mean.'
          : 'Select the part you mean, or search for the full MPN.'),
      list,
    );
    return root;
  }

  global.SmartPartsCandidateList = { create };

})(typeof window !== 'undefined' ? window : globalThis);
