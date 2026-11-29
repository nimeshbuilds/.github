import json
import unittest
from datetime import datetime, timezone
from unittest.mock import patch
from urllib.parse import parse_qs, urlsplit

import feeds


NOW = datetime(2026, 10, 25, 12, tzinfo=timezone.utc)
CVE = "CVE-2026-12345"
GHSA = "GHSA-abcd-2345-aaaa"


def catalog():
    return {"dateReleased": "2026-10-25T08:45:00Z", "count": 1, "vulnerabilities": [
        {"cveID": CVE, "dateAdded": "2026-10-20", "vendorProject": "Example",
         "product": "Demo", "shortDescription": "NEVER_EMIT", "notes": "https://untrusted.invalid/path"}]}


def advisory(ident=GHSA, package="@modelcontextprotocol/sdk", day="2026-10-20"):
    return {"ghsa_id": ident, "cve_id": CVE, "type": "reviewed", "withdrawn_at": None,
            "published_at": day + "T00:00:00Z", "updated_at": day + "T04:00:00Z",
            "identifiers": [{"type": "CVE", "value": CVE}], "description": "NEVER_EMIT",
            "html_url": "https://untrusted.invalid/danger", "summary": "Updated dependency",
            "vulnerabilities": [{"package": {"name": package, "ecosystem": "npm"},
                                 "first_patched_version": "1.0.1", "vulnerable_version_range": "< 1.0.1"}]}


class FeedTests(unittest.TestCase):
    def test_scopes_dates_reports_components_and_suppresses_raw_payload(self):
        rows = [advisory(), advisory(), advisory("GHSA-abcd-2345-bbbb", "unrelated-lib"),
                advisory("GHSA-abcd-2345-cccc", day="2026-10-18"),
                dict(advisory("GHSA-abcd-2345-dddd"), withdrawn_at="2026-10-24"),
                dict(advisory("GHSA-abcd-2345-eeee", "ordinary-lib"), summary="MCP server permissions")]
        result = feeds.collect_intelligence(lambda u: catalog() if u == feeds.KEV_PRIMARY else rows, NOW)
        self.assertEqual(result["feeds"]["github_reviewed"]["status"], "ok")
        self.assertEqual(len(result["signals"]), 3)
        signal = next(s for s in result["signals"] if s["id"] == GHSA)
        self.assertEqual(signal["aliases"], [CVE])
        self.assertEqual(signal["matched_kev_ids"], [CVE])
        self.assertEqual(signal["packages"][0]["affected_range"], "< 1.0.1")
        self.assertEqual(signal["url"], "https://github.com/advisories/" + GHSA)
        self.assertNotIn("NEVER_EMIT", json.dumps(result))
        self.assertNotIn("untrusted.invalid", json.dumps(result))

    def test_mirror_and_independent_coverage(self):
        def transport(url):
            if url == feeds.KEV_MIRROR:
                return catalog()
            raise OSError("SECRET_TOKEN")
        result = feeds.collect_intelligence(transport, NOW)
        self.assertEqual(result["feeds"]["cisa_kev"]["origin"], "CISA mirror")
        self.assertEqual(result["feeds"]["github_reviewed"]["status"], "unavailable")
        self.assertEqual(result["signals"][0]["id"], CVE)
        self.assertNotIn("SECRET_TOKEN", json.dumps(result))

    def test_older_kev_can_corroborate_an_advisory(self):
        old = catalog()
        old["vulnerabilities"][0]["dateAdded"] = "2026-04-01"
        result = feeds.collect_intelligence(lambda u: old if u == feeds.KEV_PRIMARY else [advisory()], NOW)
        self.assertEqual(len(result["signals"]), 1)
        self.assertEqual(result["signals"][0]["matched_kev_ids"], [CVE])

    def test_uncertain_and_malformed_sources_do_not_report_healthy(self):
        bad_kev = dict(catalog(), count=2)
        def transport(url):
            if url == feeds.KEV_PRIMARY:
                return bad_kev
            return [{"ghsa_id": "bad"}, dict(advisory(), vulnerabilities="unexpected")]
        result = feeds.collect_intelligence(transport, NOW)
        self.assertEqual(result["feeds"]["cisa_kev"]["status"], "partial")
        self.assertEqual(result["feeds"]["github_reviewed"]["status"], "partial")

    def test_page_splits_and_marks_saturated_single_day(self):
        queries = []
        row_a, row_b = advisory(), advisory("GHSA-abcd-2345-bbbb")
        def transport(url):
            if url == feeds.KEV_PRIMARY:
                return catalog()
            first, last = parse_qs(urlsplit(url).query)["modified"][0].split("..")
            queries.append((first, last))
            return [row_a, row_b] if first <= "2026-10-20" <= last else []
        with patch.object(feeds, "PAGE_SIZE", 2):
            result = feeds.collect_intelligence(transport, NOW)
        self.assertIn(("2026-10-20", "2026-10-20"), queries)
        self.assertEqual(result["feeds"]["github_reviewed"]["status"], "partial")
        self.assertEqual(result["feeds"]["github_reviewed"]["checked"], 2)
        self.assertEqual(result["feeds"]["github_reviewed"]["gaps"], ["page cap 2026-10-20"])

    def test_failing_primary_and_empty_mirror_flag_unavailable(self):
        result = feeds.collect_intelligence(lambda u: {} if u in (feeds.KEV_PRIMARY, feeds.KEV_MIRROR) else [], NOW)
        self.assertEqual(result["feeds"]["cisa_kev"]["status"], "unavailable")
        self.assertEqual(result["feeds"]["github_reviewed"]["status"], "ok")
        self.assertEqual(result["signals"], [])


if __name__ == "__main__":
    unittest.main()
