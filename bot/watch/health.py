"""Read-only GitHub Actions and Dependabot portfolio observations. No response text is emitted."""

import re
from urllib.parse import quote, urlencode

PAGE = 100
WORKFLOW_LIMIT = 40
PR_LIMIT = 50
BAD_CONCLUSIONS = {"failure", "timed_out", "action_required", "startup_failure", "stale"}
PULL_EVENTS = {"pull_request", "pull_request_target", "pull_request_review", "pull_request_review_comment"}


def _section(keys):
    return {"status": "ok", "counts": dict.fromkeys(keys.split(), 0), "reasons": []}


def _gap(section, reason, status="partial"):
    if reason not in section["reasons"]:
        section["reasons"].append(reason)
    section["status"] = status


def _fetch(get_json, url, section, status="partial"):
    try:
        data = get_json(url)
        if data is None:
            _gap(section, "unexpected_response", status)
        return data
    except Exception as exc:
        code = getattr(exc, "code", None) or getattr(exc, "status", None)
        _gap(section, f"http_{code}" if isinstance(code, int) and 100 <= code <= 599 else "request_failed", status)
        return None


def _items(obj, key, section, failed_status):
    if obj is None:
        return []
    rows = obj.get(key) if key and isinstance(obj, dict) else obj if not key else None
    if not isinstance(rows, list):
        _gap(section, "unexpected_response", failed_status)
        return []
    if any(not isinstance(row, dict) for row in rows):
        _gap(section, "unexpected_item")
        return [row for row in rows if isinstance(row, dict)]
    return rows


def _run_verdict(run):
    if run.get("status") in {"queued", "in_progress", "waiting", "requested", "pending"}:
        return "in_flight"
    if run.get("status") != "completed":
        return "inconclusive"
    conclusion = run.get("conclusion")
    if conclusion == "success":
        return "success"
    if conclusion in BAD_CONCLUSIONS:
        return "failing"
    return "inconclusive"


def _on_default(run, branch, repo):
    origin = (run.get("head_repository") or {}).get("full_name")
    return (run.get("head_branch") == branch and run.get("event") not in PULL_EVENTS
            and (not origin or origin.lower() == repo.lower()))


def _observe_workflow(base, workflow_id, branch, repo, get_json, section, head_sha):
    query = {"branch": branch, "per_page": 25}
    url = f"{base}/actions/workflows/{workflow_id}/runs?"
    obj = _fetch(get_json, url + urlencode(query), section)
    rows = _items(obj, "workflow_runs", section, "partial")
    counts = section["counts"]
    if obj is None or not isinstance(obj, dict) or not isinstance(obj.get("workflow_runs"), list):
        counts["workflow_query_unavailable"] += 1
        return
    # The GitHub list is newest first. Pull request runs are reviewed separately.
    eligible = [r for r in rows if _on_default(r, branch, repo)]
    total = obj.get("total_count", len(rows))
    truncated = not isinstance(total, int) or total > len(rows)
    if not eligible:
        counts["no_default_run_observed"] += 1
        if truncated:
            _gap(section, "default_run_window_limited")
        return
    latest = eligible[0]
    if head_sha:
        counts["on_current_head" if latest.get("head_sha") == head_sha else "different_or_unknown_head"] += 1
    verdict = _run_verdict(latest)
    counts[verdict] += 1
    if verdict != "in_flight":
        return
    previous = next((r for r in eligible if r.get("status") == "completed"), None)
    if previous is None and truncated:
        finished = _fetch(get_json, url + urlencode({**query, "status": "completed"}), section)
        done = _items(finished, "workflow_runs", section, "partial")
        previous = next((r for r in done if _on_default(r, branch, repo) and r.get("status") == "completed"), None)
        if previous is None:
            _gap(section, "prior_completion_unobserved")
    if previous is None:
        counts["no_prior_completion_observed"] += 1
    elif _run_verdict(previous) == "failing":
        counts["failing_before_in_flight"] += 1


def _actions(base, repo, branch, get_json, head_sha):
    result = _section("active inactive sampled success failing in_flight inconclusive "
                      "no_default_run_observed workflow_query_unavailable failing_before_in_flight "
                      "no_prior_completion_observed on_current_head different_or_unknown_head")
    obj = _fetch(get_json, f"{base}/actions/workflows?per_page={PAGE}", result, "unavailable")
    workflows = _items(obj, "workflows", result, "unavailable")
    if result["status"] == "unavailable":
        return result
    counts = result["counts"]
    if not isinstance(obj.get("total_count"), int) or obj["total_count"] > len(workflows):
        _gap(result, "workflow_inventory_limited")
    for workflow in workflows:
        if not workflow.get("state"):
            _gap(result, "unknown_workflow_state")
        elif workflow["state"] != "active":
            counts["inactive"] += 1
        else:
            counts["active"] += 1
            wf_id = workflow.get("id")
            if type(wf_id) is not int or wf_id <= 0:
                _gap(result, "invalid_workflow_id")
            elif counts["sampled"] >= WORKFLOW_LIMIT:
                _gap(result, "workflow_budget")
            else:
                counts["sampled"] += 1
                _observe_workflow(base, wf_id, branch, repo, get_json, result, head_sha)
    if not counts["active"] and result["status"] == "ok":
        _gap(result, "no_active_workflows" if workflows else "no_workflows", "not_observed")
    elif counts["active"] and counts["no_default_run_observed"] == counts["active"] and result["status"] == "ok":
        _gap(result, "no_default_branch_evidence", "not_observed")
    return result


