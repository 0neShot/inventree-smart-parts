# Creating Parts

All ways find the same data, and none creates a part twice.

| You have | Use |
| :--- | :--- |
| one part | [InvenTree's import dialog](#one-part) |
| a bag with a label | [your scanner](#from-a-label) |
| a list of parts | [a file](#from-a-file) |

For the parts of a board, see [Importing a BOM](Importing-a-BOM).

## One part

1. Open a category or the list of parts in InvenTree, and choose **Import from Supplier** in the menu for new parts.
2. Choose **All distributors**, enter the MPN or an order number, and search.
3. Each hit shows the category that SmartParts found. Pick the right one.
4. The category is filled in already. Change it if it is wrong. SmartParts remembers this for the next parts.
5. Follow the dialog to the end.

With **All distributors**, the part gets a supplier part for each distributor that has it. To add a distributor to an existing part, open the dialog from the supplier tab of that part.

The same MPN from another manufacturer is a different part. If InvenTree has one, the hit names it, and you are asked before a separate part is created. The SmartParts page, the scan menu and the BOM import ask as well. A list of MPNs from a file leaves such a part out and says so in the report. A part without a manufacturer could be the same one, so enter its manufacturer first.

If the category is not certain, the hit names the ones that fit equally well, and the field stays empty.

## From a label

Scan the label of a bag, on any page. SmartParts shows what can be done with it, for example to create the part and book the bag into stock. See [Scanner Setup](Scanner-Setup).

## From a file

Use InvenTree's **Import from File**. The file needs a column with the MPNs, which you choose as the name of the part. Turn on the setting **Complete New Parts** before. SmartParts then adds manufacturer, supplier parts, parameters and image in the background, and the category if there is none. This works for parts whose name or IPN is exactly an MPN that only one manufacturer has. Existing values are kept. Parts that were left alone are in Recent Activity with the reason.

With Mouser, a long import takes about 3 seconds per part, because Mouser limits the number of requests.

## Which category a part gets

1. If you corrected this category of the distributor before, yours is used.
2. Otherwise a category with the same name.
3. Otherwise the kind of part decides, in English and German. "Ceramic Capacitors" and "Keramikkondensatoren" are the same.
4. Otherwise the names with the most words in common.

If two fit equally well, SmartParts does not pick one. Categories that InvenTree marks as "structural" cannot hold parts and are never used.

**A part is in the wrong category?** Move it in InvenTree. It gets the parameters of the new category, and those that only the old one asked for are removed. Values that you entered or changed are kept. The next parts of this kind go to the new category.
