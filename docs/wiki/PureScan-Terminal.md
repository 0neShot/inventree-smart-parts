# PureScan Terminal

A page for a workstation with a scanner, without keyboard and mouse. It uses large text, colours and sounds, so you see and hear from a distance whether a scan worked.

Open it with **PureScan Terminal** on the SmartParts page, or at `https://<your-server>/plugin/smartparts/purescan/`.

<img width="90%" alt="PureScan terminal" src="https://github.com/user-attachments/assets/5d3e93e0-5b36-482a-bfad-7bff02bec0b7" />

## Set up

1. Set up the scanner, see [Scanner Setup](Scanner-Setup).
2. Press **Commands** in the terminal and print the sheet. It has a code for each action and quantity.
3. Your stock items and locations need labels with InvenTree's own codes. InvenTree prints them. Both kinds work, the short ones (`INV-SI722`) and JSON (`{"stockitem": 722}`).

## Use

Scan an **action**, then the **stock item**, then what the action needs:

| Action | Then scan | Result |
| :--- | :--- | :--- |
| `SYS:TRANSFER` | item, new location | The item is moved. |
| `SYS:ADD` | item, quantity | The quantity is added. |
| `SYS:REMOVE` | item, quantity | The quantity is taken out. |
| `SYS:STOCKTAKE` | item, counted quantity | The stock is set to this quantity. |
| `SYS:INFO` | item | Shows part, stock and location. Without an action, a scanned item is shown too. |
| `SYS:UNDO` | | Undoes the last action, up to 20. |
| `SYS:CANCEL` | | Starts again. |

**Quantities add up.** Scan `SYS:QTY:10` twice for 20. Scanning the item again adds 1. The action runs 3 seconds after the last scan.

You cannot take out more than there is. Correct such an item in InvenTree.
