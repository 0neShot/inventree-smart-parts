# REST API

All paths start with `https://<your-server>/plugin/smartparts/`.

Send an API token of InvenTree with each request. It has the roles of its user.

```http
Authorization: Token <your token>
```

A list of parts or a BOM takes longer than one request. It runs in the background, and the answer has a number to ask for the progress.

## Parts

| Request | What it does |
| :--- | :--- |
| `GET api/v1/part-lookup/?mpn=LM358` | Shows what an import would create. Optional: `manufacturer`, `category` (ID). Without an exact match, `candidates` has similar parts. |
| `POST api/v1/part-import/` | Creates that part. Needs `mpn`, `manufacturer`, `category` and the `code` of the lookup, which is valid for an hour. With `"update_existing": true`, an existing part gets what it lacks. For `"separate_part"`, see [below](#the-same-mpn-from-another-manufacturer). |
| `GET api/v1/part-check/<part>/` | Lists what is missing or wrong: parameters, units, duplicates, suppliers. |
| `POST api/v1/receive-stock/<part>/` | Adds a stock item: `quantity`, and optionally `location` (ID) and `batch`. |
| `POST api/v1/value-check/` | Looks for [values without a unit](Troubleshooting#values-from-version-120-or-older) in the background. Needs the role "part change". While a check is running, its number is returned. |
| `GET api/v1/value-check/<number>/` | Its progress and result. `?csv=true` for a file. |

The lookup gives no `code` as long as the category is not certain. Repeat it with the `category` to use.

```python
import requests

SERVER = "https://inventree.example.com/plugin/smartparts/api/v1/"
session = requests.Session()
session.headers["Authorization"] = "Token <your token>"

found = session.get(SERVER + "part-lookup/", params={"mpn": "LM358DR"}).json()
if found["code"]:
    answer = session.post(
        SERVER + "part-import/",
        json={
            "mpn": found["mpn"],
            "manufacturer": found["manufacturer"],
            "category": found["category"]["id"],
            "code": found["code"],
        },
    )
    print(answer.json())
else:
    print("Not found, or the category is not certain:", found)
```

### In one step

`POST api/v1/import/` searches and creates in one request, for scripts that trust the category. Without `auto_create` it only searches.

| Field | Default | Meaning |
| :--- | :--- | :--- |
| `mpn` | required | Only an exact MPN or order number is used. Otherwise `candidates` has similar parts, and nothing is created. |
| `manufacturer` | | Chooses one of the candidates. |
| `auto_create` | `false` | Creates the part. If its category is not certain, it goes into the default category. |
| `dry_run` | `false` | Never writes anything. |
| `update_existing` | setting | `true` adds what an existing part lacks, `false` leaves it alone. Without it, `DUPLICATE_ACTION` decides. |
| `separate_part` | `false` | `true` creates the part although [another manufacturer](#the-same-mpn-from-another-manufacturer) has the same MPN. |
| `full_response` | `false` | Also returns all data of each distributor. |

A part that exists is never created again. The `action` is then `skipped` or `updated`, and `part_id` is the existing part.

### The same MPN from another manufacturer

It is a different part. If InvenTree has one, `existing_part` of the lookup, or `duplicate` here, has `"other_manufacturer": true`. That part is not updated, and the new one is not created: the `action` is `skipped`. Ask your user, and send `"separate_part": true` if a separate part is wanted. In a BOM, add `"separate_part": "yes"` to the `edits` of the line.

`POST api/v1/raw-lookup/` with an `mpn` returns the answer of each distributor as it is, to look for errors.

## BOM and ordering

| Request | What it does |
| :--- | :--- |
| `POST api/v1/bom-import/<assembly>/` | Reads a `file`, or CSV as `text`. The `action` is `check` (default, changes nothing), `create` for the missing parts, `open` for InvenTree's importer with the new lines, or `update` for the changed ones. `columns` and `edits` correct what was read. |
| `GET batch/status/<job>/` | Progress of `create`. |
| `GET api/v1/bom-check/<assembly>/` | Parts that cannot be ordered yet, and why. `POST` adds those of direct suppliers. |
| `GET api/v1/find-suppliers/<part>/` | Offers of the distributors. `POST {"add": true}` adds those of the same manufacturer, or the ones in `skus`. |
| `GET api/v1/direct-suppliers/` | All manufacturers, and which of them are direct suppliers. With `?search=` companies of any kind by name. |
| `POST api/v1/direct-suppliers/` | `{"name": "Molex"}` creates a company that is not in InvenTree yet, as a direct supplier. |
| `GET api/v1/direct-suppliers/<company id>/merge/?source=<company id>` | What moves if the source is merged into this company. |
| `POST api/v1/direct-suppliers/<company id>/merge/` | `{"source": 7}` merges company 7 into this one and sets it inactive. This cannot be undone. |
| `POST api/v1/direct-suppliers/<company>/` | `{"enabled": true}` or `false`. `GET` shows first what is missing. |

## Labels and categories

| Request | What it does |
| :--- | :--- |
| `POST api/barcode/lookup/` | Reads the text of a label as `barcode` and finds the part, or the object of an InvenTree code. |
| `GET api/v1/status/` | What is missing for SmartParts to work completely, and for each distributor whether it is ready and how many requests are left. |
| `GET api/v1/mapping-lists/` | Learned categories, synonyms and names of parameters, only for administrators. `POST {"list": "synonyms", "name": "Bead", "value": "Ferrite"}` sets one entry, `"remove": true` removes it. `?list=` shows only one list: `categories`, `synonyms`, `parameters` or `unknown_parameters`. |
| `GET api/category/parameters/?category_id=<category>` | The parameters that a category asks for. With `POST` and `attributes`, also which of them would be used. |

## Distributors

`GET api/requests/` shows for each distributor how many requests are left today. `remaining` is `null` if there is no known limit.

## Errors

| Status | Meaning |
| :--- | :--- |
| 400 | Something in the request is wrong or missing. The answer says what. |
| 401, 403 | The token is missing or wrong, or the user lacks a role. |
| 404 | The part, assembly or job does not exist, or the user may not see it. |
