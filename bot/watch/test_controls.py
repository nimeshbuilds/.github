import json
import unittest
from textwrap import dedent

from controls import candidate_path, inspect_source


def scan(path, data):
    return inspect_source("org/project", "abc123", {path: dedent(data).strip()})


class SourceChecks(unittest.TestCase):
    def test_workflow_scope_and_step_identity(self):
        workflow = """
        on:
          pull_request_target:
        permissions: write-all
        jobs:
          audit:
            runs-on: ubuntu-latest
            steps:
              - uses: actions/checkout@v4
                with:
                  ref: ${{ github.event.pull_request.head.sha }}
              - uses: owner/report@v1
                with:
                  ref: ${{ github.head_ref }}
        """
        rows = scan(".github/workflows/a.yml", workflow)
        self.assertEqual([(r["rule"], r["line"]) for r in rows],
                         [("actions.workflow-write-all", 3), ("actions.target-pr-checkout", 10)])
        self.assertEqual(set(rows[0]), {"repo", "revision", "rule", "path", "line", "signal"})
        self.assertNotIn("github.event", json.dumps(rows))

    def test_yaml_event_list_and_indentless_steps(self):
        workflow = """
        on: # release events
          - pull_request_target
        jobs:
          audit:
            steps:
            - uses: actions/checkout@v4
              with:
                ref: ${{ github.head_ref }}
        """
        self.assertEqual([r["rule"] for r in scan(".github/workflows/a.yml", workflow)],
                         ["actions.target-pr-checkout"])

    def test_comments_script_body_and_unprivileged_event(self):
        workflow = """
        on: [push, pull_request]
        jobs:
          guard:
            steps:
              - run: |
                  on: pull_request_target
                  permissions: write-all
              - uses: actions/checkout@v4
                with:
                  ref: ${{ github.event.pull_request.head.sha }}
        """
        self.assertEqual(scan(".github/workflows/secure.yml", workflow), [])
        regular = "on: [push, pull_request_target]\njobs:\n  job:\n    steps:\n      - uses: actions/checkout@v4\n      - uses: x/y@immutable\n        with:\n          ref: ${{ github.head_ref }}\n# permissions: write-all"
        self.assertEqual(scan(".github/workflows/secure.yml", regular), [])

    def test_ai_config_boundaries(self):
        def run(path, data):
            return [r["rule"] for r in scan(path, json.dumps(data))]
        self.assertEqual(run(".claude/settings.json", {"permissions": {"defaultMode": "bypassPermissions"}}), ["agent.claude-default-bypass"])
        self.assertEqual(run(".vscode/settings.json", {"chat.tools.global.autoApprove": True}), ["agent.global-tool-approval"])
        self.assertEqual(run(".vscode/settings.json", {"chat.tools.global.autoApprove": False}), [])
        self.assertEqual(run(".mcp.json", {"mcpServers": {"mock": {"url": "http://example.invalid/mcp"}}}), ["agent.mcp-http"])
        for url in ["http://127.0.0.1:1001", "http://[::1]:1001", "https://example.invalid", "http://test.localhost"]:
            self.assertEqual(run(".vscode/mcp.json", {"servers": {"mock": {"url": url}}}), [])
        self.assertEqual(scan(".mcp.json", '{"unclosed"'), [])

    def test_agent_argument_is_sanitized_and_bounded(self):
        source = '''
        // args.push('--dangerously-skip-permissions')
        const banned = new Set(['--dangerously-skip-permissions']);
        const ok = args.includes('--dangerously-skip-permissions');
        args.push('--dangerously-skip-permissions', 'SENSITIVE_SENTINEL');
        '''
        rows = scan("src/agent.ts", source)
        self.assertEqual([(r["rule"], r["line"]) for r in rows], [("agent.cli-bypass-argument", 4)])
        self.assertNotIn("SENSITIVE_SENTINEL", json.dumps(rows))
        for path in ["vendor/a.js", "app/test/x.ts", "checks/test_code.py", "foo.test.js",
                     "docs/config/.mcp.json", "fixtures/c.js", "../shell.sh", "ui/foo.min.js"]:
            self.assertFalse(candidate_path(path), path)
            self.assertEqual(scan(path, source), [])

    def test_argv_assignment_or_launch_only(self):
        paths = {
            "app.py": 'subprocess.run(["codex", "--dangerously-bypass-approvals-and-sandbox"])',
            "app.ts": 'const args = ["--dangerously-skip-permissions"];',
            "run.sh": 'exec claude --dangerously-skip-permissions',
        }
        self.assertEqual(len(inspect_source("r", "c", paths)), 3)
        self.assertEqual(scan("run.sh", "echo example # claude --dangerously-skip-permissions"), [])


if __name__ == "__main__":
    unittest.main()
