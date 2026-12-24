# Importing a BOM

SmartParts reads the BOM of a board, creates the parts that are missing, and hands the lines to InvenTree's own importer.

## Before you start

* Export the BOM as `.csv` or `.xlsx`, from Altium or another program.
* The file needs a column with the **MPN**. Manufacturer, designator, quantity and description help.
* Create a part in InvenTree for the board and mark it as an **assembly**.

## Import

1. Open the assembly and choose the tab **Import BOM**. Choose the file.
2. **Check the columns.** SmartParts shows which column it uses for what. Choose another one if that is wrong.
3. **Check the lines.** Those under **Please check** need a look, and each says why. Press **Change** to correct the MPN or the manufacturer. If the part with this MPN is from another manufacturer than in the file, press **Create as a separate part**, or keep the one that exists.
4. **Create the missing parts.** They come from the distributors, with everything as in [Creating Parts](Creating-Parts). You can close the page, the import goes on.
5. **Open the import.** InvenTree's importer shows the prepared rows. Check and import them there.

Nothing in the BOM changes before step 5.

## Lines without a part

A line without a clear part is not left out. It appears in InvenTree's importer without a part, and you choose it there. This happens if

* the line has no MPN, for example a mounting hole,
* several parts in InvenTree have the MPN,
* no distributor has it.

## Importing it again

After a new revision of the board, import the new file in the same way. SmartParts compares it with the BOM:

* New lines can be added.
* Lines with another quantity or other designators can be updated.
* Parts that are not in the file anymore are listed. Remove them yourself if they are no longer needed.

A part is never added twice.

Next, see which parts [cannot be ordered yet](Ordering).
