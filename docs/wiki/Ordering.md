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

1. Open the company in InvenTree and choose the tab **Direct Supplier**. It is there for manufacturers.
2. The tab shows what would be created. Turn it on.
3. Each part of this manufacturer gets a supplier part with the MPN as its number. New ones follow by themselves.

If you turn it off, the supplier parts that were created this way are made inactive. Nothing is deleted, and others are not touched.

For manufacturer parts that you add without SmartParts, "Enable event integration" has to be on in InvenTree.