def _alerts(base, get_json):
    result = _section("open critical high medium low unknown runtime development unknown_scope")
    query = urlencode({"state": "open", "per_page": PAGE})
    data = _fetch(get_json, f"{base}/dependabot/alerts?{query}", result, "unavailable")
    rows = _items(data, None, result, "unavailable")
    if len(rows) >= PAGE:
        # This API uses cursor pagination via response headers; this reader gets JSON only.
        _gap(result, "alert_page_may_be_truncated")
    for row in rows:
        if row.get("state") != "open":
            _gap(result, "unexpected_alert_state")
            continue
        result["counts"]["open"] += 1
        severity = (row.get("security_vulnerability") or {}).get("severity")
        if severity not in {"critical", "high", "medium", "low"}:
            severity = (row.get("security_advisory") or {}).get("severity")
        result["counts"][severity if severity in {"critical", "high", "medium", "low"} else "unknown"] += 1
        scope = (row.get("dependency") or {}).get("scope")
        result["counts"][scope if scope in {"runtime", "development"} else "unknown_scope"] += 1
    return result


def _pr_verdict(runs, head_sha):
    # A rerun/superseded execution of the same workflow must not outweigh its latest run.
    observed = {}
    for run in runs:
        if run.get("head_sha") != head_sha or run.get("event") != "pull_request":
            continue
        workflow_id = run.get("workflow_id")
        if isinstance(workflow_id, int):
            observed.setdefault(workflow_id, _run_verdict(run))
    if not observed:
        return "no_exact_head_run"
    for verdict in ("failing", "in_flight", "inconclusive"):
        if verdict in observed.values():
            return verdict
    return "observed_success"


def _dependabot_prs(base, get_json):
    result = _section("open sampled failing in_flight inconclusive observed_success no_exact_head_run unavailable")
    params = urlencode({"state": "open", "sort": "updated", "direction": "desc", "per_page": PAGE})
    data = _fetch(get_json, f"{base}/pulls?{params}", result, "unavailable")
    pulls = _items(data, None, result, "unavailable")
    if len(pulls) >= PAGE:
        _gap(result, "pull_page_may_be_truncated")
    for pull in pulls:
        if (pull.get("user") or {}).get("login") != "dependabot[bot]":
            continue
        counts = result["counts"]
        counts["open"] += 1
        if counts["sampled"] >= PR_LIMIT:
            _gap(result, "dependabot_pr_budget")
            continue
        head_sha = (pull.get("head") or {}).get("sha", "")
        if not isinstance(head_sha, str) or not re.fullmatch(r"[0-9a-f]{40}", head_sha):
            _gap(result, "invalid_pr_head")
            continue
        counts["sampled"] += 1
        params = urlencode({"head_sha": head_sha, "event": "pull_request", "per_page": PAGE})
        obj = _fetch(get_json, f"{base}/actions/runs?{params}", result)
        rows = _items(obj, "workflow_runs", result, "partial")
        if obj is None or not isinstance(obj, dict) or not isinstance(obj.get("workflow_runs"), list):
            counts["unavailable"] += 1
            continue
        total = obj.get("total_count")
        if not isinstance(total, int) or total > len(rows):
            _gap(result, "pr_run_page_limited")
        counts[_pr_verdict(rows, head_sha)] += 1
    return result


def collect_health(repo, branch, get_json, *, head_sha=None):
    """Return counts, collection status and fixed reason codes. Status describes visibility, not health."""
    if not isinstance(repo, str) or not re.fullmatch(r"[\w.-]+/[\w.-]+", repo, re.ASCII):
        raise ValueError("expected owner/repository")
    owner, name = repo.split("/")
    if owner in {".", ".."} or name in {".", ".."} or not isinstance(branch, str) or not branch:
        raise ValueError("invalid repository or branch")
    if head_sha is not None and not re.fullmatch(r"[0-9a-f]{40}", head_sha):
        raise ValueError("invalid default branch revision")
    base = f"https://api.github.com/repos/{quote(owner)}/{quote(name)}"
    return {
        "actions": _actions(base, repo, branch, get_json, head_sha),
        "dependabot": _alerts(base, get_json),
        "dependabot_prs": _dependabot_prs(base, get_json),
    }
