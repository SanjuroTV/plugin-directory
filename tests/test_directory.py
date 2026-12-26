import hashlib
import io
import json
import os
import sys
import tempfile
import unittest
import urllib.error
from contextlib import redirect_stdout
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import directory


def entry(**changes):
    return {
        "name": "example",
        "label": "Example",
        "description": "Does one thing.",
        "source": {"type": "github", "repo": "someone/sanjuro-example"},
        "api": [1],
        "license": "MIT",
        **changes,
    }


def asset(version="1.2.0", **changes):
    name = f"example-{version}.zip"
    url = f"https://github.com/someone/sanjuro-example/releases/download/v{version}/{name}"
    digest = "sha256:" + hashlib.sha256(version.encode()).hexdigest()
    return {"name": name, "digest": digest, "size": 1000, "browser_download_url": url, **changes}


def release(version="1.2.0", **changes):
    return {
        "tag_name": f"v{version}", "immutable": True, "assets": [asset(version)], "body": "Notes.",
        "published_at": "2026-12-20T08:00:00Z", **changes,
    }  # fmt: skip


class Files:
    """What reading each release's file finds: plugin API 1.0, unless `apis` or `wrong` says otherwise."""

    def __init__(self, apis=None, wrong=()):
        self.apis, self.wrong, self.read = apis or {}, wrong, []

    def __call__(self, url, sha256):
        version = url.rpartition("-")[2].removesuffix(".zip")
        self.read.append(version)
        if version in self.wrong:
            raise directory.Refused("doesn't pass")
        return {"name": "example", "version": version, "api": self.apis.get(version, "1.0")}


def versions(found):
    return [version["plugin"]["version"] for version in found]


class Entries(unittest.TestCase):
    def test_a_good_entry(self):
        full = entry(
            homepage="https://example.com/plugin",
            blocked=[{"versions": ["1.2.0"], "why": "It fails to start."}],
            notices=[{"versions": ["<1.3.0", ">=1.0,<1.2"], "text": "Update to 1.3.0."}],
        )
        self.assertEqual(directory.entry_problems(entry(), "example"), [])
        self.assertEqual(directory.entry_problems(full, "example"), [])

    def test_each_mistake_is_found(self):
        wrong = {
            "name": ["Example", "my-plugin", "1st", "", 3, "captions", "core", "other"],
            "label": ["", " Example", "two\nlines", "x" * 61, None],
            "description": ["", "x" * 301],
            "license": ["", None],
            "source": [
                "someone/example",
                {"type": "gitlab", "repo": "a/b"},
                {"type": "github", "repo": "a"},
                {"type": "github", "repo": "a/../b"},
                {"type": "github", "repo": "a/.."},
                {"type": "github", "repo": "https://github.com/a/b"},
                {"type": "github", "repo": None},
            ],
            "api": [1, [], [0], ["1"], [True]],
            "homepage": ["http://example.com", "javascript:alert(1)", "https://"],
            "blocked": [
                {},
                [{"versions": ["1.0"]}],
                [{"versions": [], "why": "x"}],
                [{"versions": ["latest"], "why": "x"}],
                [{"versions": ["1.0"], "why": ""}],
            ],
            "notices": [[{"versions": ["1.0"], "why": "x"}], [{"versions": ["~1.0"], "text": "x"}]],
            "surprise": [1],
        }
        for field, values in wrong.items():
            for value in values:
                with self.subTest(field=field, value=value):
                    self.assertTrue(directory.entry_problems(entry(**{field: value}), "example"))

    def test_a_missing_field(self):
        for field in directory.REQUIRED:
            with self.subTest(field=field):
                found = {key: value for key, value in entry().items() if key != field}
                self.assertEqual(directory.entry_problems(found, "example"), [f"`{field}` is missing"])


class Folder(unittest.TestCase):
    def load(self, files):
        with tempfile.TemporaryDirectory() as folder:
            for name, text in files.items():
                (Path(folder) / name).write_text(text, encoding="utf-8")
            return directory.load(Path(folder))

    def test_entries_are_read_and_indexed_by_name(self):
        files = {f"{name}.json": json.dumps(entry(name=name)) for name in ("second", "first")}
        entries, problems = self.load({**files, ".gitkeep": ""})
        self.assertEqual(problems, [])
        built = directory.index(entries, {"first": [], "second": []})
        self.assertEqual(built["format"], 1)
        self.assertEqual([plugin["name"] for plugin in built["plugins"]], ["first", "second"])

    def test_bad_files(self):
        for name, text in {"a.json": "{", "a.txt": "", "b.json": '{"name": "a", "name": "b"}', "c.json": "[]"}.items():
            with self.subTest(name=name):
                entries, problems = self.load({name: text})
                self.assertEqual(entries, [])
                self.assertTrue(problems)

    def test_this_directory(self):
        self.assertEqual(directory.load(directory.ROOT / "plugins")[1], [])


class Suggested(unittest.TestCase):
    def test_only_ours_that_are_listed(self):
        ours = entry(name="lookups", source={"type": "github", "repo": "SanjuroTV/plugin-lookups"})
        self.assertEqual(directory.entry_problems(ours, "lookups"), [])
        good = [{"name": "lookups", "ticked": True}]
        for value, fine in (
            ([], True),
            (good, True),
            (good * 2, False),
            ([{"name": "example", "ticked": True}], False),
            ([{"name": "gone", "ticked": True}], False),
            ([{"name": "lookups"}], False),
            ({}, False),
        ):
            with self.subTest(value=value), tempfile.TemporaryDirectory() as folder:
                path = Path(folder) / "suggested.json"
                path.write_text(json.dumps(value))
                found, problems = directory.load_suggested(path, [ours, entry()])
                self.assertEqual((found, not problems), (value if fine else [], fine))


