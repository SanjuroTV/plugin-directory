#!/usr/bin/env python3
"""Check the plugins listed in `plugins/`, and build them, with their newest versions, into the one file that servers read.

    python3 directory.py check                    each file is valid
    python3 directory.py check --releases [NAME]  also look at the releases of these plugins (all, without a name)
    python3 directory.py build [--previous URL]   check, then write dist/v1/index.json

Only Python's standard library, 3.12 or later. Looking at a release that isn't in the previous list also needs Sanjuro
installed: its `flask plugins check` reads the release's file, without running it. GITHUB_TOKEN is used when it's set.

A plugin's trouble never stops the others, or takes away a version that's already listed: `build` warns, and lists the
newest version that's good.
"""

import argparse
import hashlib
import json
import os
import re
import subprocess
import sys
import tempfile
import urllib.error
import urllib.request
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent
FORMAT = 1

OUT = ROOT / "dist" / "v1" / "index.json"
# Servers take no larger list, nor a larger file of a plugin's.
MAX_INDEX = 5 * 1024 * 1024
MAX_PACKAGE = 50 * 1024 * 1024
MAX_NOTES = 4000
# How many new files of one plugin a build reads: the rest wait for the next.
MAX_READ = 10
MAX_SUGGESTED = 6

# Sanjuro's own plugins have these names; nobody can have the core's prefix.
OWNER = "SanjuroTV"
OURS = {"captions", "lookups", "previews", "ratings", "sample", "skips", "touchups"}
NEVER = {"core"}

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


def _is_ours(entry):
    source = entry.get("source")
    repo = source.get("repo") if isinstance(source, dict) else None
    return isinstance(repo, str) and repo.partition("/")[0] == OWNER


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
        elif name in NEVER or (name in OURS and not _is_ours(entry)):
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


def load_suggested(path, entries):
    """The plugins a new server suggests, in order, and what's wrong: `([{"name", "ticked"}], [problem])`."""
    try:
        found = json.loads(path.read_text(encoding="utf-8"), object_pairs_hook=_no_repeats)
    except (OSError, ValueError) as error:
        return [], [f"{path.name}: can't be read as JSON: {error}"]
    if not isinstance(found, list) or len(found) > MAX_SUGGESTED:
        return [], [f"{path.name}: must be a list of up to {MAX_SUGGESTED}"]
    ours, seen, problems = {entry["name"] for entry in entries if _is_ours(entry)}, set(), []
    for item in found:
        if not isinstance(item, dict) or set(item) != {"name", "ticked"} or type(item["ticked"]) is not bool:
            problems.append(f'{path.name}: each must be {{"name": "example", "ticked": true}}')
        elif not isinstance(item["name"], str) or item["name"] not in ours:
            problems.append(f"{path.name}: {item['name']!r} isn't one of Sanjuro's own plugins in the list")
        elif item["name"] in seen:
            problems.append(f"{path.name}: {item['name']} is there twice")
        else:
            seen.add(item["name"])
    return [] if problems else found, problems


# --- Releases -----------------------------------------------------------------------------------------------------


class Refused(Exception):
    """What's wrong with a release's file."""


def number_of(version):
    """A version to compare by: 1.2 is 1.2.0."""
    parts = [int(part) for part in version.split(".")]
    return (*parts, *[0] * (3 - len(parts)))


def covers(ranges, version):
    """Whether a version is in one of the `versions` of an entry's `blocked` or `notices`."""
    number = number_of(version)
    compare = {
        "": lambda other: number == other,
        "<": lambda other: number < other,
        "<=": lambda other: number <= other,
        ">": lambda other: number > other,
        ">=": lambda other: number >= other,
    }

    def holds(part):
        sign = re.match(r"[<>]?=?", part).group()
        return compare[sign](number_of(part[len(sign) :]))

    return any(all(holds(part) for part in item.split(",")) for item in ranges)


def is_blocked(entry, version):
    return any(covers(item["versions"], version) for item in entry.get("blocked", []))


