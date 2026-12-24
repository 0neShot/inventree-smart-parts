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
- Describe a user-visible change in a new file in `changelog.d/`, not in
  `CHANGELOG.md`. The version only changes when a release is made, not with every
  pull request.

### Changelog entries

Each entry has its own file, so that pull requests do not conflict. Its name is the
issue and the kind of change: `12.added.md`, `12.changed.md` or `12.fixed.md`. A second
one of the same kind is `12.fixed.1.md`. Write what is different for the user, in one
paragraph, without a list mark and without the issue number:

```
The quantity on DigiKey labels is read.
```

`make changelog` shows the result. `make lint` finds a wrong file name.

## Release

1. Change the version in `setup.py` and in `inventree_smart_parts/core.py`.
2. Run `.venv-dev/bin/towncrier build --version 1.3.0`. It writes the entries to
   `CHANGELOG.md` and deletes their files.
3. For the first release after 1.2.0 only: move the entries under "Unreleased", which
   are older than `changelog.d/`, to the new version and delete that heading.
4. After the merge, push the tag `v1.3.0`. This creates the release on GitHub.
5. Start the workflow "Publish to PyPI" by hand with this tag. A release that a
   workflow creates does not start it.

## Wiki

The pages are in `docs/wiki/`, so that a pull request can change them together with
the code. They describe `main`, therefore copy them to the wiki with a release:

```bash
git clone https://github.com/0neShot/inventree-smart-parts.wiki.git
rm inventree-smart-parts.wiki/*.md
cp docs/wiki/*.md inventree-smart-parts.wiki/
```

Then commit and push there. Links between pages have no `.md`, as the wiki needs it.

## New InvenTree versions

The workflow "New InvenTree release" looks once a day for a new stable version
and tests the plugin only if there is one. You can also start it by hand on the
Actions tab.
