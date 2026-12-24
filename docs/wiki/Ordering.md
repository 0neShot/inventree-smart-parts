# Ordering

InvenTree can only order a part that has a **supplier part**: the order number of the part at a supplier.

## Which parts cannot be ordered yet

1. Open an assembly and choose the tab **Order Check**. It lists the parts of the BOM and of its sub-assemblies that cannot be ordered, and why.
2. **Search distributors** looks for all of them.
3. Check the offers, and add the ones you want. The real order numbers are used.

Parts of [direct suppliers](#direct-suppliers) are added with one click, without a search.

| Reason | What to do |
| :--- | :--- |
| No supplier part | Search the distributors. |
| No supplier part, and no MPN to search for | Add a manufacturer part with the MPN in InvenTree. |
| All supplier parts or suppliers are inactive | Make one active again, or search for others. |
| The part is inactive, or not purchaseable | Change this on the part if you want to order it. |
| An assembly without a BOM and without a supplier part | Add its BOM, or a supplier part if you buy it. |

## Direct suppliers

Some manufacturers sell to you directly, for example a sponsor. Then the MPN is also the order number.

1. Open **Purchasing** in InvenTree and choose **Direct Suppliers** on the left, under "Plugin Provided".
2. Enter the name of the company and add it. If it is not in InvenTree yet, it is created.
3. Each part of this manufacturer gets a supplier part with the MPN as its number. New ones follow by themselves.
4. The company can now be chosen as supplier in **Add Purchase Order**.

Distributors write some names differently, such as "Würth Elektronik" and "Wurth Elektronik eiSos". These are separate companies in InvenTree. The page names similar ones that are not included, so that you can add them too.

### The same company twice

If a company is in InvenTree under two names, such as "Wuerth" and "Würth", choose **Merge** next to one of them. For a company that is not in the list, search for it first.

1. Choose the other company. You see how many parts, orders and stock items move, and can change which company stays.
2. After the merge, everything belongs to that company. A part that both had with the same number becomes one, and its orders and stock move with it.
3. The other company is set inactive, not deleted. Later imports with its name use the company that stays. If you activate it again, it is used again.

You cannot undo a merge. It is refused if two supplier parts differ in the pack quantity, because the orders would then count differently. You need the right to delete purchase orders, because parts that exist twice are removed.

Do not delete the old company in place of a merge. InvenTree then deletes its manufacturer and supplier parts too.

The tab **Direct Supplier** on the page of a manufacturer does the same for one company, and shows first which parts are added.

If you remove a company, the supplier parts that were created this way are made inactive, except those in open orders. Nothing is deleted, and others are not touched. The company is no longer offered for new orders, unless it was a supplier before or has an order.

For manufacturer parts that you add without SmartParts, "Enable event integration" has to be on in InvenTree.