def release_problems(entry, release):
    """What would make a server refuse a release, as GitHub describes it; its file isn't read yet."""
    tag, name, repo = release.get("tag_name") or "", entry["name"], entry["source"]["repo"]
    if not tag.startswith("v") or not VERSION.fullmatch(tag[1:]):
        return [f"the release {tag!r}: its tag must be v and the version, such as v1.2.0"]
    problems = []
    if release.get("immutable") is not True:
        problems.append(f"{tag} isn't immutable: turn on immutable releases in the repository, then release again")
    asset = _asset(name, release)
    if asset is None:
        problems.append(f"{tag} has no attached file named {name}-{tag[1:]}.zip")
        return problems
    if not DIGEST.fullmatch(asset.get("digest") or ""):
        problems.append(f"GitHub gives no sha256 for {asset['name']}")
    if not 0 < (asset.get("size") or 0) <= MAX_PACKAGE:
        problems.append(f"{asset['name']} is empty, or over {MAX_PACKAGE // 1024 // 1024} MB")
    # GitHub follows a renamed repository; whoever takes its old name must not get its place here.
    if (asset.get("browser_download_url") or "") != f"https://github.com/{repo}/releases/download/{tag}/{asset['name']}":
        problems.append(f"{asset['name']} isn't at {repo}: `source` must be the repository's name now, in the same case")
    return problems


def _asset(name, release):
    wanted = f"{name}-{release['tag_name'][1:]}.zip"
    return next((asset for asset in release.get("assets", []) if asset.get("name") == wanted), None)


def _get(url, limit, headers=None):
    request = urllib.request.Request(url, headers={"User-Agent": "sanjuro-plugin-directory", **(headers or {})})
    with urllib.request.urlopen(request, timeout=30) as response:
        body = response.read(limit + 1)
    if len(body) > limit:
        raise ValueError(f"{url} is too large")
    return body


def releases_of(repo):
    headers = {"Accept": "application/vnd.github+json"}
    if token := os.environ.get("GITHUB_TOKEN"):
        headers["Authorization"] = f"Bearer {token}"
    return json.loads(_get(f"https://api.github.com/repos/{repo}/releases?per_page=100", 50 * 1024 * 1024, headers))


def read_package(url, sha256):
    """What the plugin.json in a release's file says, once Sanjuro has checked the file. None of its code is run."""
    body = _get(url, MAX_PACKAGE)
    if hashlib.sha256(body).hexdigest() != sha256:
        raise Refused("isn't the file GitHub gives the sha256 of")
    with tempfile.TemporaryDirectory() as folder:
        path = Path(folder) / "plugin.zip"
        path.write_bytes(body)
        env = {key: value for key, value in os.environ.items() if key != "GITHUB_TOKEN"}
        env.update(SANJURO_DATA_DIR=f"{folder}/data", SANJURO_SECRET_KEY="not-a-server")
        done = subprocess.run(
            ["flask", "--app", "sanjuro", "plugins", "check", str(path)],
            env=env, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, timeout=300, check=False,
        )  # fmt: skip
        if done.returncode:
            raise Refused(f"doesn't pass Sanjuro's check: {done.stdout.strip()[-1500:]}")
        # The check has read it, within its limits.
        with zipfile.ZipFile(path) as archive:
            return json.loads(archive.read("plugin.json"))


def _notes(release):
    text = (release.get("body") or "").replace("\r\n", "\n")
    text = "".join(c for c in text if c in "\n\t" or c.isprintable()).strip()
    return text if len(text) <= MAX_NOTES else text[:MAX_NOTES].rstrip() + "…"


def newest(entry, releases, before=(), read=None):
    """The newest good version for each of the entry's plugin APIs, newest first, and what's wrong with newer ones:
    `([version], [problem])`. `before`: its versions in the previous list, whose files aren't read again."""
    known = {(version["url"], version["sha256"]): version["plugin"] for version in before}
    wanted, found, problems, numbered, reads = set(entry["api"]), [], [], [], 0
    for release in releases:
        if release.get("draft") or release.get("prerelease"):
            continue
        tag = release.get("tag_name") or ""
        if tag.startswith("v") and VERSION.fullmatch(tag[1:]):
            numbered.append((number_of(tag[1:]), release))
        else:
            problems += release_problems(entry, release)
    for _number, release in sorted(numbered, key=lambda pair: pair[0], reverse=True):
        if not wanted:
            break
        tag = release["tag_name"]
        if is_blocked(entry, tag[1:]):
            continue
        if wrong := release_problems(entry, release):
            problems += wrong
            continue
        asset = _asset(entry["name"], release)
        url, sha256 = asset["browser_download_url"], asset["digest"].removeprefix("sha256:")
        plugin = known.get((url, sha256))
        if plugin is None:
            if reads == MAX_READ:
                continue
            reads += 1
            try:
                plugin = (read or read_package)(url, sha256)
                if (plugin["name"], plugin["version"]) != (entry["name"], tag[1:]):
                    raise Refused(f"is {plugin['name']} {plugin['version']} inside")
            except (Refused, OSError, ValueError, subprocess.TimeoutExpired) as error:
                problems.append(f"{asset['name']} {error}")
                continue
        major = int(plugin["api"].partition(".")[0])
        if major not in entry["api"]:
            problems.append(f"{tag} is for plugin API {plugin['api']}, and `api` doesn't have {major}")
        if major not in wanted:
            continue
        wanted.remove(major)
        found.append({
            "url": url, "sha256": sha256, "size": asset["size"], "released": release["published_at"],
            "notes": _notes(release), "plugin": plugin,
        })  # fmt: skip
    problems += [f"no release for plugin API {major}" for major in sorted(wanted)]
    return found, problems


