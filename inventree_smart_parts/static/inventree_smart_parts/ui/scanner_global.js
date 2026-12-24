/**
 * SmartParts Global Barcode Scanner Integration
 * ============================================
 * Captures rapid keystroke bursts from USB/Bluetooth hardware barcode scanners
 * on every page of InvenTree. Codes of InvenTree open what they stand for. For a
 * label, scan_menu.js shows what can be done with it.
 *
 * Coexists cleanly with the dedicated PureScan terminal (/plugin/smartparts/purescan/).
 */

import './barcode_input.js';
import { ask, isMenuCode, isOpen, offerAnother, openMenu, scanInMenu, scanInOffer, toast } from './scan_menu.js';
import { text } from './scan_texts.js';

const BAG_KEY = 'smartparts-booked-bag';

(function () {
  'use strict';

  // ── Coexistence Guard: Never intercept on dedicated PureScan route ────────
  if (typeof window !== 'undefined' && window.location.pathname.includes('/purescan')) {
    return;
  }

  // ── Idempotency Guard: Ensure single listener registration ────────────────
  if (window._smartparts_global_scanner_initialized) return;
  window._smartparts_global_scanner_initialized = true;

  const { keyToChar, fixLayout, isLabel, isScan, shieldKey, LONG_CODE } = window.SmartPartsBarcodeInput;

  // ── Input Protection & Keystroke Wedge Listener ───────────────────────────
  const MIN_SCAN_LENGTH  = 4;
  const IDLE_RESET_MS    = 600;

  // Some scanners send no Enter after a long label. Then a pause ends the scan.
  const NO_ENTER_MS = 300;

  let _timer = null;
  let _buffer = '';
  let _times = [];
  let _lastTime = 0;
  let _initialInputValue = null;
  let _activeInputElem = null;

  // Where InvenTree shows what a code can stand for
  const ROUTES = {
    purchaseorder: 'purchasing/purchase-order',
    build: 'manufacturing/build-order',
    salesorder: 'sales/sales-order',
    salesordershipment: 'sales/shipment',
    returnorder: 'sales/return-order',
    transferorder: 'stock/transfer-order',
    supplierpart: 'purchasing/supplier-part',
    manufacturerpart: 'purchasing/manufacturer-part',
    part: 'part',
    stocklocation: 'stock/location',
    stockitem: 'stock/item',
  };

  /** Open something in InvenTree. */
  function go(model, id) {
    window.location.assign(`/web/${ROUTES[model]}/${id}/`);
  }

  let _reading = null;

  /** Handle scans one after the other, so that a fast second one does not replace the first. */
  function handleBarcodeScan(code) {
    const mine = (_reading ? _reading.then(() => readScan(code)) : readScan(code)).finally(() => {
      if (_reading === mine) _reading = null;
    });
    _reading = mine;
  }

  /** Pass a scan to the open menu, or find out what the code stands for. */
  async function readScan(code) {
    if (scanInOffer(code)) return;
    if (isOpen()) {
      await scanInMenu(code);
      return;
    }
    if (isMenuCode(code)) {
      toast(text('old_code'));
      return;
    }

    toast(text('reading'));
    let answer;
    try {
      answer = await ask('', { barcode: code });
    } catch (error) {
      console.warn('SmartParts: scan failed:', error);
      toast(error.shown, 'error');
      return;
    }
    if (answer.type === 'menu') {
      document.querySelector('.sp-toast')?.remove();
      openMenu(code, answer, go);
    } else if (answer.type === 'open' && ROUTES[answer.model]) {
      toast(text('opening'));
      // Two bags can have the same code. The page of the first offers to book another.
      if (answer.is_label && answer.model === 'stockitem') sessionStorage.setItem(BAG_KEY, code);
      go(answer.model, answer.id);
    } else {
      toast(text('unknown_code'), 'error');
    }
  }

  /** After opening a bag that was booked already, see handleBarcodeScan. */
  function showOffer() {
    const code = sessionStorage.getItem(BAG_KEY);
    if (!code) return;
    sessionStorage.removeItem(BAG_KEY);
    offerAnother(code, go).catch((error) => console.warn('SmartParts:', error));
  }

  /** InvenTree's own fields for a code get the scan themselves. */
  function isInvenTreeScanField(field) {
    return (
      field?.getAttribute?.('aria-label') === 'barcode-scan-keyboard-input' ||
      Boolean(field?.labels?.[0]?.textContent.startsWith('Barcode data'))
    );
  }

  // ── Global Keydown Listener ───────────────────────────────────────────────
  /** Handle the buffer if it holds a scan. Returns whether it did. */
  function finishScan() {
    clearTimeout(_timer);
    const captured = _buffer;
    const times = _times;
    const inputBefore = _activeInputElem;
    const valueBefore = _initialInputValue;
    _buffer = '';
    _times = [];
    _initialInputValue = null;
    _activeInputElem = null;

    if (captured.length < MIN_SCAN_LENGTH || !isScan(captured, times)) return false;

    // Restore corrupted active text input
    const ae = document.activeElement;
    if (ae && (ae.tagName === 'INPUT' || ae.tagName === 'TEXTAREA')) {
      if (inputBefore === ae && valueBefore !== null) {
        ae.value = valueBefore;
      } else {
        const val = ae.value || '';
        const typed = captured.replace(/[\x00-\x1f]/g, '');  // never lands in an input
        if (val.includes(typed.slice(0, 8)) || val.endsWith(typed.slice(-4))) {
          ae.value = '';
        }
      }
    }

    handleBarcodeScan(fixLayout(captured));
    return true;
  }

  function onKeydown(e) {
    // PureScan exclusion check
    if (typeof window !== 'undefined' && window.location.pathname && window.location.pathname.includes('/purescan')) {
      return;
    }

    // De-duplication: If another listener already handled this event
    if (e && e._handledBySmartParts) {
      return;
    }

    // Yield if a local dedicated scanner is active on this page (the scanner test, with scanner.js)
    if (typeof window !== 'undefined' && window._smartparts_local_scanner_active === true) {
      return;
    }

    if (!isOpen() && isInvenTreeScanField(document.activeElement)) return;

    const now = e.timeStamp || Date.now();
    const delta = now - _lastTime;
    _lastTime = now;

    if (e.key === 'Enter') {
      if (finishScan()) {
        e.preventDefault();
        e.stopPropagation();
      }
      return;
    }

    const char = keyToChar(e);
    if (!char) return;

    if (delta > IDLE_RESET_MS && _buffer.length > 0) {
      _buffer = '';
      _times = [];
      _initialInputValue = null;
      _activeInputElem = null;
    }

    // Record initial value of focused input at the start of a burst
    if (_buffer.length === 0) {
      const ae = document.activeElement;
      if (ae && (ae.tagName === 'INPUT' || ae.tagName === 'TEXTAREA')) {
        _activeInputElem = ae;
        _initialInputValue = ae.value || '';
      } else {
        _activeInputElem = null;
        _initialInputValue = null;
      }
    }

    shieldKey(e, _buffer);
    _buffer += char;
    _times.push(now);

    // In an input, a long text without label header may be meant for that input
    clearTimeout(_timer);
    if (isLabel(_buffer) || (_buffer.length >= LONG_CODE && !_activeInputElem)) {
      _timer = setTimeout(finishScan, NO_ENTER_MS);
    }
  }

  if (typeof document !== 'undefined') {
    document.addEventListener('keydown', onKeydown, { capture: true });
  }

  if (typeof window !== 'undefined' && window.sessionStorage) showOffer();
})();

export function initGlobalScanner() {
  // Called by InvenTree. The listener is running since this file was loaded.
  return true;
}
