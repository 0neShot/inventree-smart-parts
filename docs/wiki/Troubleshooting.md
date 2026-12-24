# Troubleshooting

Look at **Activity Log** on the SmartParts page first. It shows what was done by whom, and errors with their reason.

| Problem | Reason and solution |
| :--- | :--- |
| A distributor is missing in the import dialog | It is not enabled, or its keys are missing. See [Configuration](Configuration#distributors). |
| DigiKey: 401 | The keys are wrong, or they belong to a sandbox app. DigiKey needs a **production** app. |
| Mouser: 403 or no answer after many searches | The key is wrong, or the limit of 1000 requests per day is reached. The SmartParts page shows [how many are left](Configuration#how-many-requests-are-left). |
| An import waits and does not start | InvenTree's background worker does not run. |
| The tabs of SmartParts are missing | Turn on "Enable interface integration", see [Installation](Installation#allow-what-the-plugin-needs). |
| A part has no parameters | Its category has no templates, see [Parameters](Parameter-Engine). |
| "Category is structural and cannot hold parts" | Choose a category below it. |
| A category is not found, or a wrong one | Move the part to the right category, or choose it in the import dialog. SmartParts remembers it. |
| A label is read wrong | See [Scanner Setup](Scanner-Setup). |
| No label is printed in PureScan | Choose a template in `DEFAULT_STOCK_LABEL`. |

## Values from version 1.2.0 or older

These versions saved only the number of a value. 100 nF became `100`, and InvenTree reads it in the unit of the template, for example as 100 µF. An update does not change these values.

SmartParts can find them. It compares every number without a unit with the distributors and lists those that are most likely wrong. **It changes nothing.**

With an API token:

```bash
SERVER=https://inventree.example.com
TOKEN="Authorization: Token <your token>"

# Start, the answer has the number of the check
curl -X POST -H "$TOKEN" $SERVER/plugin/smartparts/api/v1/value-check/

# Progress, and what was found so far
curl -H "$TOKEN" $SERVER/plugin/smartparts/api/v1/value-check/<number>/

# The same as a table for Excel
curl -H "$TOKEN" -o values.csv "$SERVER/plugin/smartparts/api/v1/value-check/<number>/?csv=true"
```

Or ask a [language model](Language-Models) for it.

* `wrong` has the saved value and the one of the distributor. Correct them in InvenTree.
* `unchecked` has the parts that could not be compared, and why. A part without an MPN is one of them.
* If `stopped_after` has a number, the distributors gave no more answers, for example because of a daily limit. Go on the next day with `-H "Content-Type: application/json" -d '{"after": <number>}'` in the first command.

InvenTree deletes the result after a few days.