def look(entry, before=()):
    """`newest`, asking GitHub. When it doesn't answer, the versions from before stay."""
    repo = entry["source"]["repo"]
    try:
        return newest(entry, releases_of(repo), before)
    except urllib.error.HTTPError as error:
        if error.code in (404, 451):
            return [], [f"{repo} isn't public"]
        problem = f"GitHub answered {error.code}"
    except (OSError, ValueError) as error:
        problem = f"couldn't ask GitHub: {error}"
    return [version for version in before if not is_blocked(entry, version["plugin"]["version"])], [problem]


# --- The list -----------------------------------------------------------------------------------------------------


def previous(where):
    """The bytes of the list that's published now, or None when there's none yet. Any other trouble stops the build: without
    it, a version could be lost."""
    try:
        return _get(where, MAX_INDEX)
    except urllib.error.HTTPError as error:
        if error.code == 404:
            return None
        raise


def index(entries, versions, suggested=()):
    """What servers read. It doesn't say when it was built, so it only changes when what it says does."""
    plugins = [
        {**{key: value for key, value in entry.items() if key != "api"}, "versions": versions[entry["name"]]}
        for entry in sorted(entries, key=lambda entry: entry["name"])
    ]
    return {"format": FORMAT, "plugins": plugins, "suggested": list(suggested)}


def build(entries, suggested, published):
    """`(the list's bytes, [problem])`."""
    before = {plugin["name"]: plugin["versions"] for plugin in json.loads(published)["plugins"]} if published else {}
    versions, problems = {}, []
    for entry in entries:
        name = entry["name"]
        versions[name], wrong = look(entry, before.get(name, ()))
        problems += [f"{name}: {problem}" for problem in wrong]
    body = (json.dumps(index(entries, versions, suggested), indent=1, ensure_ascii=False) + "\n").encode()
    if len(body) > MAX_INDEX:
        raise SystemExit("The list is larger than servers take.")
    return body, problems


def _warn(problems):
    for problem in problems:
        if os.environ.get("GITHUB_ACTIONS"):
            # One line, so nothing in it can be taken for another of the workflow's commands.
            print("::warning::" + problem.replace("%", "%25").replace("\r", "%0D").replace("\n", "%0A"))
        else:
            print(problem, file=sys.stderr)


def main(arguments=None):
    parser = argparse.ArgumentParser(description="Check and build the plugin directory.")
    commands = parser.add_subparsers(dest="command", required=True)
    check = commands.add_parser("check", help="check each plugin's file")
    check.add_argument("--releases", nargs="*", metavar="NAME", help="also look at these plugins' releases (all, without a name)")
    built = commands.add_parser("build", help="check, then write dist/v1/index.json")
    built.add_argument("--previous", metavar="URL", help="the list that's published now")
    options = parser.parse_args(arguments)

    entries, problems = load(ROOT / "plugins")
    suggested, wrong = load_suggested(ROOT / "suggested.json", entries)
    problems += wrong
    if options.command == "check" and options.releases is not None:
        for entry in entries:
            if not options.releases or entry["name"] in options.releases:
                problems += [f"{entry['name']}.json: {problem}" for problem in look(entry)[1]]
    if problems:
        print("\n".join(problems), file=sys.stderr)
        return 1
    if options.command == "check":
        print(f"All valid, plugins: {len(entries)}")
        return 0

    published = previous(options.previous) if options.previous else None
    body, warnings = build(entries, suggested, published)
    _warn(warnings)
    OUT.parent.mkdir(parents=True, exist_ok=True)
    OUT.write_bytes(body)
    changed = "false" if body == published else "true"
    if output := os.environ.get("GITHUB_OUTPUT"):
        with open(output, "a", encoding="utf-8") as file:
            file.write(f"changed={changed}\n")
    print(f"Wrote {OUT.relative_to(ROOT)}, plugins: {len(entries)}, changed: {changed}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
