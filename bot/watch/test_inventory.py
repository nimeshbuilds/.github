import json
import unittest
from unittest.mock import patch

import inventory


class InventoryTests(unittest.TestCase):
    def test_paths_and_bounded_parsing(self):
        for name in ("package-lock.json", "tools/pnpm-lock.yaml", "apps/requirements/base.txt",
                     "backend/requirements-test.txt", "pyproject.toml", "go.mod"):
            self.assertTrue(inventory.manifest_path(name), name)
        for name in ("/tmp/package.json", "../package.json", "fixtures/demo/go.mod",
                     "docs/demo/package.json", "upstream/go.mod", "src/settings.env"):
            self.assertFalse(inventory.manifest_path(name), name)
        info = inventory.collect_components({"bad/package.json": "{", "upstream/go.mod": "ignored"})
        self.assertEqual(info["coverage"]["files_unparsed"], ["bad/package.json"])
        self.assertEqual(info["components"], [])

    def test_node_v1_v3_aliases_and_source_filtering(self):
        newer = {"lockfileVersion": 3, "packages": {"": {}, "node_modules/demo": {"version": "1.2.3"},
                 "pkg/node_modules/arbitrary": {"name": "@real/tool", "version": "2.0.0"},
                 "node_modules/local": {"version": "1.2", "resolved": "file:private-directory"},
                 "node_modules/link": {"link": True}}}
        mgr = {"dependencies": {"short": "npm:@real/tool@^2.0.0", "local": "https://user:secret@host.invalid/repo"}}
        older = {"lockfileVersion": 1, "dependencies": {"a": {"version": "1", "dependencies": {"b": {"version": "2.3.4"}}}}}
        result = inventory.collect_components({"package-lock.json": json.dumps(newer), "package.json": json.dumps(mgr),
            "legacy/npm-shrinkwrap.json": json.dumps(older)})
        comps = result["components"]
        self.assertIn(("@real/tool","2.0.0"), [(v["name"],v["version"]) for v in comps])
        self.assertIn(("b","2.3.4"), [(v["name"],v["version"]) for v in comps])
        self.assertIn(("@real/tool",None), [(v["name"],v["version"]) for v in comps])
        self.assertNotIn("secret", json.dumps(comps))
        self.assertNotIn("private-directory", json.dumps(comps))

    def test_case_semantics_and_version_match_stays_candidate(self):
        files = {"pyproject.toml": '[project]\ndependencies=["Foo_Bar[cli]==3.0", "unpinned>=2"]\n',
                 "requirements.txt": "foo.bar==2.2 ; platform_system == 'Linux'\nhttps://index.invalid/a.whl\n",
                 "go.mod": "module own.test/app\nrequire (\n github.com/Example/Thing v1.2.3 // indirect\n)\n"}
        result = inventory.collect_components(files)
        records = [{"source": "github_reviewed", "id": "GHSA-aaaa-bbbb-cccc", "packages": [
            {"ecosystem":"pip","name":"foo-bar","affected_range":"< 1.0","fixed_version":"1.0"},
            {"ecosystem":"go","name":"github.com/example/thing","affected_range":"< v9.0"}]}]
        matches = inventory.match_advisories(result, records)
        self.assertEqual(len(matches), 2)
        self.assertTrue(all(m["name"] == "foo-bar" and m["status"] == "package_identity_candidate" for m in matches))
        self.assertEqual({m["version"] for m in matches}, {"3.0","2.2"})
        go = next(p for p in result["components"] if p["ecosystem"] == "go")
        self.assertEqual(go["name"],"github.com/Example/Thing")
        self.assertEqual(go["evidence"],"declared")
        self.assertNotIn("index.invalid", json.dumps(result))

    def test_pnpm_keys_and_unsupported_format(self):
        result = inventory.collect_components({"pnpm-lock.yaml":"lockfileVersion: '9.0'\npackages:\n  '@scope/pkg@2.4.6':\n    resolution: {}\n  abc@1.0: {}\n",
                                              "old/pnpm-lock.yaml": "lockfileVersion: '5.1'\n"})
        self.assertEqual([(c["name"],c["version"]) for c in result["components"]],[("@scope/pkg","2.4.6"),("abc","1.0")])
        self.assertEqual(result["coverage"]["files_unparsed"],["old/pnpm-lock.yaml"])

    def test_limit_is_explicit(self):
        with patch.object(inventory, "MAX_COMPONENTS", 1):
            result = inventory.collect_components({"package.json": '{"dependencies":{"a":"^1","b":"2.3.4"}}'})
        self.assertTrue(result["coverage"]["truncated"])
        self.assertEqual(len(result["components"]),1)


if __name__ == "__main__":
    unittest.main()
