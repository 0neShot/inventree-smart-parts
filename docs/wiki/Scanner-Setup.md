# Scanner Setup

SmartParts works with any 2D scanner that types like a keyboard, by USB or Bluetooth. Many need no setup. Test yours first.

## Test it

1. Open the [page of SmartParts](Configuration#the-page-of-smartparts), and there **Scanner test**.
2. Click into the field and scan the label of a bag.
3. It says whether the separators arrive, and what was read. Compare MPN and quantity with the label.

If they are right, you are done. If not, the separators are probably missing.

## Separators

A label holds several values: MPN, quantity, batch. An invisible character is between them, the *group separator* (ASCII 29, hex `1D`). Many scanners type it as Ctrl+], which SmartParts understands. Some leave it out, and then this:

```text
[)>06~1PSTM32F103C8T6~Q10~1T2134
```

arrives like this, and SmartParts has to guess where a value ends:

```text
[)>061PSTM32F103C8T6Q101T2134
```

To avoid this, let the scanner send a tilde `~` instead of the invisible character.

### Netum Scanners (L8BL Pro, DS7500, etc.)
1. Refer to the official [Netum Edit - Replace Plugin Documentation](https://doc3.netum.net/plugins/edit-replace.html).
2. Scan the setup barcode to enter **Program Mode**.
3. Scan the barcode to enable the **Character Replace** feature.
4. Set the replacement rule:
   * **Target Character (HEX):** `1D` (Invisible ASCII Group Separator)
   * **Replacement Character (HEX):** `7E` (Printable ASCII Tilde `~`)
5. Scan the **Save & Exit** barcode on your scanner programming card.

### Zebra / Symbol Scanners (DS2208, DS3608, DS8108)
1. Open **Zebra 123Scan** on your workstation.
2. Create or modify a configuration profile for your scanner model.
3. In **Modify Data > Advanced Data Formatting (ADF)**, add an action:
   * *Replace String:* `\x1D` with `~`
4. Load the configuration profile onto the scanner via USB or print the generated programming barcode sheet.

### Honeywell Scanners (Xenon 1900, Voyager 1400g)
1. Open **Honeywell EZConfig for Scanning**.
2. Navigate to **Data Formatting > Format Editor**.
3. Create a replacement rule replacing ASCII character `29` (`0x1D`) with ASCII character `126` (`0x7E`, `~`).
4. Save and transmit to the scanner.

### Datalogic Scanners (Gryphon, QuickScan)
1. Open **Datalogic Aladdin**.
2. Navigate to **Data Editing > Character Replacement**.
3. Map character `0x1D` to `0x7E`.
4. Apply the configuration.

### Other scanners

Look for "character replacement" or "data formatting" in the manual, and replace hex `1D` with hex `7E`.

## Keyboard language

The scanner must be set to the same keyboard language as the computer. Otherwise characters are swapped, for example `Y` and `Z`. The manual has a code for each language.

A scanner set to German on a German Mac sends some wrong characters. SmartParts corrects them.

## What happens after a scan

You can scan on every page of InvenTree. You do not have to click into a field first.

| You scan | What happens |
| :--- | :--- |
| a code of InvenTree, such as a location or a stock item | its page opens |
| a bag that is booked already | its stock item opens |
| a bag with a part that is in InvenTree | a menu: receive it on an open order, add it to existing stock, or book it as new stock |
| a bag with a new part | a menu: create the part, and book the bag if you want |

Every choice has a QR code. Scanning it does the same as a click. Nothing is booked before. If the label has no MPN, SmartParts asks for it and keeps the quantity and the batch.

## Move, add, remove and count stock

InvenTree does this itself:

* **Move one item:** scan it, choose **Scan into location** in the barcode menu of its page, and scan the location.
* **Move several items:** scan the location, choose **Scan in stock items**, and scan the items.
* **Add, remove, count:** scan the item and use the stock actions of its page.
* **Many items at once:** open **Scan Barcode** in the navigation menu, scan them, select them and choose the action.

InvenTree has no undo. The tab **History** of the item shows what was booked, so that you can book it back.

## Labels that are read

DigiKey, Mouser, LCSC, TME, Würth, Vishay and WIMA (MAT label), and others that follow the standard ANSI MH10.8.2. A label that is not read? Please [open an issue](https://github.com/0neShot/inventree-smart-parts/issues) with the text that the [scanner test](#test-it) shows. Replace order numbers first.
