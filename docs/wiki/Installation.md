# Installation

## What you need

* InvenTree 1.6 or newer. Its Docker image has the right Python version (3.12).
* InvenTree's background worker. It is part of the usual Docker setup. The creation of parts for a BOM waits until it runs.
* An administrator account in InvenTree.
* Access from the server to the distributors that you use: `api.mouser.com`, `api.digikey.com`, `wmsc.lcsc.com`, `api.element14.com` and `api.tme.eu`.

## Install

1. Open the **Admin Center** in InvenTree, then **Plugins**, and choose **Install Plugin**.
2. Enter the package name `inventree-smart-parts` and confirm.
3. Restart the server and the worker.
4. Find **SmartParts** in the list of plugins and turn it on.

To try changes that are not released yet, also enter this source URL: `git+https://github.com/0neShot/inventree-smart-parts.git`

## Allow what the plugin needs

InvenTree has a switch for each thing that plugins may do. Turn on these in the settings for plugins, then restart the server and the worker once more:

| Setting | Without it |
| :--- | :--- |
| Enable URL integration | the pages and the API of SmartParts are missing |
| Enable interface integration | the tabs on parts, assemblies and companies are missing, and scans are not noticed |
| Enable event integration | SmartParts does not learn from parts that you move to another category, does not complete new parts, and does not add new parts of direct suppliers |

## Check it

1. Open `https://<your-server>/plugin/smartparts/`. The [page of SmartParts](Configuration#the-page-of-smartparts) in InvenTree appears and says what is missing.
2. Enter the keys of your distributors, see [Configuration](Configuration). LCSC works without one.
3. Press **Test** for each distributor on the page of SmartParts.
4. [Import a part](Creating-Parts#one-part) that you know.

## Update

Install the plugin again in the same way, and restart the server and the worker. Settings, learned mappings and the activity log are kept.

Read the [changelog](https://github.com/0neShot/inventree-smart-parts/blob/main/CHANGELOG.md) first. If you used version 1.2.0 or older, also [look for values without a unit](Troubleshooting#values-from-version-120-or-older).
