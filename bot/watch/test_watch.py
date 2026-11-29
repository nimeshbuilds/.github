import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

import watch


class WatchTests(unittest.TestCase):
    def test_only_active_owned_public_repositories(self):
        def record(name, owner="nimeshbuilds", archived=False, private=False):
            return {"name": name, "owner": {"login": owner}, "default_branch": "main",
                    "visibility": "private" if private else "public", "private": private, "archived": archived}
        samples = [record("normal"), record("old", archived=True), record("external", owner="elsewhere"), record("private", private=True)]
        self.assertEqual(watch.list_repos(lambda _: samples), [("normal", "main")])

    def test_public_heartbeat_never_contains_case_data(self):
        protected = {"status": "ok", "signals": ["SYNTHETIC_PRIVATE"], "counts": {"high": 8}}
        report = {"collected_utc": "2026-01-01T00:00:00+00:00", "inventory": "ok",
                  "repositories": [{"repository":"SYNTHETIC_PRIVATE","actions":protected,"source":protected,
                                    "dependabot":protected,"dependabot_prs":protected}],
                  "intelligence":{"feeds":{"github_reviewed":{"status":"ok","signals":["SYNTHETIC_PRIVATE"]}}}}
        body = json.dumps(watch.coverage(report))
        self.assertNotIn("SYNTHETIC_PRIVATE", body)
        self.assertNotIn('"high"', body)

    def test_separate_observations_with_missing_head(self):
        def denied(_):
            raise PermissionError("fixture")
        row = watch.scan_repo(("demo", "main"), denied, lambda *_: self.fail("no verified revision"))
        self.assertEqual(row["source"]["status"], "unavailable")
        self.assertEqual(row["dependabot"]["status"], "unavailable")

    def test_private_file_is_exclusive_and_restricted(self):
        with TemporaryDirectory() as tmp:
            path = Path(tmp) / "report.json"
            watch.save_private({"example":"one"}, path)
            with self.assertRaises(FileExistsError):
                watch.save_private({"example":"two"}, path)
            self.assertEqual(path.stat().st_mode & 0o777, 0o600)
            self.assertEqual(json.loads(path.read_text())["example"], "one")

    def test_token_is_scoped_to_approved_endpoint(self):
        env = {"GITHUB_TOKEN": "public-api-token-fixture", "SOC_DEPENDABOT_READ_TOKEN": "private-api-token-fixture"}
        with patch.dict("os.environ", env), patch.object(watch, "build_opener") as make:
            opener = make.return_value
            opener.open.side_effect = OSError("fixture")
            for url, expected in [
                ("https://api.github.com/repos/nimeshbuilds/demo/dependabot/alerts", env["SOC_DEPENDABOT_READ_TOKEN"]),
                ("https://api.github.com/advisories", env["GITHUB_TOKEN"]),
                ("https://raw.githubusercontent.com/cisagov/kev-data/develop/feed.json", None),
            ]:
                with self.assertRaises(OSError):
                    watch.get_json(url)
                req = opener.open.call_args.args[0]
                self.assertEqual(req.get_header("Authorization"), "Bearer " + expected if expected else None)
            with self.assertRaises(ValueError):
                watch.get_json("https://invalid.example/anything")


if __name__ == "__main__":
    unittest.main()
