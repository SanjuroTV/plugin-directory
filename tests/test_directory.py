import json
import sys
import tempfile
import unittest
from pathlib import Path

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


def release(**changes):
    asset = {"name": "example-1.2.0.zip", "digest": "sha256:" + "a" * 64}
    return {"tag_name": "v1.2.0", "immutable": True, "assets": [asset], **changes}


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
            "name": ["Example", "my-plugin", "1st", "", 3, "captions", "other"],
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
        built = directory.index(entries)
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


class Releases(unittest.TestCase):
    def test_a_good_release(self):
        self.assertEqual(directory.release_problems("example", release()), [])

    def test_what_a_server_would_refuse(self):
        for changes in (
            {"tag_name": "1.2.0"},
            {"tag_name": "v1.2.0-beta"},
            {"immutable": False},
            {"assets": []},
            {"assets": [{"name": "example-1.1.0.zip", "digest": "sha256:" + "a" * 64}]},
            {"assets": [{"name": "example-1.2.0.zip", "digest": None}]},
        ):
            with self.subTest(changes=changes):
                self.assertTrue(directory.release_problems("example", release(**changes)))


if __name__ == "__main__":
    unittest.main()
