/**
 * SmartParts barcode parser
 * =========================
 * Reads distributor labels (ANSI MH10.8.2 / ISO/IEC 15434) in the browser.
 * services/barcode_decoder.py does the same on the server. tests/barcodes.json
 * holds the samples that both must read alike.
 *
 * Stage 1:  fields with separators (GS, or what a scanner sends instead)
 * Stage 2:  no separators. DigiKey labels first, their fixed layout makes them
 *           unambiguous. Otherwise values end at the next strong identifier.
 * Stage 2b: fields separated by spaces
 * Stage 3:  the whole text is the MPN, so that a scan is never lost
 *
 * Exported as SmartPartsBarcodeParser:
 *   .parse(text)      { mpn, quantity, batch, supplierSku, poNumber, raw, source }
 *   .keyToChar(event) the character that a key press of the scanner stands for
 *   .isLabel(text)    whether the text starts like a distributor label
 *   .isScan(text, times) whether a scanner typed the text
 *   .shieldKey(event, buffer) keeps browser shortcuts out of a scan
 *   .fixLayout(text)  the text without wrong characters from a layout mismatch
 */
(function (global) {
  'use strict';

  // ── Constants ──────────────────────────────────────────────────────────────
  const GS  = '\x1d';   // ASCII 29 – Group Separator   (field delimiter)
  const RS  = '\x1e';   // ASCII 30 – Record Separator  (record delimiter)
  const EOT = '\x04';   // ASCII 4  – End Of Transmission

  // Alternative representations some scanner wedges emit instead of true GS
  const GS_SUBSTITUTES = [
    /\{GS\}/gi,           // {GS}
    /\[GS\]/gi,           // [GS]
    /\u241d/g,            // ␝ (visible control picture)
    /\|(?=[1-9A-Z])/g,   // pipe only when followed by a DI char
    /~(?=[1-9A-Z])/g,    // tilde only when followed by a DI char
  ];

  const RS_SUBSTITUTES = [
    /\{RS\}/gi,
    /\[RS\]/gi,
    /\u241e/g,
  ];

  // A scanner set to German types for Windows. On a German Mac the same keys
  // give other characters, so that "[)>06~" arrives as "{)\u00b006\u00b1".
  const GERMAN_MAC_HEADER = '{)\u00b0';
  const GERMAN_MAC_CHARS = { '{': '[', '\u00b0': '>', '\u00b1': GS };

  // Looser "looks like 2D" heuristic used when the header has been stripped
  // but field separators are still present.
  const HAS_GS_RE = /[\x1d\u241d]|\{GS\}|\[GS\]|[~|](?=[1-9A-Z])/i;


  // ────────────────────────────────────────────────────────────────────────────
  //  Core field extractor (for pre-split fields)
  // ────────────────────────────────────────────────────────────────────────────

  /**
   * Given an array of already-split field strings (data identifiers + values),
   * populate a result object according to ANSI MH10.8.2 DI assignments.
   */
  function _extractFields(fields, result) {
    let reference = '';
    for (const f of fields) {
      const t = f.trim();
      if (!t) continue;

      // Skip format-header tokens
      if (t === '[)>' || t === '06' || t === '05' || t.startsWith('[)>')) continue;

      // 1P → Manufacturer Part Number  (check before plain 'P')
      if (t.length > 2 && t.startsWith('1P')) {
        result.mpn = result.mpn || t.slice(2).trim();
        continue;
      }
      // 30P → Distributor SKU (Mouser/DigiKey part number)
      if (t.length > 3 && t.startsWith('30P')) {
        result.supplierSku = result.supplierSku || t.slice(3).trim();
        continue;
      }
      // P → Customer reference, often the MPN
      if (t.length > 1 && t.startsWith('P') && !t.startsWith('PO')) {
        reference = reference || t.slice(1).trim();
        continue;
      }
      // Q → Quantity  (digit must immediately follow)
      if (t.length > 1 && t.startsWith('Q') && /^\d/.test(t[1])) {
        const q = parseInt(t.slice(1), 10);
        if (!isNaN(q) && q > 0 && result.quantity === null) result.quantity = q;
        continue;
      }
      // 1T → Lot / Batch Code
      if (t.length > 2 && t.startsWith('1T')) {
        result.batch = result.batch || t.slice(2).trim();
        continue;
      }
      // 4L → Country of Origin (informational, ignored)
      // K → Customer PO / Reference Number
      if (t.length > 1 && t.startsWith('K') && /\S/.test(t[1])) {
        result.poNumber = result.poNumber || t.slice(1).trim();
        continue;
      }
    }

    // Only 1P is always the MPN. P can be the customer's own number.
    if (!result.mpn) result.mpn = reference;
    else result.supplierSku = result.supplierSku || reference;
  }


  // ────────────────────────────────────────────────────────────────────────────
  //  Stage 1 – Strict ANSI/ISO parser
  // ────────────────────────────────────────────────────────────────────────────

  function _tryAnsiParse(raw, result) {
    const hasHeader = raw.includes('[)>') || /^\x05\x06/.test(raw);
    const hasGs     = HAS_GS_RE.test(raw);
    if (!hasHeader && !hasGs) return false;

    // Normalise GS/RS substitutes → real control chars
    let norm = raw;
    for (const re of GS_SUBSTITUTES)  norm = norm.replace(re, GS);
    for (const re of RS_SUBSTITUTES)  norm = norm.replace(re, RS);
    norm = norm.replace(/\{EOT\}|\u2404/gi, EOT);

    // Split on any separator
    const fields = norm.split(/[\x1d\x1e\x04]/).map(f => f.trim()).filter(Boolean);

    // If we only got 1 field, separators were absent → don't claim success
    if (fields.length < 2) return false;

    _extractFields(fields, result);

    const found = !!(result.mpn || result.quantity !== null || result.batch);
    if (found) result.source = 'ansi';
    return found;
  }


  // ────────────────────────────────────────────────────────────────────────────
  //  Stage 2 – GS-Stripped DataMatrix parser (strong-boundary algorithm)
  // ────────────────────────────────────────────────────────────────────────────
  //
  // When the keyboard wedge strips ASCII 29/30 separators, all DI fields are
  // concatenated into a single string.  Naively splitting on DI prefixes fails
  // because part numbers can contain letters that look like DI prefixes
  // (e.g. "STM32F103C8T6" contains S, "LMK107BBJ106MALT" contains LT).
  //
  // Solution: classify DIs as STRONG or WEAK.
  //   • Strong DIs (numeric-prefixed: 1P, 1T, 1K, 30P, 6D, Q+digit) are
  //     always treated as field boundaries when terminating a value.
  //   • Weak DIs (BT, LT, DC, PN, K, P, etc.) are only valid as field
  //     STARTERS when preceded by a non-alphanumeric char or at position 0.
  //     They are NEVER used as value terminators.

  /**
   * DI definition table: [prefix, resultKey, isStrong]
   * Ordered longest-prefix-first for greedy matching.
   */
  const DI_TABLE = [
    ['30P', 'supplierSku', true ],
    ['QTY', 'quantity',    true ],
    ['1K',  'poNumber',    true ],
    ['1P',  'mpn',         true ],
    ['1T',  'batch',       true ],
    ['1S',  null,          true ],
    ['2S',  null,          true ],
    ['3S',  null,          true ],
    ['4L',  null,          true ],
    ['6D',  null,          true ],   // Date code (strong)
    ['9D',  null,          false],   // Date code (weak – 9D at qty end causes false hits)
    ['PN',  'reference',         false],
    ['PO',  'poNumber',    false],
    ['QT',  'quantity',    false],
    ['BT',  'batch',       false],
    ['BX',  null,          false],
    ['DC',  null,          false],
    ['LT',  'batch',       false],
    ['RV',  null,          false],
    ['K',   'poNumber',    false],
    ['Q',   'quantity',    false],
    ['P',   'reference',         false],
    ['V',   null,          false],
    ['S',   null,          false],
  ];

  // Data identifiers that can follow a quantity directly when the scanner sends
  // no separators.
  const DI_AFTER_QUANTITY =
    '30P|1P|1T|1K|10K|11K|14K|1S|2S|3S|4L|6D|9D|10D|16D|11Z|12Z|13Z|20Z';

  // Where a field value ends. "BQ24075RGTR" contains Q and digits, but no
  // quantity: no identifier follows.
  const _STRONG_BOUNDARY_RE = new RegExp(
    '(?=30P|QTY|1[PTKSE]|2S|3S|4L|6D'
    + `|Q\\d+(?:${DI_AFTER_QUANTITY}|[^0-9A-Z]|$)|$)`
  );

  const DIGIKEY_STRIPPED_RE = new RegExp(
    '^P.*?1P(?<mpn>.+?)30P(?<sku>.*?K.*?)1K\\d+10K\\d+.*?'
    + '1T(?<batch>.*)11K\\d+4L[A-Z]{0,2}Q(?<quantity>\\d+)11ZPICK'
  );

  /**
   * Split a quantity from the identifier that follows without a separator.
   *
   * In "Q311K1" the quantity is 3 (then 11K) or 31 (then 1K). Returns '' in
   * such a case, because a wrong quantity is worse than none.
   */
  function _quantityDigits(digits, rest) {
    if (digits.length > 9) return '';
    if (!/^[A-Za-z]/.test(rest)) return digits;
    const text = digits + rest[0];
    const splits = DI_AFTER_QUANTITY.split('|')
      .filter(di => text.endsWith(di) && text.length > di.length)
      .map(di => text.slice(0, -di.length));
    if (splits.length === 0) return digits;
    return splits.length === 1 ? splits[0] : '';
  }

  function _tryDigikeyParse(body, result) {
    if (body.length > 500) return false;  // keeps the pattern fast for any input
    const m = body.match(DIGIKEY_STRIPPED_RE);
    if (!m) return false;
    result.mpn = m.groups.mpn;
    result.quantity = parseInt(m.groups.quantity, 10) || null;
    result.batch = m.groups.batch;
    // The end of the SKU is only clear with DigiKey's usual ending. The order
    // reference behind it cannot be told apart.
    const sku = m.groups.sku.match(/^.+?-ND(?=K)/);
    result.supplierSku = sku ? sku[0] : '';
    result.source = 'heuristic';
    return true;
  }

  /**
   * Iterative scanner with strong-boundary value extraction.
   * Walks through the body string, matching DI prefixes greedily,
   * then capturing values until the next STRONG DI boundary.
   */
  function _tryHeuristicParse(raw, result) {
    raw = raw.replace(/[\x00-\x1f]/g, '');
    const headerMatch = raw.match(/^\[?\)?>?\s*\[\)>(?:05|06)/);
    if (!headerMatch) return false;

    const body = raw.slice(headerMatch[0].length);
    if (!body) return false;

    if (_tryDigikeyParse(body, result)) return true;

    let pos = 0;
    let matchCount = 0;
    const fields = {};  // key → value (first wins)

    while (pos < body.length) {
      let matched = false;

      for (const [prefix, key, isStrong] of DI_TABLE) {
        if (body.length - pos < prefix.length) continue;
        if (body.substr(pos, prefix.length) !== prefix) continue;

        // ── Single-char DI validation ──
        if (prefix.length === 1) {
          if (prefix === 'Q') {
            // Q is only a DI when followed by a digit
            if (pos + 1 >= body.length || !/\d/.test(body[pos + 1])) continue;
          } else if (prefix === 'K' || prefix === 'P') {
            // Only valid at position 0 or after non-alphanumeric
            if (pos > 0 && /[A-Za-z0-9]/.test(body[pos - 1])) continue;
          } else {
            // S, V — too ambiguous as single-char starters, skip
            continue;
          }
        }

        // ── Weak 2-char DI validation ──
        // Only valid as field starters at position 0 or after non-alnum
        if (!isStrong && prefix.length === 2) {
          if (pos > 0 && /[A-Za-z0-9]/.test(body[pos - 1])) continue;
        }

        // ── Extract value ──
        const after = body.slice(pos + prefix.length);
        let value = '';

        if (key === 'quantity') {
          const digits = after.match(/^\d*/)[0];
          const quantity = _quantityDigits(digits, after.slice(digits.length));
          value = quantity || digits;
          if (digits && !(key in fields)) fields[key] = parseInt(quantity, 10) || null;
        } else {
          // Use STRONG boundaries only for value termination
          const bm = _STRONG_BOUNDARY_RE.exec(after);
          if (bm && bm.index > 0) {
            value = after.slice(0, bm.index);
          } else if (bm && bm.index === 0) {
            value = '';
          } else {
            value = after;
          }

          if (value && key && !(key in fields)) {
            fields[key] = value.trim();
          }
        }

        pos += prefix.length + value.length;
        matchCount++;
        matched = true;
        break;
      }

      if (!matched) {
        pos++;
      }
    }

    // Populate result from extracted fields
    result.mpn = fields.mpn || fields.reference || '';
    if (fields.quantity)    result.quantity     = fields.quantity;
    if (fields.batch)       result.batch       = fields.batch;
    if (fields.supplierSku) result.supplierSku = fields.supplierSku;
    if (fields.poNumber)    result.poNumber    = fields.poNumber;

    const found = !!(result.mpn || result.quantity !== null || result.batch);
    if (found && matchCount >= 2) {
      result.source = 'heuristic';
      return true;
    }
    return false;
  }


  // ────────────────────────────────────────────────────────────────────────────
  //  Stage 2b – Regex scan (non-DataMatrix, DI labels with whitespace)
  // ────────────────────────────────────────────────────────────────────────────

  function _tryRegexParse(raw, result) {
    if (!/(?:^|\s)(?:1P|30P|P|Q|1T|K)/.test(raw)) return false;

    const m1P = raw.match(/(?:^|\s)1P([^\s]+)/);
    if (m1P && !result.mpn) result.mpn = m1P[1];

    const m30P = raw.match(/(?:^|\s)30P([^\s]+)/);
    if (m30P && !result.supplierSku) result.supplierSku = m30P[1];

    const mP = raw.match(/(?:^|\s)P([^\s]+)/);
    if (mP) {
      if (!result.mpn) result.mpn = mP[1];
      else result.supplierSku = result.supplierSku || mP[1];
    }

    if (result.quantity === null) {
      const mQ = raw.match(/(?:^|\s)Q(\d+)/);
      if (mQ) result.quantity = parseInt(mQ[1], 10);
    }

    if (!result.batch) {
      const m1T = raw.match(/(?:^|\s)1T([^\s]+)/);
      if (m1T) result.batch = m1T[1];
    }

    if (!result.poNumber) {
      const mK = raw.match(/(?:^|\s)K(\S+)/);
      if (mK) result.poNumber = mK[1];
    }

    const found = !!(result.mpn || result.quantity !== null || result.batch);
    if (found) result.source = 'regex';
    return found;
  }


  // ────────────────────────────────────────────────────────────────────────────
  //  Stage 3 – Graceful fallback
  // ────────────────────────────────────────────────────────────────────────────

  // Vishay: fixed columns without identifiers. macOS can turn the double spaces
  // into periods when the scan goes into a text field.
  const VISHAY_RE = new RegExp(
    '^.*?[A-Z0-9]{10}\\d\\d/\\d\\d/\\d\\d[\\s.]+\\d{3}[\\s.]+'
    + '(?<batch>[A-Z0-9]+)[\\s.]+(?<quantity>\\d{1,9})\\.000[\\s.]+\\d{8}(?!\\d)'
  );

  function _tryVishayParse(raw, result) {
    const m = raw.length <= 500 ? raw.match(VISHAY_RE) : null;
    if (!m) return false;
    // The label has no reliable MPN, so the user has to enter it
    result.quantity = parseInt(m.groups.quantity, 10) || null;
    result.batch = m.groups.batch;
    result.source = 'vishay';
    return true;
  }

  function _fallbackParse(raw, result) {
    const cleaned = raw.replace(/[\x00-\x1f\x7f]+/g, '').trim();
    if ((cleaned.startsWith('{') && cleaned.endsWith('}')) || cleaned.startsWith('INV-')) {
      result.source = 'native_internal';
      return;
    }
    if (cleaned.length > 80 || /\s{2}/.test(cleaned)) {
      result.source = 'unknown';  // some other code, certainly no MPN
      return;
    }
    if (cleaned) {
      result.mpn    = cleaned;
      result.source = 'fallback';
    }
  }


  // ────────────────────────────────────────────────────────────────────────────
  //  Public: parse()
  // ────────────────────────────────────────────────────────────────────────────

  /**
   * Main entry point.  Returns a normalised result object:
   * {
   *   mpn:         string  – Manufacturer Part Number (may be empty)
   *   quantity:    number|null
   *   batch:       string
   *   supplierSku: string
   *   poNumber:    string
   *   raw:         string  – original unmodified input
   *   source:      'ansi' | 'heuristic' | 'regex' | 'fallback' | ''
   * }
   */
  function parse(raw) {
    const result = {
      mpn:         '',
      quantity:    null,
      batch:       '',
      supplierSku: '',
      poNumber:    '',
      raw:         raw || '',
      source:      '',
    };

    if (!raw || !raw.trim()) return result;

    raw = fixLayout(raw);

    // Stage 1: full ANSI structured parse (real separators present)
    if (_tryAnsiParse(raw, result)) return result;

    // Stage 2: heuristic iterative scan (header present, separators stripped)
    if (_tryHeuristicParse(raw, result)) return result;

    if (_tryVishayParse(raw, result)) return result;

    // Stage 2b: regex scan for space-separated DI labels
    if (_tryRegexParse(raw, result)) return result;

    // Stage 3: plain barcode / manual input – never discard
    _fallbackParse(raw, result);
    return result;
  }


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
    if (!text.trimStart().startsWith(GERMAN_MAC_HEADER)) return text;
    return text.replace(/[{\u00b0\u00b1]/g, char => GERMAN_MAC_CHARS[char]);
  }


  // ────────────────────────────────────────────────────────────────────────────
  //  Public: isScan()
  // ────────────────────────────────────────────────────────────────────────────

  const LONG_CODE = 30;

  /** Whether the text starts like a distributor label. */
  function isLabel(text) {
    return /^\s*\[\)>/.test(fixLayout(text));
  }

  /**
   * Tell a scan from text typed by hand, by content and speed. Bluetooth
   * scanners slow down on long codes, so those get more time per character.
   *
   * @param {string}   text   the typed characters
   * @param {number[]} times  when each of them was typed, in milliseconds
   */
  function isScan(text, times) {
    if (isLabel(text)) return true;  // nobody types a label header

    const gaps = times.slice(1).map((time, i) => time - times[i]);
    const count = Math.max(gaps.length, 1);
    const fast = gaps.filter(gap => gap < 50).length / count;
    const average = gaps.reduce((sum, gap) => sum + gap, 0) / count;
    return fast >= 0.8 || (text.length >= LONG_CODE && average <= 70);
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
    if (!text.trimStart().startsWith(GERMAN_MAC_HEADER)) return text;
    return text.replace(/[{\u00b0\u00b1]/g, char => GERMAN_MAC_CHARS[char]);
  }


  // ────────────────────────────────────────────────────────────────────────────
  //  Public: isScan()
  // ────────────────────────────────────────────────────────────────────────────

  /**
   * Tell a scan from text typed by hand, by content and speed. Bluetooth
   * scanners slow down on long codes, so those get more time per character.
   *
   * @param {string}   text   the typed characters
   * @param {number[]} times  when each of them was typed, in milliseconds
   */
  function isScan(text, times) {
    if (isLabel(text)) return true;  // nobody types a label header

    const gaps = times.slice(1).map((time, i) => time - times[i]);
    const count = Math.max(gaps.length, 1);
    const fast = gaps.filter(gap => gap < 50).length / count;
    const average = gaps.reduce((sum, gap) => sum + gap, 0) / count;
    if (fast >= 0.8 || (text.length >= 30 && average <= 70)) return true;

    if (text.length >= 30) {
      console.info(
        `[SmartParts] Not taken as a scan: ${text.length} characters, `
        + `${Math.round(average)} ms each, ${Math.round(fast * 100)} % below 50 ms`
      );
    }
    return false;
  }


  global.SmartPartsBarcodeParser = { parse, keyToChar, fixLayout, isLabel, isScan, shieldKey, LONG_CODE };

})(typeof window !== 'undefined' ? window : globalThis);
