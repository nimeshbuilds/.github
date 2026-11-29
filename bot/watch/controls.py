"""Read-only source indicators. A match requests human review, not a vulnerability verdict."""
from __future__ import annotations

import ipaddress
import json
import re
from pathlib import PurePosixPath
from urllib.parse import urlsplit

EXCLUDED = {
    ".git", "vendor", "vendors", "vendored", "upstream", "third_party", "third-party",
    "node_modules", "dist", "build", "coverage", "fixtures", "__fixtures__", "__tests__",
    "test", "tests", "testdata", "examples", "samples", "docs", "research", "snapshots",
    ".next", ".venv", "venv", "assets", "target",
}
SOURCE_SUFFIXES = {".py", ".js", ".cjs", ".mjs", ".ts", ".tsx", ".sh", ".bash", ".go"}
BYPASS = re.compile(r"--dangerously-(?:skip-permissions|bypass-approvals-and-sandbox)(?![\w-])")
# Require argument construction or a provider invocation, not a mere word match.
ARGUMENT = re.compile(
    r"""(?:\b(?:args?|argv|arguments|cliArgs|commandArgs)\s*(?:[+:]?=|:)\s*[\[(]|"""
    r"""\b(?:args?|argv|arguments|cliArgs|commandArgs)\.(?:push|append|extend)\(\s*\[?|"""
    r"""\b(?:spawn|execFile|Popen|run|Command|CommandContext)\s*\([^\n;]{0,100}?["'](?:claude|codex)["'])"""
)
CLI_CALL = re.compile(r"^\s*(?:(?:exec|command)\s+)?(?:claude|codex)\s+")
MAPPING = re.compile(r"""^(?P<indent> *)(?P<item>- )?(?P<key>[\w.-]+|"on"|'on'):\s*(?P<value>.*)$""")


def _workflow(path: PurePosixPath) -> bool:
    return path.parts[:2] == (".github", "workflows") and len(path.parts) == 3 and path.suffix in {".yml", ".yaml"}


def candidate_path(path: str) -> bool:
    """Select first-party source, root agent settings and top-level workflow files."""
    p = PurePosixPath(path)
    if p.is_absolute() or ".." in p.parts or not p.name:
        return False
    if _workflow(p):
        return True
    if set(x.lower() for x in p.parts[:-1]).intersection(EXCLUDED):
        return False
    if p.name in {"mcp.json", ".mcp.json"} or path in {
        ".claude/settings.json", ".claude/settings.local.json", ".vscode/settings.json"
    }:
        return True
    stem = p.stem.lower()
    if stem.startswith(("test_", "test-")) or stem.endswith((".test", ".spec", "_test", ".min", ".d")):
        return False
    return p.suffix in SOURCE_SUFFIXES


def _workflow_keys(text):
    """Recognize common block mappings. Ignore YAML scalar bodies and unrecognized layouts."""
    stack = []
    scalar_indent = None
    step = 0
    for number, raw in enumerate(text.splitlines(), 1):
        if not raw.strip() or raw.lstrip().startswith("#"):
            continue
        indent = len(raw) - len(raw.lstrip(" "))
        if scalar_indent is not None and indent > scalar_indent:
            continue
        scalar_indent = None
        if stack == [(0, "on")] and raw.strip() == "- pull_request_target":
            yield number, step, ("on", "pull_request_target"), ""
            continue
        match = MAPPING.match(raw)
        if not match:
            continue
        while stack and stack[-1][0] >= indent:
            if match["item"] and stack[-1] == (indent, "steps"):
                break  # YAML permits an indentless steps sequence.
            stack.pop()
        if match["item"]:
            step += 1
            stack.append((indent, "[]"))
            indent += 2
        key = match["key"].strip("\"'")
        path = tuple(parent for _, parent in stack) + (key,)
        value = re.split(r"(?<=\s)#", match["value"], maxsplit=1)[0].strip().strip("\"'")
        if value.startswith("#"):
            value = ""
        yield number, step, path, value
        if value.startswith(("|", ">")):
            scalar_indent = indent
        elif not value:
            stack.append((indent, key))


