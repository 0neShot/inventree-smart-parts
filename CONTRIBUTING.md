# Contributing

## Local InvenTree

You need Docker, `make`, Python 3.12 and Node.js 22.

```bash
make up      # InvenTree at http://localhost:8000, login admin / smartparts
make down    # stop, data is kept
make reset   # delete all local data
```

The first start takes a few minutes. SmartParts is mounted from your working
copy and active, and the server reloads when a Python file changes.

The database, uploads and the API keys you enter in the UI live in Docker
volumes on your machine, outside the repository. To change the InvenTree
version, port or password, copy `dev/.env.example` to `dev/.env`.

## Tests: red, green, refactor

1. Write a test that shows the bug or the missing feature. It must fail.
2. Change the code until it passes.
3. Clean up while the tests stay green.

```bash
make test-unit                              # a few seconds, no InvenTree
make test-integration                       # in a real InvenTree
make test-integration INVENTREE_TAG=1.6.0   # in another version
make lint
```

### A new label format

A label that does not scan becomes a new entry in `tests/barcodes.json`, with the
scanned text and what must be read from it. The settings page shows the text
under "Scanner Diagnostic Tool". Replace order numbers and serial numbers.

If no existing format fits, add a module with a `read(text)` function to
`inventree_smart_parts/services/label_formats/` and name it in `FORMATS` in the
`__init__.py` there. `lcsc.py` is a short example. The browser does not need to
know the format.

### A category that is not found

Add the category of the distributor to `tests/categories.json` with the category it
belongs to in each of the three trees (`null` for none, a list if several are fine).
Then add the missing words to `inventree_smart_parts/services/category_kinds.py`.

### Where tests go

Put logic that does not need the database in `tests/unit`, everything else in
`tests/integration`. Tests never call a distributor. Use recorded answers with
keys, order numbers and customer data removed.

## Issues, commits and pull requests

- Every change has an issue. Create one if it is missing.
- Keep commits small and name the issue, for example
  `fix: read quantity from DigiKey labels (#12)`.
- One topic per pull request, with `Closes #12` in the description.
- Merge to `main` only through a pull request with a green "CI passed" check.
- Add user-visible changes to `CHANGELOG.md` under "Unreleased". The version
  only changes when a release is made, not with every pull request.

## New InvenTree versions

The workflow "New InvenTree release" looks once a day for a new stable version
and tests the plugin only if there is one. You can also start it by hand on the
Actions tab.
