#!/usr/bin/env bash
# Runs inside the InvenTree image, see the "test" service in compose.yml.
set -euo pipefail

mkdir -p /tmp/build /tmp/tests /home/inventree/data/{static,media,backup}
cp -r /smartparts/{setup.py,MANIFEST.in,README.md,inventree_smart_parts} /tmp/build/
cp -r /smartparts/tests /tmp/tests/smartparts_tests

pip install --quiet --no-deps --no-build-isolation --root-user-action=ignore /tmp/build
# For the tests of the MCP tools. SmartParts itself works without it.
pip install --quiet --root-user-action=ignore inventree-mcp==0.5.0

cd /home/inventree/src/backend/InvenTree

# InvenTree's own test runner needs a package that its image does not contain.
PYTHONPATH=/tmp/tests exec python manage.py test \
    --testrunner=django.test.runner.DiscoverRunner --keepdb "$@"
