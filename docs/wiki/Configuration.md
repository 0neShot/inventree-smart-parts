# Configuration

The settings are in InvenTree's **Admin Center** under **Plugins**, **SmartParts**. The [lists that SmartParts learns](#lists-that-smartparts-learns) have a page of their own there. Only administrators can open both.

Start with the keys of your distributors. The other settings have useful defaults.

## Distributors

A distributor is searched if it is enabled and has its keys. The [page of SmartParts](#the-page-of-smartparts) shows the state and has a **Test** button for each.

| Distributor | Settings | Where to get the keys |
| :--- | :--- | :--- |
| Mouser | `MOUSER_API_KEY` | [Mouser API Hub](https://www.mouser.com/api-search/), "Search API". Mouser allows 30 requests per minute and 1000 per day. |
| DigiKey | `DIGIKEY_CLIENT_ID`, `DIGIKEY_CLIENT_SECRET` | [DigiKey developer portal](https://developer.digikey.com/): create a **production** app with "Product Information V4". |
| LCSC | none | LCSC needs no key. |
| element14, Farnell, Newark | `ELEMENT14_API_KEY`, `ELEMENT14_STORE` | [element14 partner portal](https://partner.element14.com/). The store decides about prices and stock, for example `de.farnell.com`, `uk.farnell.com` or `www.newark.com`. |
| TME | `TME_API_TOKEN`, `TME_API_SECRET`, `TME_COUNTRY`, `TME_CURRENCY` | [TME developer portal](https://developers.tme.eu/). |

Each has a switch as well: `MOUSER_ENABLED`, `DIGIKEY_ENABLED` and `LCSC_ENABLED` are on by default, `ELEMENT14_ENABLED` and `TME_ENABLED` are off.

`API_PRIORITY` says which distributor counts if they differ, for example in the description or a parameter. The default is `mouser,digikey,element14,tme,lcsc`.

### How many requests are left

The page of SmartParts shows it for each distributor. Recent Activity has a warning when less than a tenth is left, and when the limit is reached.

| Setting | Default | Where the number of requests comes from |
| :--- | :--- | :--- |
| `DIGIKEY_DAILY_LIMIT` | `0` | DigiKey sends its limit and what is left with each answer. It also knows the requests of your other programs. |
| `MOUSER_DAILY_LIMIT`, `ELEMENT14_DAILY_LIMIT` | `1000` | SmartParts counts its own requests of the last 24 hours. |
| `LCSC_DAILY_LIMIT`, `TME_DAILY_LIMIT` | `0` | The same. They publish no limit, so only the number of requests is shown. |

Change a limit if your key allows more, or if you want to leave a part of it to other programs. With `0`, SmartParts uses the limit that the distributor sends, or none. These settings are for the display and the warnings. SmartParts does not stop searching by itself.

If the distributor's limit is reached, searches go on with the other distributors.

## Categories

| Setting | Default | Meaning |
| :--- | :--- | :--- |
| `DEFAULT_CATEGORY` | `Uncategorized` | Name of the category for parts whose category is not found or not certain. If it is empty, you have to choose one. |
| `FUZZY_THRESHOLD` | `45` | From 0 to 100: how similar the names must be if SmartParts does not know the kind of part. |

## Parameters

| Setting | Default | Meaning |
| :--- | :--- | :--- |
| `LIMIT_PARAMETERS_TO_CATEGORY` | on | A part only gets the parameters that its category asks for. See [Parameters](Parameter-Engine). |

## Parts and companies

| Setting | Default | Meaning |
| :--- | :--- | :--- |
| `DUPLICATE_ACTION` | `ask` | What the BOM import or a program does with a part that exists: `update` adds what is missing, `skip` and `ask` leave it alone. |
| `COMPLETE_NEW_PARTS` | off | Completes parts that were created without SmartParts, see [Creating Parts](Creating-Parts#from-a-file). |
| `AUTO_CREATE_MANUFACTURERS` | on | Creates the manufacturer if it is missing. |
| `AUTO_CREATE_SUPPLIERS` | on | Creates the distributor if it is missing. |

## Labels and the log

| Setting | Default | Meaning |
| :--- | :--- | :--- |
| `DEFAULT_STOCK_LABEL` | empty | Label template for stock, chosen from a list. If it is empty, the first one is suggested. |
| `DEFAULT_PRINT_PLUGIN` | automatic | Where labels are printed. Automatic uses the label printer you used last, or creates a PDF. |
| `LOG_RETENTION_DAYS` | `365` | How long Recent Activity is kept, 0 for ever. |

## Lists that SmartParts learns

![Finding and learning a category, assigning a parameter, status and log](https://raw.githubusercontent.com/0neShot/inventree-smart-parts/main/docs/images/learning.gif)

They are on the page of SmartParts in the **Admin Center**.

| List | What it is for |
| :--- | :--- |
| Unknown parameters | Names that distributors sent and SmartParts does not know. Choose one of your parameters or ignore them. |
| Learned categories | Which category of a distributor belongs to which one of yours. They are grouped by your categories. Entries whose category does not exist any more come first. |
| Synonyms for categories | Words of a distributor and yours, for example `Bead` and `Ferrite`. |
| Names of parameters | Names of a distributor and yours, and those to ignore. |

Each entry is saved on its own. Recent Activity shows who changed it.

## The page of SmartParts

It says what is missing for SmartParts to work completely. Below are the distributors with their tests, Recent Activity and the scanner test. The entry **SmartParts** is at the bottom left under "Plugin Provided":

* for administrators in the **Admin Center**, together with the lists above
* for everyone else in the **System Overview**, which the navigation menu opens with **Users** or **Groups**

`https://<your-server>/plugin/smartparts/` leads each user to the right one, and so does the widget **Smart Parts** on the dashboard. Recent Activity needs the role to view parts.

## Roles

SmartParts checks the same roles as InvenTree. Creating a part needs "part add", changing one "part change", and booking stock "stock add". Only administrators ("staff" in InvenTree) can clear the log and change the lists above. SmartParts still learns from every user who corrects a category.
