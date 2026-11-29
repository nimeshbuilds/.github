"""Read-only portfolio collection. The default stdout contains coverage information only."""

import argparse
from concurrent.futures import ProcessPoolExecutor
from datetime import datetime, timezone
import json
import os
from pathlib import Path
import re
import sys
from urllib.parse import quote, urlsplit
from urllib.request import build_opener, HTTPRedirectHandler, Request

from feeds import collect_intelligence
from health import collect_health
from inventory import match_advisories
from source_watch import collect_source

OWNER = "nimeshbuilds"
MAX_JSON = 24 * 1024 * 1024
PUBLIC_HOSTS = {"api.github.com", "www.cisa.gov", "raw.githubusercontent.com"}
REPO_NAME = re.compile(r"[A-Za-z0-9_.-]{1,100}")
SHA = re.compile(r"[a-f0-9]{40}")


class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


def get_json(url):
    parts = urlsplit(url)
    if parts.scheme != "https" or parts.netloc not in PUBLIC_HOSTS or parts.fragment:
        raise ValueError("unexpected data source")
    headers = {"User-Agent": "NimeshBuilds-SOC/1.0"}
    if parts.netloc == "api.github.com":
        headers["Accept"] = "application/vnd.github+json"
        headers["X-GitHub-Api-Version"] = "2022-11-28"
        token = os.getenv("GITHUB_TOKEN")
        if re.fullmatch(r"/repos/nimeshbuilds/[A-Za-z0-9_.-]+/dependabot/alerts", parts.path, re.I):
            token = os.getenv("SOC_DEPENDABOT_READ_TOKEN") or token
        if token:
            headers["Authorization"] = "Bearer " + token
    with build_opener(NoRedirect()).open(Request(url, headers=headers), timeout=20) as response:
        body = response.read(MAX_JSON + 1)
    if len(body) > MAX_JSON:
        raise ValueError("response limit")
    return json.loads(body)


def list_repos(reader):
    inventory = {}
    for page in range(1, 11):
        rows = reader(f"https://api.github.com/orgs/{OWNER}/repos?type=public&per_page=100&page={page}")
        if not isinstance(rows, list):
            raise ValueError("invalid inventory")
        for row in rows:
            name = row["name"]
            if (str(row["owner"]["login"]).lower() != OWNER or row.get("archived")
                    or row.get("visibility") != "public" or row.get("private") is not False):
                continue
            if not REPO_NAME.fullmatch(name) or name in {".", ".."}:
                raise ValueError("invalid repository")
            inventory[name] = row["default_branch"]
        if len(rows) < 100:
            return sorted(inventory.items())
    raise ValueError("inventory pagination limit")


def scan_repo(entry, reader, source_reader):
    name, branch = entry
    repo = OWNER + "/" + name
    sha = None
    try:
        row = reader(f"https://api.github.com/repos/{repo}/branches/{quote(branch, safe='')}")
        candidate = row["commit"]["sha"]
        if SHA.fullmatch(candidate):
            sha = candidate
    except (OSError, ValueError, TypeError, KeyError):
        pass
    source = {"status": "unavailable", "counts": {}, "signals": [], "reasons": ["default_revision_unavailable"]}
    if sha:
        try:
            source = source_reader(repo, sha)
        except Exception:
            source["reasons"] = ["source_collection_failed"]
    try:
        health = collect_health(repo, branch, reader, head_sha=sha)
    except Exception:
        health = {name: {"status": "unavailable", "counts": {}, "reasons": ["health_collection_failed"]}
                  for name in ("actions", "dependabot", "dependabot_prs")}
    return {"repository": repo, "branch": branch, "revision": sha, "source": source, **health}


def collect_default_repo(entry):
    return scan_repo(entry, get_json, collect_source)


def collect(reader=get_json, source_reader=collect_source):
    now = datetime.now(timezone.utc)
    report = {"collected_utc": now.isoformat(), "inventory": "ok", "repositories": []}
    try:
        entries = list_repos(reader)
        if not entries:
            report["inventory"] = "empty"
    except (OSError, ValueError, KeyError, TypeError):
        report["inventory"] = "unavailable"
        entries = []
    if reader is get_json and source_reader is collect_source and len(entries) > 1:
        with ProcessPoolExecutor(max_workers=3) as workers:
            report["repositories"] = list(workers.map(collect_default_repo, entries))
    else:
        report["repositories"] = [scan_repo(entry, reader, source_reader) for entry in entries]
    report["intelligence"] = collect_intelligence(reader, now)
    for row in report["repositories"]:
        source = row["source"]
        components = source.pop("components", [])
        source["component_count"] = len(components)
        source["advisory_candidates"] = match_advisories(components, report["intelligence"]["signals"])
    return report


def coverage(report):
    rows = report["repositories"]
    return {
        "collected_utc": report["collected_utc"],
        "inventory": report["inventory"],
        "active_public_repositories": len(rows),
        "coverage": {section: {status: sum(r[section]["status"] == status for r in rows)
                               for status in ("ok", "partial", "not_observed", "unavailable")}
                     for section in ("actions", "dependabot", "dependabot_prs", "source")},
        "feed_coverage": {name: feed["status"] for name, feed in report["intelligence"]["feeds"].items()},
    }


def save_private(report, destination):
    # Exclusive creation prevents overwriting files or following an existing symlink.
    fd = os.open(destination, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    with os.fdopen(fd, "w", encoding="utf-8") as stream:
        json.dump(report, stream, indent=2)
        stream.write("\n")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--private-report", type=Path, help="new file within a trusted private workspace")
    parser.add_argument("--coverage-file", type=Path, help="new file containing public collection status only")
    args = parser.parse_args()
    report = collect()
    summary = coverage(report)
    if args.private_report:
        save_private(report, args.private_report)
    if args.coverage_file:
        save_private(summary, args.coverage_file)
    print(json.dumps(summary, indent=2))
    if location := os.getenv("GITHUB_STEP_SUMMARY"):
        with open(location, "a", encoding="utf-8") as out:
            out.write("## SOC watch coverage\n\nCollection status by source. Case evidence stays private.\n\n")
            out.write("```json\n" + json.dumps(summary, indent=2) + "\n```\n")
    # Findings never gate product builds. A missing inventory means this collector itself failed.
    return 0 if report["inventory"] == "ok" else 2


if __name__ == "__main__":
    sys.exit(main())