class Releases(unittest.TestCase):
    def test_a_good_release(self):
        self.assertEqual(directory.release_problems(entry(), release()), [])

    def test_what_a_server_would_refuse(self):
        for changes in (
            {"tag_name": "1.2.0"},
            {"tag_name": "v1.2.0-beta"},
            {"immutable": False},
            {"assets": []},
            {"assets": [asset("1.1.0")]},
            {"assets": [asset(digest=None)]},
            {"assets": [asset(size=directory.MAX_PACKAGE + 1)]},
            {"assets": [asset(browser_download_url="https://github.com/other/name/releases/download/v1.2.0/example-1.2.0.zip")]},
        ):
            with self.subTest(changes=changes):
                self.assertTrue(directory.release_problems(entry(), release(**changes)))

    def test_ranges(self):
        for version, ranges, inside in (
            ("1.2.0", ["1.2"], True),
            ("1.10.0", ["<1.3.0"], False),
            ("1.2.9", ["<1.3.0"], True),
            ("1.3.0", [">=1.0.0,<1.3.0"], False),
            ("1.3.0", [">1.2", "0.1"], True),
            ("1.3.0", ["<=1.3"], True),
        ):
            with self.subTest(version=version, ranges=ranges):
                self.assertEqual(directory.covers(ranges, version), inside)

    def test_the_newest_for_each_plugin_api(self):
        files = Files({"2.1.0": "2.1", "2.0.0": "2.0"})
        releases = [release(v) for v in ("1.9.0", "2.0.0", "1.10.0", "2.1.0")] + [release("3.0.0", prerelease=True), release("4.0.0", draft=True)]
        found, problems = directory.newest(entry(api=[1, 2]), releases, read=files)
        self.assertEqual((versions(found), problems), (["2.1.0", "1.10.0"], []))
        self.assertEqual(files.read, ["2.1.0", "2.0.0", "1.10.0"])

    def test_one_read_before_isnt_read_again_but_its_notes_are_new(self):
        before, _problems = directory.newest(entry(), [release()], read=Files())
        files = Files()
        found, problems = directory.newest(entry(), [release(body="Better\r\nnotes.\x1b")], before, files)
        self.assertEqual((files.read, problems, found[0]["notes"]), ([], [], "Better\nnotes."))

    def test_the_one_before_stays_when_the_newest_is_bad_or_blocked(self):
        releases = [release("1.3.0"), release("1.2.0")]
        found, problems = directory.newest(entry(), releases, read=Files(wrong=["1.3.0"]))
        self.assertEqual((versions(found), len(problems)), (["1.2.0"], 1))
        blocked = entry(blocked=[{"versions": ["1.3.0"], "why": "x"}])
        found, problems = directory.newest(blocked, releases, read=Files())
        self.assertEqual((versions(found), problems), (["1.2.0"], []))

    def test_a_plugin_api_the_entry_doesnt_name(self):
        found, problems = directory.newest(entry(), [release("2.0.0"), release()], read=Files({"2.0.0": "2.0"}))
        self.assertEqual((versions(found), len(problems)), (["1.2.0"], 1))

    def test_only_so_many_are_read(self):
        many = [f"1.{n}.0" for n in range(40)]
        files = Files(wrong=many)
        directory.newest(entry(), [release(v) for v in many], read=files)
        self.assertEqual(len(files.read), directory.MAX_READ)

    def test_without_an_answer_from_github_the_versions_stay(self):
        before, _problems = directory.newest(entry(), [release()], read=Files())
        for error, stays in (
            (OSError("no route"), True),
            (urllib.error.HTTPError("", 503, "", {}, None), True),
            (urllib.error.HTTPError("", 403, "", {}, None), True),
            (urllib.error.HTTPError("", 404, "", {}, None), False),
        ):
            with self.subTest(error=error), mock.patch.object(directory, "releases_of", side_effect=error):
                found, problems = directory.look(entry(), before)
                self.assertEqual((found, len(problems)), (before if stays else [], 1))

    def test_a_file_that_isnt_what_github_says(self):
        with mock.patch.object(directory, "_get", return_value=b"other"), self.assertRaises(directory.Refused):
            directory.read_package("https://example.com/x.zip", "a" * 64)

    def test_the_list_only_changes_when_what_it_says_does(self):
        with mock.patch.object(directory, "releases_of", return_value=[release()]), mock.patch.object(directory, "read_package", Files()):
            first, _problems = directory.build([entry()], [], None)
        with mock.patch.object(directory, "releases_of", return_value=[release()]), mock.patch.object(directory, "read_package", side_effect=AssertionError):
            self.assertEqual(directory.build([entry()], [], first), (first, []))

    def test_a_warning_is_one_line(self):
        out = io.StringIO()
        with mock.patch.dict(os.environ, GITHUB_ACTIONS="true"), redirect_stdout(out):
            directory._warn(["a\n::error::b"])
        self.assertEqual(out.getvalue(), "::warning::a%0A::error::b\n")


if __name__ == "__main__":
    unittest.main()
