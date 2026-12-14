#!/usr/bin/env python3
"""Check the plugins listed in `plugins/`, and build them into the one file that servers read.

    python3 directory.py check             each file is valid
    python3 directory.py check --releases  also ask GitHub about each plugin's latest release
    python3 directory.py build             check, then write dist/index.json

Only Python's standard library, 3.12 or later. `--releases` uses GITHUB_TOKEN when it's set.
"""

import argparse
import json
import os
import re
import sys
import urllib.error
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parent
FORMAT = 1

# The plugins that come with Sanjuro, its sample, and the core's own prefix.
RESERVED = {"captions", "core", "lookups", "previews", "ratings", "sample", "skips"}

# A plugin's package is `sanjuro_<name>`, so its name must be good in a Python identifier.
NAME = re.compile(r"[a-z][a-z0-9_]{0,63}")
REPO = re.compile(r"[A-Za-z0-9](?:[A-Za-z0-9-]{0,38})/(?!\.{1,2}$)[A-Za-z0-9._-]{1,100}")
VERSION = re.compile(r"\d{1,9}(\.\d{1,9}){0,2}")
# "1.2.0", "<1.3.0" or ">=1.0.0,<1.3.0": all of the parts must hold.
RANGE = re.compile(r"(?:<=|>=|<|>)?\d{1,9}(?:\.\d{1,9}){0,2}(?:,(?:<=|>=|<|>)\d{1,9}(?:\.\d{1,9}){0,2})*")
DIGEST = re.compile(r"sha256:[0-9a-f]{64}")

REQUIRED = {"name", "label", "description", "source", "api", "license"}
OPTIONAL = {"homepage", "blocked", "notices"}


def _text(value, limit):
    return isinstance(value, str) and value == value.strip() and 0 < len(value) <= limit and value.isprintable()


def _about_versions(entry, field, text):
    """What's wrong with `blocked` or `notices`: [{"versions": [...], text: "..."}]."""
    items = entry.get(field, [])
    if not isinstance(items, list):
        return [f"`{field}` must be a list"]
    problems = []
    for number, item in enumerate(items, 1):
        where = f"`{field}` item {number}"
        if not isinstance(item, dict) or set(item) != {"versions", text}:
            problems.append(f"{where} must have exactly `versions` and `{text}`")
            continue
        versions = item["versions"]
        if not isinstance(versions, list) or not versions:
            problems.append(f"{where}: `versions` must be a list with at least one version")
        else:
            problems += [
                f"{where}: {version!r} isn't a version or a range, such as \"1.2.0\" or \"<1.3.0\""
                for version in versions
                if not isinstance(version, str) or not RANGE.fullmatch(version)
            ]
        if not _text(item[text], 500):
            problems.append(f"{where}: `{text}` must be one line of text, up to 500 characters")
    return problems


def entry_problems(entry, stem):
    """What's wrong with a plugin's entry, from the file `<stem>.json`."""
    if not isinstance(entry, dict):
        return ["must be a JSON object"]
    problems = [f"`{field}` is missing" for field in sorted(REQUIRED - set(entry))]
    problems += [f"`{field}` isn't a field" for field in sorted(set(entry) - REQUIRED - OPTIONAL)]

    if "name" in entry:
        name = entry["name"]
        if not isinstance(name, str) or not NAME.fullmatch(name):
            problems.append("`name` must be lower-case letters, digits and _, starting with a letter, up to 64")
        elif name != stem:
            problems.append(f"`name` is {name}, so the file must be {name}.json")
        elif name in RESERVED:
            problems.append(f"`name`: {name} is Sanjuro's own")
    for field, limit in (("label", 60), ("description", 300), ("license", 60)):
        if field in entry and not _text(entry[field], limit):
            problems.append(f"`{field}` must be one line of text, up to {limit} characters")
    if "source" in entry:
        source = entry["source"]
        if not isinstance(source, dict) or set(source) != {"type", "repo"} or source["type"] != "github":
            problems.append('`source` must be {"type": "github", "repo": "owner/name"}')
        elif not isinstance(source["repo"], str) or not REPO.fullmatch(source["repo"]):
            problems.append("`source`: `repo` must be a GitHub repository, as owner/name")
    if "api" in entry:
        api = entry["api"]
        if not isinstance(api, list) or not api or any(type(number) is not int or number < 1 for number in api):
            problems.append("`api` must be a list of plugin API versions, such as [1]")
    if "homepage" in entry and not (
        _text(entry["homepage"], 200) and re.fullmatch(r"https://[^\s/]+\.[^\s/]+(/\S*)?", entry["homepage"])
    ):
        problems.append("`homepage` must be an https address")
    return problems + _about_versions(entry, "blocked", "why") + _about_versions(entry, "notices", "text")


