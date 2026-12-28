# Sanjuro plugin directory

The list of plugins that Sanjuro servers offer to install. It holds where each plugin is published, not its
code: a plugin lives in its author's own GitHub repository.

**Status: being built.** Servers install and update plugins from the list, in **Library → Plugins → Browse**. We aren't taking
other people's plugins yet.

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
| `source` | The GitHub repository it's published in, spelled as GitHub does. It must be public. |
| `api` | The major versions of Sanjuro's plugin API it has releases for: `1` for a plugin that needs `1.2`. |
| `license` | Its licence, such as `MIT`. |
| `homepage` | Optional: an `https` address to read more. |

We review a plugin once, when it's added: what it does, and whether it keeps to Sanjuro's rules for plugins. You
don't need a pull request for each new version. Being listed doesn't mean we've checked every release.

## Publishing a release

The list has the newest version for each major version of the plugin API, from the releases in the plugin's GitHub
repository. A new release is in it within about an hour:

- **Turn on immutable releases** in the repository's settings before the first one, so a version's files can't
  change once it's out. A release that isn't immutable is left out.
- **The tag** is `v` and the version: `v1.2.0`. Versions are one to three numbers with dots between them.
- **Attach one file**, `<name>-<version>.zip`, such as `example-1.2.0.zip`. Sanjuro's
  `flask plugins pack` makes it; `SanjuroTV/plugin-sample` has a workflow that does this for each tag.
- **The release notes** are what people see when they're offered the update.
- Drafts and pre-releases are ignored.
- Each new file is read with Sanjuro's `flask plugins check`, without running it. A release with something wrong is left out,
  the one before it stays, and the **Publish** workflow's run says why.

## Blocking a release, and notices

We can add these to a plugin's file:

```json
"blocked": [{"versions": ["1.2.0"], "why": "It fails to start."}],
"notices": [{"versions": ["<1.3.0"], "text": "1.3.0 fixes lookups of series with years in their titles."}]
```

A blocked version is taken off the list, and the newest one that isn't blocked takes its place. Servers won't install or
start it. A notice is shown beside the plugin. Each item in `versions` is
a version (`1.2.0`), or a range (`<1.3.0`, or `>=1.0.0,<1.3.0` when both must hold).

## What new servers suggest

`suggested.json` names up to six of Sanjuro's own plugins, in order, that a new server offers while it's being set up:

```json
[{"name": "example", "ticked": true}]
```

## Working on the list

Python 3.12 or later. Looking at releases also needs Sanjuro installed (`pip install -e path/to/sanjuro`):

```
python3 directory.py check             # each file is valid
python3 directory.py check --releases  # also look at each plugin's releases on GitHub
python3 directory.py build             # write dist/v1/index.json, the file servers read
python3 -m unittest discover tests
```

The **Publish** workflow builds the list when this repository changes and every hour, and publishes it, when it's different, at
`https://sanjurotv.github.io/plugin-directory/v1/index.json`. To try a list of your own on a server, serve it at an `https`
address, or on the same machine, and set `SANJURO_PLUGIN_DIRECTORY` to that.

## Licence

Apache License 2.0: see `LICENSE`. It covers this repository, not the plugins it lists, which have their own.
