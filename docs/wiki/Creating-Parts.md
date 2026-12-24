# Creating Parts

There are three ways. All of them find the same data, and none creates a part twice.

| You have | Use |
| :--- | :--- |
| one part | [InvenTree's import dialog](#one-part) |
| one part, and you want to check or change every value first | [the SmartParts page](#with-the-editor) |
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

## With the editor

1. Open **SmartParts** in InvenTree's menu, enter the MPN and press Enter. Or scan the label of a bag.
2. If there is no exact match, similar parts are listed. Choose one or search again.
3. Check the values. Category, description, parameters, image and suppliers can be changed.
4. If you have the parts in your hand, enter quantity and location. A label can be printed as well.
5. Save.

<img width="80%" alt="The editor with the data of a part" src="https://github.com/user-attachments/assets/fbe0b652-164a-473f-8753-6d5b64043f88" />

The badges in the list of parameters mean:

| Badge | Meaning |
| :--- | :--- |
| NEW | The distributor has it, the part in InvenTree does not. |
| changed | The part has another value. The old one is shown below. |
| DB | Only the part in InvenTree has it. It is kept. |
| MANUAL | You added it. It stays, also if you change the category. |

A field that you have changed has an orange border.

## From a file

**A few hundred parts with your own columns:** use InvenTree's **Import from File**. Turn on the setting **Complete New Parts** before. SmartParts then adds manufacturer, supplier parts, parameters and image in the background, and the category if there is none. This works for parts whose name or IPN is exactly an MPN that only one manufacturer has. Existing values are kept. Parts that were left alone are in Recent Activity with the reason.

**Only a list of MPNs:** open **Batch Import** on the SmartParts page and choose a CSV or Excel file. The import goes on if you close the page, and there is a report at the end.

With Mouser, a long import takes about 3 seconds per part, because Mouser limits the number of requests.

## Which category a part gets

1. If you corrected this category of the distributor before, yours is used.
2. Otherwise a category with the same name.
3. Otherwise the kind of part decides, in English and German. "Ceramic Capacitors" and "Keramikkondensatoren" are the same.
4. Otherwise the names with the most words in common.

If two fit equally well, SmartParts does not pick one. Categories that InvenTree marks as "structural" cannot hold parts and are never used.

**A part is in the wrong category?** Move it in InvenTree. It gets the parameters of the new category, and those that only the old one asked for are removed. Values that you entered or changed are kept. The next parts of this kind go to the new category.
