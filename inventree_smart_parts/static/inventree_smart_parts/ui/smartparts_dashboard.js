/**
 * Smart Parts – Dashboard Widget
 *
 * Links to the pages of the plugin on InvenTree's dashboard. Parts are created in
 * InvenTree itself. With the widget, labels can be scanned on every page.
 */

import './scanner_global.js';

const LINKS = [
    ['', 'Overview', 'Distributors and recent activity'],
    ['settings/', 'Status and Tests', 'Connection and scanner'],
    ['purescan/', 'PureScan', 'Book stock with the scanner'],
];

export function renderSmartPartsDashboard(target, context) {
    if (!target) return;

    const rows = LINKS.map(
        ([path, label, description]) => `
            <a href="/plugin/smartparts/${path}" target="_self"
               style="display:block;padding:6px 0;color:inherit;text-decoration:none;">
                <strong style="color:#6366f1;">${label}</strong>
                <span style="opacity:.7;font-size:.85rem;">${description}</span>
            </a>`
    );
    target.innerHTML = `<div style="padding:12px 16px;height:100%;overflow:auto;box-sizing:border-box;">${rows.join('')}</div>`;
}
