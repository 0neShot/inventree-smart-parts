# Language Models

With the plugin [inventree-mcp](https://github.com/inventree/inventree-mcp), a language model such as Claude can look up parts, import a BOM or check your data through SmartParts.

## Set up

1. Install `inventree-mcp` like any other plugin, turn it on and restart the server. SmartParts adds its tools by itself.
2. Its setting **Read Only** is on by default. The model can then only search and check. Turn it off if it may also create something.
3. Create an API token for each user, and connect your client to `https://<your-server>/plugin/inventree-mcp/mcp/`. The README of inventree-mcp describes how.

## What you can ask

* "Which parts of the board X can we not order yet?"
* "Import the part LM358 from TI and book 10 of them on shelf A3."
* "Check the part 142. Is something missing?"
* "Here is the BOM of our new board. Create the missing parts."
* "Look for values without a unit from the old version, and show me the list."

## What it cannot do

* It has the roles of the user whose token it uses, and nothing more.
* It cannot create a part without looking it up first. If the category is not certain, one has to be chosen.
* It never writes a line of a BOM that is in doubt, but names it.

Each call is in Recent Activity with the user and "MCP". The [README](https://github.com/0neShot/inventree-smart-parts#readme) lists all tools.
