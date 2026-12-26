# Sanjuro's plugin directory

The list of plugins that Sanjuro servers offer. `README.md` says how an entry, a release and the list work.

- `directory.py` uses only Python's standard library, 3.12 or later. Its tests: `python3 -m unittest discover tests`.
- Run the tests and `python3 directory.py check` before every push.
- Servers read `v1/index.json` as `sanjuro/plugin_host/directory.py` in Sanjuro does. A field can be added; a change that breaks that
  reader needs a new format, published beside the old one.

This repository is public. The rules in `.cursor/rules/` apply to all agents, not only Cursor: read every file there before
working on a change, and follow them in files, commit messages and pull requests. They're copies of Sanjuro's: change them
there, then here. The **Check** workflow fails when they differ.
