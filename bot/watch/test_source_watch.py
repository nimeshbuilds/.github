import json
import os
import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import source_watch


class SourceAcquisition(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.repo = Path(self.temp.name, "repo")
        self.repo.mkdir()
        self.git("init", "-q", "--template=")
        (self.repo / "desktop.ts").write_text("args.push('--dangerously-skip-permissions', 'PRIVATE_TEST_MARKER');\n")
        (self.repo / "README.md").write_text("Reference material.")
        (self.repo / "secret-link.ts").symlink_to("/unreadable/fixture")
        self.git("add", "desktop.ts", "README.md", "secret-link.ts")
        self.git("update-index", "--add", "--cacheinfo", "160000," + "a"*40 + ",submodule")
        self.sha = self.commit()

    def git(self, *args):
        return subprocess.check_output(
            ["git", "-c", "user.name=Fixture", "-c", "user.email=fixture@example.invalid",
             "-c", "core.hooksPath=/dev/null", *args],
            env=source_watch._environment(Path(self.temp.name)), cwd=self.repo
        ).decode().strip()

    def commit(self):
        self.git("commit", "-qm", "Synthetic source")
        return self.git("rev-parse", "HEAD")

    def inspect(self, sha=None):
        return source_watch.collect_source("nimeshbuilds/fixture", sha or self.sha, self.repo)

    def test_revision_pinned_without_checkout_and_without_source_in_output(self):
        (self.repo / "desktop.ts").write_text("Temporary unrelated working tree.")
        r = self.inspect()
        self.assertEqual(r["status"], "ok")
        self.assertEqual(r["counts"]["nonregular"], 2)
        self.assertEqual(r["counts"]["outside_rules"], 1)
        self.assertEqual(r["counts"]["files_inspected"], 1)
        self.assertEqual([s["rule"] for s in r["signals"]], ["agent.cli-bypass-argument"])
        self.assertNotIn("PRIVATE_TEST_MARKER", json.dumps(r))

    def test_large_first_party_platform_module_is_inspected(self):
        (self.repo / "platform.py").write_text("# synthetic platform module line\n" * 22000)
        self.git("add", "platform.py")
        r = self.inspect(self.commit())
        self.assertEqual(r["status"], "ok")
        self.assertEqual(r["counts"]["control_files_inspected"], 2)

    def test_oversized_binary_and_file_budget_are_explicit(self):
        (self.repo / "binary.ts").write_bytes(b"\0data")
        (self.repo / "heavy.py").write_text("x" * 200)
        self.git("add", "binary.ts", "heavy.py")
        sha = self.commit()
        with patch.object(source_watch, "MAX_BLOB", 90):
            r = self.inspect(sha)
        self.assertEqual(r["status"], "partial")
        self.assertEqual(r["counts"]["binary_or_non_utf8"], 1)
        self.assertEqual(r["counts"]["oversize"], 1)
        with patch.object(source_watch, "MAX_FILES", 1):
            self.assertEqual(self.inspect(sha)["counts"]["file_budget"], 2)
        with patch.object(source_watch, "MAX_TREE", 15):
            self.assertIn("tree_output_limit", self.inspect(sha)["reasons"])

    def test_requested_commit_must_exist_and_remote_inputs_are_constrained(self):
        self.assertEqual(self.inspect("b"*40)["status"], "unavailable")
        for repo, sha in [("other/org", self.sha), ("nimeshbuilds/..", self.sha),
                          ("nimeshbuilds/app/subdir", self.sha), ("nimeshbuilds/r", "main")]:
            with self.assertRaises(ValueError):
                source_watch.collect_source(repo, sha, self.repo)

    def test_missing_candidate_does_not_trigger_fetch(self):
        oid = self.git("rev-parse", self.sha + ":desktop.ts")
        (self.repo / ".git" / "objects" / oid[:2] / oid[2:]).unlink()
        r = self.inspect()
        self.assertEqual(r["status"], "partial")
        self.assertEqual(r["counts"]["missing_or_filtered"], 1)

    def test_docs_only_is_not_observed(self):
        self.git("rm", "-q", "desktop.ts")
        r = self.inspect(self.commit())
        self.assertEqual(r["status"], "not_observed")
        self.assertIn("no_candidate_files", r["reasons"])
        self.assertEqual(r["counts"]["files_inspected"], 0)

    def test_manifest_inventory_separate_from_source_rules(self):
        (self.repo / "package.json").write_text(json.dumps({
            "name": "fixture", "version": "1.0.0", "dependencies": {"synthetic-package": "1.2.3"}
        }))
        self.git("add", "package.json")
        r = self.inspect(self.commit())
        self.assertEqual(r["status"], "ok")
        self.assertEqual(r["counts"]["control_files_inspected"], 1)
        self.assertEqual(r["counts"]["manifest_files_inspected"], 1)
        self.assertTrue(any(c["name"] == "synthetic-package" for c in r["components"]))

    def test_git_environment_excludes_credentials_and_injected_config(self):
        with patch.dict(os.environ, {"GITHUB_TOKEN":"synthetic","SOC_MONITOR_TOKEN":"synthetic",
                                    "GIT_CONFIG_COUNT":"1","HTTPS_PROXY":"synthetic"}):
            env = source_watch._environment(self.repo)
        self.assertTrue(set(env).isdisjoint({"GITHUB_TOKEN","SOC_MONITOR_TOKEN","GIT_CONFIG_COUNT"}))
        self.assertEqual(env["HTTPS_PROXY"], "synthetic")
        self.assertEqual(env["GIT_NO_LAZY_FETCH"], "1")
        self.assertEqual(env["GIT_CONFIG_NOSYSTEM"], "1")
        self.assertEqual(env["GIT_CONFIG_GLOBAL"], os.devnull)
        self.assertIn("credential.helper=", source_watch.GIT_OPTIONS)


if __name__ == "__main__":
    unittest.main()
