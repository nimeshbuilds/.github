"""Read public threat intelligence. Signals are leads for applicability review."""

from datetime import date, datetime, timedelta, timezone
import re
from urllib.parse import urlencode


KEV_PRIMARY = "https://www.cisa.gov/sites/default/files/feeds/known_exploited_vulnerabilities.json"
KEV_MIRROR = "https://raw.githubusercontent.com/cisagov/kev-data/develop/known_exploited_vulnerabilities.json"
ADVISORIES = "https://api.github.com/advisories"
LOOKBACK_DAYS = 7
PAGE_SIZE = 100

CVE = re.compile(r"CVE-[0-9]{4}-[0-9]{4,10}")
GHSA = re.compile(r"GHSA-[a-z0-9]{4}-[a-z0-9]{4}-[a-z0-9]{4}")
PACKAGE = re.compile(r"[A-Za-z0-9@][A-Za-z0-9/_.:+@-]{0,180}")
VERSION_RANGE = re.compile(r"[A-Za-z0-9 .,!~^|*+<>=:\[\]()_-]{1,180}")
LABEL = re.compile(r"[A-Za-z0-9][A-Za-z0-9 ./_+()&-]{0,95}")
AGENT_PACKAGE = re.compile(
    r"(?:^|[/@._:-])(?:mcp|fastmcp|modelcontextprotocol|langchain|langgraph|"
    r"llama[-_]?index|crewai|autogen|strands[-_]agents|openai[-_]agents|"
    r"claude[-_]agent[-_]sdk|agent[-_]framework|openai/agents|google[-/]adk|semantic[-_]kernel|ai[-_]sdk|codex)"
    r"(?:$|[/@._:-])", re.IGNORECASE
)
AGENT_TOPIC = re.compile(
    r"\b(?:model context protocol|MCP (?:servers?|clients?|tools?|SDKs?)|"
    r"AI agents?|agentic (?:AI|workflows?)|prompt injections?|tool poisoning)\b", re.I
)


def safe_field(value, pattern):
    if isinstance(value, str) and pattern.fullmatch(value) and "://" not in value:
        return value
    return None


def utc_day(value):
    if not isinstance(value, str):
        return None
    try:
        if len(value) == 10:
            return date.fromisoformat(value)
        instant = datetime.fromisoformat(value.replace("Z", "+00:00"))
        if instant.tzinfo is not None:
            return instant.astimezone(timezone.utc).date()
    except ValueError:
        pass
    return None


def kev_feed(get_json, start, end):
    for origin, url in (("CISA", KEV_PRIMARY), ("CISA mirror", KEV_MIRROR)):
        try:
            body = get_json(url)
        except Exception:
            # Transport implementations may include private headers in exception text.
            continue
        if isinstance(body, dict) and isinstance(body.get("vulnerabilities"), list) and body["vulnerabilities"]:
            break
    else:
        return {"status": "unavailable", "checked": 0, "matched": 0}, {}, set()

    rows = body["vulnerabilities"]
    partial = body.get("count") != len(rows)
    signals, catalog_ids = {}, set()
    for entry in rows:
        if not isinstance(entry, dict):
            partial = True
            continue
        ident = safe_field(entry.get("cveID"), CVE)
        day = utc_day(entry.get("dateAdded"))
        if not ident or not day or day > end:
            partial = True
            continue
        catalog_ids.add(ident)
        if day < start:
            continue
        signals[ident] = {
            "source": "cisa_kev", "id": ident, "date": day.isoformat(),
            "url": "https://www.cisa.gov/known-exploited-vulnerabilities-catalog?" +
                   urlencode({"search_api_fulltext": ident}),
            "vendor": safe_field(entry.get("vendorProject"), LABEL),
            "product": safe_field(entry.get("product"), LABEL),
        }
    released = utc_day(body.get("dateReleased"))
    return {
        "status": "partial" if partial else "ok", "origin": origin, "checked": len(rows),
        "matched": len(signals), "catalog_released": released.isoformat() if released else None,
    }, signals, catalog_ids


