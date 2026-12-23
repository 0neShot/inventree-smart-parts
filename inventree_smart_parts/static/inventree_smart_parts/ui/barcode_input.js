/**
 * SmartParts barcode input
 * ========================
 * What a scanner types into the browser. The content of a label is read on the
 * server, see services/label_formats/. This file does not know any fields.
 *
 * Exported as SmartPartsBarcodeInput:
 *   .read(text)       the content of a label, from the server
 *   .keyToChar(event) the character that a key press of the scanner stands for
 *   .isLabel(text)    whether the text starts like a distributor label
 *   .isScan(text, times) whether a scanner typed the text
 *   .shieldKey(event, buffer) keeps browser shortcuts out of a scan
 *   .fixLayout(text)  the text without wrong characters from a layout mismatch
 */
(function (global) {
  'use strict';

  const GS  = '\x1d';   // ASCII 29 – Group Separator   (field delimiter)
  const RS  = '\x1e';   // ASCII 30 – Record Separator  (record delimiter)
  const EOT = '\x04';   // ASCII 4  – End Of Transmission

  // A scanner set to German types for Windows. On a German Mac the same keys
  // give other characters: "[)>06~" arrives as "{)\u00b006\u00b1", and "{a:1}" as
  // "|a:1\u2260". fix_layout() in services/barcode_decoder.py does the same.
  const GERMAN_MAC = [
    { start: /^\s*\{\)\u00b0/, characters: { '{': '[', '\u00b0': '>', '\u00b1': GS } },
    { start: /^\s*\|(?:"|[a-z]+:)/, characters: { '|': '{', '\u2260': '}' } },
  ];


  // ────────────────────────────────────────────────────────────────────────────
  //  Public: keyToChar()
  // ────────────────────────────────────────────────────────────────────────────

  /**
   * Many scanners type control characters as Ctrl combinations: Ctrl+] is GS,
   * Ctrl+^ is RS and Ctrl+D is EOT. The key position (code) is checked as well,
   * because the key has another name on other keyboard layouts.
   * Returns '' for keys that are no text.
   */
  function keyToChar(e) {
    // Windows reports AltGr, used to type [ or ] on many layouts, as Ctrl+Alt
    if (e.ctrlKey && !e.altKey) {
      if (e.key === ']' || e.code === 'BracketRight') return GS;
      if (e.key === '^' || e.code === 'Digit6') return RS;
      if (e.key === 'd' || e.key === 'D') return EOT;
      return '';
    }
    if (e.metaKey || !e.key || e.key.length > 1) return '';
    return e.key;
  }


  /**
   * Keep the browser from acting on a key in the middle of a scan. In Firefox
   * / and ' open the quick find, which then swallows the rest of the code.
   */
  function shieldKey(e, buffer) {
    if (!buffer) return;
    const target = e.target || {};
    const editable = /^(INPUT|TEXTAREA|SELECT)$/.test(target.tagName) || target.isContentEditable;
    const opensQuickFind = (e.key === '/' || e.key === "'") && !editable;
    const controlInLabel = e.ctrlKey && isLabel(buffer);
    if (opensQuickFind || controlInLabel) e.preventDefault();
  }

  /** Undo wrong characters from a German scanner on a German Mac. */
  function fixLayout(text) {
    for (const { start, characters } of GERMAN_MAC) {
      if (start.test(text)) return [...text].map(char => characters[char] || char).join('');
    }
    return text;
  }


  // ────────────────────────────────────────────────────────────────────────────
  //  Public: isScan()
  // ────────────────────────────────────────────────────────────────────────────

  const LONG_CODE = 30;

  /** Whether the text starts like a distributor label. Nobody types that by hand. */
  function isLabel(text) {
    return /^\s*(\[\)>|\{pbn:)/.test(fixLayout(text));
  }

  /**
   * Tell a scan from text typed by hand, by content and speed. Bluetooth
   * scanners slow down on long codes, so those get more time per character.
   *
   * @param {string}   text   the typed characters
   * @param {number[]} times  when each of them was typed, in milliseconds
   */
  function isScan(text, times) {
    if (isLabel(text)) return true;

    const gaps = times.slice(1).map((time, i) => time - times[i]);
    const count = Math.max(gaps.length, 1);
    const fast = gaps.filter(gap => gap < 50).length / count;
    const average = gaps.reduce((sum, gap) => sum + gap, 0) / count;
    return fast >= 0.8 || (text.length >= LONG_CODE && average <= 70);
  }


  // ────────────────────────────────────────────────────────────────────────────
  //  Public: read()
  // ────────────────────────────────────────────────────────────────────────────

  /**
   * Let the server read a label. Resolves to { mpn, quantity, batch,
   * supplier_sku, po_number, source, distributor, raw }. If the server does not
   * answer, the MPN is empty and the source says why.
   */
  async function read(text) {
    try {
      const response = await fetch(
        '/plugin/smartparts/api/barcode/parse/?barcode=' + encodeURIComponent(text),
        { credentials: 'same-origin' }
      );
      if (!response.ok) throw new Error(`HTTP ${response.status}`);
      return await response.json();
    } catch (err) {
      console.error('[SmartParts] The server could not read the scan:', err);
      return { mpn: '', quantity: null, batch: '', supplier_sku: '', po_number: '', source: 'Server not reachable', raw: text };
    }
  }


  global.SmartPartsBarcodeInput = { read, keyToChar, fixLayout, isLabel, isScan, shieldKey, LONG_CODE };

})(typeof window !== 'undefined' ? window : globalThis);