def _no_repeats(pairs):
    found = dict(pairs)
    if len(found) != len(pairs):
        raise ValueError("a field is there twice")
    return found


def load(folder):
    """The entries in a folder, by name, and what's wrong: `([entry], ["file: problem"])`."""
    entries, problems = [], []
    for path in sorted(folder.iterdir()):
        if path.name.startswith("."):
            continue
        if path.suffix != ".json" or not path.is_file():
            problems.append(f"{path.name}: only <name>.json files go here")
            continue
        try:
            entry = json.loads(path.read_text(encoding="utf-8"), object_pairs_hook=_no_repeats)
        except ValueError as error:
            problems.append(f"{path.name}: can't be read as JSON: {error}")
            continue
        found = entry_problems(entry, path.stem)
        problems += [f"{path.name}: {problem}" for problem in found]
        if not found:
            entries.append(entry)
    return entries, problems


def release_problems(name, release):
    """What would make a server refuse a release (GitHub's answer for the latest one)."""
    tag = release.get("tag_name") or ""
    if not tag.startswith("v") or not VERSION.fullmatch(tag[1:]):
        return [f"the latest release's tag is {tag!r}; it must be v and the version, such as v1.2.0"]
    problems = []
    if release.get("immutable") is not True:
        problems.append(f"{tag} isn't immutable: turn on immutable releases in the repository, then release again")
    wanted = f"{name}-{tag[1:]}.zip"
    asset = next((asset for asset in release.get("assets", []) if asset.get("name") == wanted), None)
    if asset is None:
        problems.append(f"{tag} has no attached file named {wanted}")
    elif not DIGEST.fullmatch(asset.get("digest") or ""):
        problems.append(f"GitHub gives no sha256 for {wanted}")
    return problems


def latest_release(repo):
    headers = {"Accept": "application/vnd.github+json", "User-Agent": "sanjuro-plugin-directory"}
    if token := os.environ.get("GITHUB_TOKEN"):
        headers["Authorization"] = f"Bearer {token}"
    request = urllib.request.Request(f"https://api.github.com/repos/{repo}/releases/latest", headers=headers)
    with urllib.request.urlopen(request, timeout=30) as response:
        return json.load(response)


def check_releases(entries):
    problems = []
    for entry in entries:
        repo = entry["source"]["repo"]
        try:
            found = release_problems(entry["name"], latest_release(repo))
        except urllib.error.HTTPError as error:
            found = [f"{repo} isn't public or has no release" if error.code == 404 else f"GitHub answered {error.code}"]
        except (OSError, ValueError) as error:
            found = [f"couldn't ask GitHub: {error}"]
        problems += [f"{entry['name']}.json: {problem}" for problem in found]
    return problems


def index(entries):
    """What servers read. Publishing will add to it (see README)."""
    return {"format": FORMAT, "plugins": sorted(entries, key=lambda entry: entry["name"])}


def main(arguments=None):
    parser = argparse.ArgumentParser(description="Check and build the plugin directory.")
    commands = parser.add_subparsers(dest="command", required=True)
    check = commands.add_parser("check", help="check each plugin's file")
    check.add_argument("--releases", action="store_true", help="also check each plugin's latest release on GitHub")
    commands.add_parser("build", help="check, then write dist/index.json")
    options = parser.parse_args(arguments)

    entries, problems = load(ROOT / "plugins")
    if options.command == "check" and options.releases:
        problems += check_releases(entries)
    if problems:
        print("\n".join(problems), file=sys.stderr)
        return 1
    if options.command == "build":
        out = ROOT / "dist" / "index.json"
        out.parent.mkdir(exist_ok=True)
        out.write_text(json.dumps(index(entries), indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
        print(f"Wrote {out.relative_to(ROOT)}, plugins: {len(entries)}")
    else:
        print(f"All valid, plugins: {len(entries)}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