def agent_signal(entry, ident, day, catalog_ids):
    packages = []
    seen_packages = set()
    for item in entry.get("vulnerabilities") or []:
        if not isinstance(item, dict) or not isinstance(item.get("package"), dict):
            continue
        package = item["package"]
        name = safe_field(package.get("name"), PACKAGE)
        ecosystem = safe_field(package.get("ecosystem"), LABEL)
        if not name or not ecosystem:
            continue
        affected = safe_field(item.get("vulnerable_version_range"), VERSION_RANGE)
        fixed = safe_field(item.get("first_patched_version"), VERSION_RANGE)
        key = (ecosystem, name, affected, fixed)
        if key not in seen_packages:
            seen_packages.add(key)
            packages.append(dict(ecosystem=ecosystem, name=name, affected_range=affected, fixed_version=fixed))
    title = entry.get("summary")
    package_match = any(AGENT_PACKAGE.search(p["name"]) for p in packages)
    title_match = isinstance(title, str) and AGENT_TOPIC.search(title[:1500])
    if not package_match and not title_match:
        return None

    cves = set()
    top_cve = safe_field(entry.get("cve_id"), CVE)
    if top_cve:
        cves.add(top_cve)
    for alias in entry.get("identifiers") or []:
        if isinstance(alias, dict) and alias.get("type") == "CVE":
            value = safe_field(alias.get("value"), CVE)
            if value:
                cves.add(value)
    severity = entry.get("severity")
    return {
        "source": "github_reviewed", "id": ident, "date": day.isoformat(),
        "url": f"https://github.com/advisories/{ident}", "aliases": sorted(cves),
        "matched_kev_ids": sorted(cves & catalog_ids),
        "severity": severity if severity in ("low", "medium", "high", "critical") else None,
        "match_basis": "package" if package_match else "public topic",
        "packages": packages[:30], "packages_truncated": len(packages) > 30,
    }


def github_feed(get_json, start, end, catalog_ids):
    # Global advisories use Link-header cursors. The injected transport returns JSON,
    # so subdivide full pages by UTC day and explicitly report any saturated day.
    windows = [(start, end)]
    signals, checked, gaps = {}, set(), set()
    reads = 0
    while windows:
        first, last = windows.pop()
        params = {"type": "reviewed", "modified": f"{first}..{last}", "sort": "updated",
                  "direction": "desc", "per_page": PAGE_SIZE}
        try:
            entries = get_json(f"{ADVISORIES}?{urlencode(params)}")
        except Exception:
            entries = None
        if not isinstance(entries, list):
            gaps.add(f"unavailable {first}..{last}")
            continue
        reads += 1
        if len(entries) >= PAGE_SIZE:
            if first == last:
                gaps.add(f"page cap {first}")
            else:
                mid = first + (last - first) // 2
                windows.extend(((first, mid), (mid + timedelta(days=1), last)))
        for row in entries:
            if not isinstance(row, dict):
                gaps.add("invalid advisory record")
                continue
            ident = safe_field(row.get("ghsa_id"), GHSA)
            day = utc_day(row.get("updated_at")) or utc_day(row.get("published_at"))
            if not ident or not day:
                gaps.add("invalid advisory metadata")
                continue
            if ident in checked or not start <= day <= end:
                continue
            checked.add(ident)
            if row.get("type") != "reviewed" or row.get("withdrawn_at"):
                continue
            if not isinstance(row.get("vulnerabilities"), list) or not isinstance(row.get("identifiers", []), list):
                gaps.add("invalid package or alias list")
                continue
            signal = agent_signal(row, ident, day, catalog_ids)
            if signal:
                signals[ident] = signal
    status = "unavailable" if reads == 0 else ("partial" if gaps else "ok")
    return {"status": status, "checked": len(checked), "matched": len(signals),
            "gaps": sorted(gaps)}, signals


def collect_intelligence(get_json, now_utc):
    """Return sanitized signals from the last seven UTC calendar dates, inclusive."""
    if now_utc.tzinfo is None:
        raise ValueError("now_utc must be timezone-aware")
    end = now_utc.astimezone(timezone.utc).date()
    start = end - timedelta(days=LOOKBACK_DAYS - 1)
    kev, kev_signals, catalog_ids = kev_feed(get_json, start, end)
    github, github_signals = github_feed(get_json, start, end, catalog_ids)
    signals = sorted((*kev_signals.values(), *github_signals.values()),
                     key=lambda s: (s["date"], s["source"], s["id"]), reverse=True)
    return {"window_start": start.isoformat(), "window_end": end.isoformat(),
            "feeds": {"cisa_kev": kev, "github_reviewed": github}, "signals": signals}
