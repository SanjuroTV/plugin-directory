# Sanjuro plugin directory

The list of plugins that Sanjuro servers will offer to install. It holds where each plugin is published, not its
code: a plugin lives in its author's own GitHub repository.

**Status: being built.** Sanjuro can't install plugins from this list yet, and we aren't taking plugins yet.

## Adding your plugin

Open a pull request that adds one file, `plugins/<name>.json`:

```json
{
  "name": "example",
  "label": "Example",
  "description": "What it does, in a sentence or two.",
  "source": {"type": "github", "repo": "owner/sanjuro-example"},
  "api": [1],
  "license": "MIT",
  "homepage": "https://github.com/owner/sanjuro-example"
}
```

| Field | What it is |
|---|---|
| `name` | The plugin's name in its manifest, and the file's name: lower-case letters, digits and `_`, starting with a letter. It can't be one that Sanjuro or another listed plugin uses. |
| `label` | The name people see, up to 60 characters. |
| `description` | What it does, as plain text on one line, up to 300 characters. |
| `source` | The GitHub repository it's published in. It must be public. |
| `api` | The versions of Sanjuro's plugin API it has releases for. |
| `license` | Its licence, such as `MIT`. |
| `homepage` | Optional: an `https` address to read more. |

We review a plugin once, when it's added: what it does, and whether it keeps to Sanjuro's rules for plugins. You
don't need a pull request for each new version. Being listed doesn't mean we've checked every release.

## Publishing a release

Servers get a plugin, and its updates, from the latest release in its GitHub repository:

- **Turn on immutable releases** in the repository's settings before the first one, so a version's files can't
  change once it's out. Servers will refuse a release that isn't immutable.
- **The tag** is `v` and the version: `v1.2.0`. Versions are one to three numbers with dots between them.
- **Attach one file**, `<name>-<version>.zip`, such as `example-1.2.0.zip`. Sanjuro will have a command that makes it.
- **The release notes** are what people see when they're offered the update.
- Drafts and pre-releases are ignored.

## Blocking a release, and notices

We can add these to a plugin's file:

```json
"blocked": [{"versions": ["1.2.0"], "why": "It fails to start."}],
"notices": [{"versions": ["<1.3.0"], "text": "1.3.0 fixes lookups of series with years in their titles."}]
```

Servers won't install or start a blocked version. A notice is shown beside the plugin. Each item in `versions` is
a version (`1.2.0`), or a range (`<1.3.0`, or `>=1.0.0,<1.3.0` when both must hold).

## Working on the list

Python 3.12 or later, and nothing else:

```
python3 directory.py check             # each file is valid
python3 directory.py check --releases  # also look at each plugin's latest release on GitHub
python3 directory.py build             # write dist/index.json, the file servers will read
python3 -m unittest discover tests
```

Not decided yet: where `index.json` is published.

## Licence

Apache License 2.0: see `LICENSE`. It covers this repository, not the plugins it lists, which have their own.
