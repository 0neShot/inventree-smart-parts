/**
 * The widget on InvenTree's dashboard: what is missing, and a link to the page of
 * SmartParts. With the widget, labels can be scanned on every page.
 */

import './scanner_global.js';
import { element, link } from './panel_helpers.js';
import { statusOf } from './status_page.js';

export function renderSmartPartsDashboard(target, context) {
    if (!target) return;
    const root = element('div');
    root.style.cssText = 'padding:12px 16px;height:100%;overflow:auto;box-sizing:border-box;overflow-wrap:anywhere';
    // The server knows which page is the right one for the user
    root.append(
        statusOf(context?.context?.checks || []),
        link('Distributors, activity and scanner test', '/plugin/smartparts/')
    );
    target.replaceChildren(root);
}