def _actions_signals(text):
    target_event = False
    checkout_steps = set()
    pr_refs = {}
    for line, step, keys, value in _workflow_keys(text):
        if keys == ("on",) and re.search(r"(?:^|[\[, {])['\"]?pull_request_target['\"]?(?:$|[,}\]: ])", value):
            target_event = True
        elif keys == ("on", "pull_request_target"):
            target_event = True
        if keys == ("permissions",) and value == "write-all":
            yield line, "actions.workflow-write-all", "Workflow declares broad write permissions. Check which jobs require each permission."
        if len(keys) == 5 and keys[0] == "jobs" and keys[2:] == ("steps", "[]", "uses"):
            if value.lower().startswith("actions/checkout@"):
                checkout_steps.add(step)
        if len(keys) == 6 and keys[0] == "jobs" and keys[2:] == ("steps", "[]", "with", "ref"):
            if "${{" in value and re.search(r"github\.(?:event\.pull_request\.head\.(?:sha|ref)|head_ref)\b", value):
                pr_refs[step] = line
    if target_event:
        for step in sorted(checkout_steps & pr_refs.keys()):
            yield pr_refs[step], "actions.target-pr-checkout", "A target-triggered workflow can select a PR head in a checkout step. Review conditions, token scope and subsequent steps."


def _remote_cleartext(url):
    if not isinstance(url, str):
        return False
    try:
        parts = urlsplit(url)
        host = parts.hostname
        if parts.scheme != "http" or not host or host.lower().rstrip(".") == "localhost":
            return False
        try:
            return not ipaddress.ip_address(host).is_loopback
        except ValueError:
            return not host.lower().rstrip(".").endswith(".localhost")
    except ValueError:
        return False


def _settings_signals(path, text):
    try:
        data = json.loads(text)
    except (ValueError, RecursionError):
        return
    if not isinstance(data, dict):
        return
    # File-level line 1 is intentional. A matching scalar may occur elsewhere too.
    if path.startswith(".claude/"):
        permissions = data.get("permissions")
        if isinstance(permissions, dict) and permissions.get("defaultMode") == "bypassPermissions":
            yield 1, "agent.claude-default-bypass", "Claude settings select a permission-bypass default. Verify external isolation and policy."
    if path == ".vscode/settings.json" and data.get("chat.tools.global.autoApprove") is True:
        yield 1, "agent.global-tool-approval", "Workspace settings request automatic approval for all agent tools. Verify the applicable workspace trust policy."
    if PurePosixPath(path).name in {"mcp.json", ".mcp.json"}:
        for key in ("mcpServers", "servers"):
            servers = data.get(key)
            if isinstance(servers, dict) and any(isinstance(v, dict) and _remote_cleartext(v.get("url")) for v in servers.values()):
                yield 1, "agent.mcp-http", "MCP settings contain an HTTP URL outside loopback. Check transport protection and the deployment boundary."
                break


def _source_signals(path, text):
    block = None
    for number, raw in enumerate(text.splitlines(), 1):
        line = raw.strip()
        # Skip ordinary comments/docstrings. These rules intentionally do not parse arbitrary programs.
        if block:
            if block in line:
                block = None
            continue
        if line.startswith("/*"):
            if "*/" not in line[2:]:
                block = "*/"
            continue
        if path.endswith(".py") and line.startswith(('"""', "'''")):
            quote = line[:3]
            if quote not in line[3:]:
                block = quote
            continue
        if line.startswith(("#", "//", "*")):
            continue
        line = re.split(r"(?<=\s)(?://|#|/\*)", line, maxsplit=1)[0]
        flag = BYPASS.search(line)
        if flag and (ARGUMENT.search(line[:flag.start()]) or CLI_CALL.match(line)):
            yield number, "agent.cli-bypass-argument", "Agent invocation or argument construction includes an explicit permission-bypass option. Verify reachability and isolation."


def inspect_source(repo: str, sha: str, files: dict[str, str]) -> list[dict]:
    """Inspect supplied UTF-8 text. Callers own acquisition limits and coverage reporting."""
    findings = []
    for path, text in sorted(files.items()):
        if not candidate_path(path) or not isinstance(text, str):
            continue
        if _workflow(PurePosixPath(path)):
            signals = _actions_signals(text)
        elif path.endswith(".json"):
            signals = _settings_signals(path, text)
        else:
            signals = _source_signals(path, text)
        for line, rule, signal in signals:
            findings.append(dict(repo=repo, revision=sha, rule=rule, path=path, line=line, signal=signal))
    return findings
