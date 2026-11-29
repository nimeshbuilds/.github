import json
import unittest
from urllib.error import HTTPError
from urllib.parse import parse_qs, urlsplit

from health import collect_health


class Reader:
    def __init__(self, *, workflows=(), alerts=(), pulls=(), runs=None, pr_runs=None):
        self.workflows = workflows
        self.alerts = alerts
        self.pulls = pulls
        self.runs = runs or {}
        self.pr_runs = pr_runs or {}
        self.urls = []

    def __call__(self, url):
        part = urlsplit(url)
        assert part.netloc == "api.github.com" and part.scheme == "https"
        args = parse_qs(part.query)
        self.urls.append((part.path, args))
        path = part.path.removeprefix("/repos/example/repo/")
        if path == "actions/workflows":
            value = {"total_count": len(self.workflows), "workflows": list(self.workflows)}
        elif path == "dependabot/alerts":
            assert args["state"] == ["open"]
            value = self.alerts if isinstance(self.alerts, Exception) else list(self.alerts)
        elif path == "pulls":
            value = list(self.pulls)
        elif path == "actions/runs":
            assert args["event"] == ["pull_request"]
            value = self.pr_runs.get(args["head_sha"][0], [])
            value = {"total_count": len(value), "workflow_runs": value}
        else:
            workflow = int(path.split("/")[2])
            assert args["branch"] == ["release/channel"]
            value = self.runs.get((workflow, args.get("status", [None])[0]), [])
            if isinstance(value, list):
                value = {"total_count": len(value), "workflow_runs": value}
        if isinstance(value, Exception):
            raise value
        return value


def run(conclusion=None, status="completed", event="push", **extra):
    return dict(status=status, conclusion=conclusion, event=event, head_branch="release/channel", **extra)


def active(num):
    return {"id": num, "state": "active"}


def collect(reader):
    return collect_health("example/repo", "release/channel", reader)


class HealthTests(unittest.TestCase):
    def test_empty_and_inactive_are_distinct(self):
        result = collect(Reader())
        self.assertEqual(result["actions"]["reasons"], ["no_workflows"])
        self.assertEqual(result["dependabot"]["status"], "ok")
        self.assertEqual(result["dependabot"]["counts"]["open"], 0)
        result = collect(Reader(workflows=[{"id": 1, "state": "disabled_inactivity"}]))
        self.assertEqual(result["actions"]["reasons"], ["no_active_workflows"])

    def test_pending_run_does_not_hide_failed_completion(self):
        ci = [run(status="queued"), run("failure")]
        pending = [run(status="in_progress")]
        other = [run("success", event="pull_request"), run("success", head_repository={"full_name": "other/repo"})]
        reader = Reader(workflows=[active(1), active(2), active(3), active(4), active(5)],
                        runs={(1, None): ci, (2, None): [run("skipped")], (3, None): pending,
                              (4, None): other, (5, None): [run("timed_out")]})
        result = collect(reader)["actions"]
        self.assertEqual(result["counts"]["failing_before_in_flight"], 1)
        self.assertEqual(result["counts"]["no_prior_completion_observed"], 1)
        self.assertEqual(result["counts"]["in_flight"], 2)
        self.assertEqual(result["counts"]["inconclusive"], 1)
        self.assertEqual(result["counts"]["no_default_run_observed"], 1)
        self.assertEqual(result["counts"]["failing"], 1)

    def test_history_budget_requests_completed_when_needed(self):
        recent = {"total_count": 200, "workflow_runs": [run(status="queued")] * 25}
        reader = Reader(workflows=[active(1)], runs={(1, None): recent, (1, "completed"): [run("failure")]})
        self.assertEqual(collect(reader)["actions"]["counts"]["failing_before_in_flight"], 1)

    def test_api_failures_and_unknown_counts_are_distinct_from_absence(self):
        for code in (403, 404):
            err = HTTPError("redacted", code, "unavailable", None, None)
            result = collect(Reader(alerts=err, workflows=[active(1)], runs={(1, None): err}))
            self.assertEqual(result["dependabot"]["status"], "unavailable")
            self.assertEqual(result["dependabot"]["reasons"], [f"http_{code}"])
            self.assertEqual(result["actions"]["status"], "partial")
            self.assertEqual(result["actions"]["counts"]["workflow_query_unavailable"], 1)

    def test_alerts_capped_aggregate_and_redacted(self):
        row = {"state": "open", "security_vulnerability": {"severity": "high"},
               "dependency": {"scope": "runtime", "package": {"name": "sensitive sample"}}}
        result = collect(Reader(alerts=[row] * 100))["dependabot"]
        self.assertEqual(result["counts"]["open"], 100)
        self.assertEqual(result["counts"]["runtime"], 100)
        self.assertEqual(result["counts"]["high"], 100)
        self.assertEqual(result["status"], "partial")
        self.assertNotIn("sensitive", json.dumps(result))

    def test_pr_runs_require_exact_head_and_latest_per_workflow(self):
        sha = "a" * 40
        pulls = [{"user": {"login": "dependabot[bot]"}, "head": {"sha": sha}}]
        runs = [run("success", event="pull_request", workflow_id=1, head_sha=sha),
                run("failure", event="pull_request", workflow_id=1, head_sha=sha),
                run("failure", event="pull_request", workflow_id=2, head_sha="b" * 40)]
        self.assertEqual(collect(Reader(pulls=pulls, pr_runs={sha: runs}))["dependabot_prs"]["counts"]["observed_success"], 1)
        self.assertEqual(collect(Reader(pulls=pulls))["dependabot_prs"]["counts"]["no_exact_head_run"], 1)

    def test_success_on_older_revision_is_visible(self):
        reader = Reader(workflows=[active(1)], runs={(1, None): [run("success", head_sha="a" * 40)]})
        result = collect_health("example/repo", "release/channel", reader, head_sha="b" * 40)["actions"]
        self.assertEqual(result["counts"]["different_or_unknown_head"], 1)
        self.assertEqual(result["counts"]["on_current_head"], 0)

    def test_dependency_queue_can_exceed_ten_open_updates(self):
        pulls = [{"user": {"login": "dependabot[bot]"}, "head": {"sha": f"{i:040x}"}} for i in range(28)]
        result = collect(Reader(pulls=pulls))["dependabot_prs"]
        self.assertEqual(result["status"], "ok")
        self.assertEqual(result["counts"]["sampled"], 28)
        self.assertEqual(result["counts"]["no_exact_head_run"], 28)

    def test_partial_workflow_budget(self):
        result = collect(Reader(workflows=[active(n + 1) for n in range(41)]))["actions"]
        self.assertEqual(result["status"], "partial")
        self.assertEqual(result["counts"]["sampled"], 40)
        self.assertIn("workflow_budget", result["reasons"])


if __name__ == "__main__":
    unittest.main()
