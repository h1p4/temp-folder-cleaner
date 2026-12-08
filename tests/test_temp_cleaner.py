import contextlib
import io
import json
import os
import sys
import tempfile
import time
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import temp_cleaner as tc  # noqa: E402

DAY = tc.SECONDS_PER_DAY


class CleanerTestCase(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.root = Path(self._tmp.name)
        self.now = time.time()

    def tearDown(self):
        self._tmp.cleanup()

    def make(self, rel, age_days=0, size=10):
        path = self.root / rel
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(b"x" * size)
        mtime = self.now - age_days * DAY
        os.utime(path, (mtime, mtime))
        return path

    def run_cli(self, *argv):
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            code = tc.main([str(a) for a in argv])
        return code, out.getvalue(), err.getvalue()


class RuleTests(unittest.TestCase):
    def test_age_pattern_and_size(self):
        now = 1_000_000.0
        rule = tc.Rule("*.tmp", older_than_days=2, min_size_bytes=100)
        self.assertTrue(rule.matches("a.tmp", 200, now - 3 * DAY, now))
        self.assertFalse(rule.matches("a.log", 200, now - 3 * DAY, now))
        self.assertFalse(rule.matches("a.tmp", 50, now - 3 * DAY, now))
        self.assertFalse(rule.matches("a.tmp", 200, now - 1 * DAY, now))

    def test_pattern_matches_relative_path(self):
        rule = tc.Rule("cache/*", 0, 0)
        self.assertTrue(rule.matches("cache/x.bin", 1, 0, 0))

    def test_from_dict_validation(self):
        r = tc.Rule.from_dict({"pattern": "*.log", "older_than_days": 3, "min_size_kb": 1})
        self.assertEqual(r.min_size_bytes, 1024)
        for bad in ({"older_than_days": -1}, {"pattern": ""}, {"foo": 1}, {"min_size_kb": "x"}):
            with self.assertRaises(ValueError):
                tc.Rule.from_dict(bad)


class CleanTests(CleanerTestCase):
    def config(self, **kw):
        rules = kw.pop("rules", [tc.Rule("*", 7, 0)])
        return tc.Config(rules=rules, **kw)

    def test_dry_run_does_not_delete(self):
        old = self.make("old.tmp", age_days=10)
        report = tc.clean(self.root, self.config(), apply=False, now=self.now)
        self.assertEqual([c.path for c in report.deleted], [old])
        self.assertTrue(old.exists())

    def test_apply_deletes_only_old_files(self):
        old = self.make("old.tmp", age_days=10)
        new = self.make("new.tmp", age_days=1)
        report = tc.clean(self.root, self.config(), apply=True, now=self.now)
        self.assertFalse(old.exists())
        self.assertTrue(new.exists())
        self.assertEqual(report.total_bytes, 10)

    def test_exclude_file_and_directory(self):
        self.make("keep.tmp", age_days=10)
        self.make("important/data.bin", age_days=10)
        gone = self.make("sub/old.bin", age_days=10)
        cfg = self.config(exclude=["keep.tmp", "important"])
        report = tc.clean(self.root, cfg, apply=True, now=self.now)
        self.assertEqual([c.path for c in report.deleted], [gone])
        self.assertTrue((self.root / "keep.tmp").exists())
        self.assertTrue((self.root / "important/data.bin").exists())

    def test_remove_empty_dirs(self):
        self.make("a/b/old.tmp", age_days=10)
        self.make("c/new.tmp", age_days=0)
        cfg = self.config(remove_empty_dirs=True)
        report = tc.clean(self.root, cfg, apply=True, now=self.now)
        self.assertFalse((self.root / "a").exists())
        self.assertTrue((self.root / "c").exists())
        self.assertEqual(len(report.removed_dirs), 2)

    def test_remove_empty_dirs_dry_run_keeps_everything(self):
        self.make("a/old.tmp", age_days=10)
        report = tc.clean(self.root, self.config(remove_empty_dirs=True), apply=False, now=self.now)
        self.assertEqual(report.removed_dirs, [self.root / "a"])
        self.assertTrue((self.root / "a/old.tmp").exists())

    def test_multiple_rules(self):
        log = self.make("app.log", age_days=40)
        self.make("recent.log", age_days=5)
        tmp = self.make("x.tmp", age_days=2)
        cfg = self.config(rules=[tc.Rule("*.log", 30, 0), tc.Rule("*.tmp", 1, 0)])
        report = tc.clean(self.root, cfg, apply=False, now=self.now)
        self.assertEqual(sorted(c.path for c in report.deleted), sorted([log, tmp]))

    def test_invalid_folder(self):
        with self.assertRaises(ValueError):
            tc.clean(self.root / "missing", self.config())


class ConfigFileTests(CleanerTestCase):
    def test_load_valid(self):
        cfg_path = self.root / "rules.json"
        cfg_path.write_text(json.dumps({
            "rules": [{"pattern": "*.tmp", "older_than_days": 1}],
            "exclude": ["keep/*"],
            "remove_empty_dirs": True,
        }), encoding="utf-8")
        cfg = tc.load_config(cfg_path)
        self.assertEqual(cfg.rules[0].pattern, "*.tmp")
        self.assertEqual(cfg.exclude, ["keep/*"])
        self.assertTrue(cfg.remove_empty_dirs)

    def test_load_invalid(self):
        cfg_path = self.root / "rules.json"
        for content in ("{not json", "[]", '{"rules": []}', '{"rules": [{}], "exclude": "x"}'):
            cfg_path.write_text(content, encoding="utf-8")
            with self.assertRaises(ValueError):
                tc.load_config(cfg_path)
        with self.assertRaises(ValueError):
            tc.load_config(self.root / "missing.json")


class CliTests(CleanerTestCase):
    def setUp(self):
        super().setUp()
        self.target = self.root / "target"
        self.target.mkdir()

    def test_cli_dry_run_then_apply(self):
        old = self.make("target/old.tmp", age_days=10)
        code, out, _ = self.run_cli(self.target, "-p", "*.tmp")
        self.assertEqual(code, 0)
        self.assertIn("SIMULACRO", out)
        self.assertTrue(old.exists())
        code, out, _ = self.run_cli(self.target, "-p", "*.tmp", "--apply")
        self.assertEqual(code, 0)
        self.assertIn("Borrado", out)
        self.assertFalse(old.exists())

    def test_cli_with_config(self):
        self.make("target/a.log", age_days=3)
        cfg = self.root / "rules.json"
        cfg.write_text(json.dumps({"rules": [{"pattern": "*.log", "older_than_days": 2}]}),
                       encoding="utf-8")
        code, out, _ = self.run_cli(self.target, "-c", cfg, "--apply", "-q")
        self.assertEqual(code, 0)
        self.assertIn("1 archivo(s)", out)
        self.assertFalse((self.target / "a.log").exists())

    def test_cli_errors(self):
        code, _, err = self.run_cli(self.root / "nope")
        self.assertEqual(code, 2)
        self.assertIn("error", err)
        code, _, err = self.run_cli(self.target, "-d", "-1")
        self.assertEqual(code, 2)

    def test_human_size(self):
        self.assertEqual(tc.human_size(500), "500 B")
        self.assertEqual(tc.human_size(2048), "2.0 KB")
        self.assertEqual(tc.human_size(5 * 1024 ** 3), "5.0 GB")


if __name__ == "__main__":
    unittest.main()
