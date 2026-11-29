# NimeshBuilds SOC watch

The portfolio collector inspects the active public repositories owned by `nimeshbuilds`, including this repository. It discovers their current default branches. Archived repositories are excluded. The collector reads source and metadata, never checks out or executes application code, and has no merge, deployment or alert-dismissal function. Maya assigns case work through the [SOC roster](../team/README.md).

## What runs

| Signal | Input and decision |
| --- | --- |
| GitHub Actions | Nora checks each active workflow's observed default-branch runs, latest completion and a known failure behind a queued run. She compares observed revisions with the current head. An intentionally manual or release-only workflow may have no default-branch run. |
| Dependabot | With the appropriate permission, Nora counts open alerts by severity and scope. Independently, she checks observed Actions runs on exact heads of open Dependabot PRs. Successful runs alone do not establish that all required checks passed or that a release is safe. |
| Emerging vulnerabilities | Amir checks additions to CISA's Known Exploited Vulnerabilities catalog and updated GitHub-reviewed advisories over a rolling seven UTC dates. AI package and topic filters cover selected agent frameworks, tool integrations and MCP. CISA's official mirror is a fallback. A new entry triggers an applicability review. Previously undisclosed flaws can precede both feeds. |
| Agent and workflow configuration | The static rules flag explicit unsafe approval settings, unencrypted remote MCP connections and selected privileged workflow patterns. Each signal identifies the rule and revision for review. The Git reader inspects eligible text blobs and skips symlinks, submodules, build output, fixtures and vendored code. |
| Dependencies in source | The collector recognizes selected npm, pnpm, Go and Python manifests. For reviewed AI advisories it joins package identities to observed declarations or lockfile versions. Imani checks the affected range, Jules checks packaging, and the operator confirms deployment before declaring exposure. |
| Underground reporting | Vera's separate private SOC watch checks credible indexed reporting for the exact organization or a canonical active repository. It corroborates claims against owner-held evidence. A licensed intelligence provider is an additional source once its approved alert metadata is connected. The GitHub collector itself does not crawl underground sites. |
| Detection, hunting and control validation | Eli owns testable detection rules. Sana investigates time-bounded defensive hypotheses using authorized records. Remy conducts design reviews and benign, isolated control tests. Lena coordinates operational evidence. Their writeups record available telemetry and the exact limits of each conclusion. |

## Operation

The [portfolio watch workflow](../../.github/workflows/soc-watch.yml) requests a run at minute 17 of each UTC hour, and can also run on demand or when collector files change on `main`. GitHub controls scheduling and runner availability. Use the run timestamp to detect gaps. The private SOC shift should flag a missing or failed heartbeat after two scheduled intervals and continue collecting from independently available sources. Product build workflows and release gates remain under their repository owners.

The public Actions summary and `soc-coverage` artifact contain collection time, repository count and coverage totals. `ok` means that channel was read within its documented bounds. `partial`, `unavailable` and `not_observed` are distinct from a successful zero-result read. Look at the individual source rows in a private report before drawing conclusions. A public heartbeat deliberately omits vulnerability counts, case details, project findings and file locations.

Two optional inputs support restricted evidence. Configure them only in the trusted collector repository or an approved private runner.

- **`SOC_DEPENDABOT_READ_TOKEN`** is a GitHub Actions secret for fine-grained repository access with **Dependabot alerts: Read** on the monitored repositories. The collector sends it only to their official alert endpoints. Without permission, affected repositories report unavailable coverage. Open dependency PR metadata remains a separate source. [Action secrets](https://github.com/nimeshbuilds/.github/settings/secrets/actions) · [GitHub alert permissions](https://docs.github.com/en/rest/dependabot/alerts#list-dependabot-alerts-for-a-repository)
- **`SOC_REPORT_PUBLIC_KEY`** is an Actions variable containing the SOC recipient's ASCII-armored OpenPGP **public** encryption key. If present, the workflow uploads a seven-day `soc-private-encrypted` artifact. Keep the matching private key with the authorized recipient. Without this option the runner discards its private report when the job finishes. For local use, save a fresh report in a restricted workspace using the command below. [Action variables](https://github.com/nimeshbuilds/.github/settings/variables/actions)

The private report contains revision-pinned source findings, advisory candidates, per-repository health counts and feed limitations. Use the private GitHub Security view for alert IDs, remediation metadata and the current dismissal state. If the private case system is unavailable, give the operator a redacted handoff through the existing private conversation. Public issues are inappropriate for undisclosed findings.

## Run and verify

Use a trusted checkout of this collector, Python 3.11+, Linux and Git 2.49+. Git uses an isolated temporary bare repository to read public source. The authenticated API token is kept out of Git subprocesses. The local report path must be new, and its enclosing directory must be private. For example, in a private workspace:

```sh
python3 -m unittest discover -s bot/watch -p 'test_*.py'
umask 077
python3 bot/watch/watch.py --private-report "./soc-$(date -u +%Y%m%dT%H%M%SZ).json"
```

The GitHub API uses a scoped `GITHUB_TOKEN` when available. Anonymous runs can hit a lower rate limit. Large files, unsupported formats, retrieval errors, feed limits and missing permissions reduce coverage. The reader samples up to 40 active workflows and 50 open Dependabot PR heads per repository. It marks potentially truncated alert, PR and advisory pages. Source reads are bounded to 1,200 eligible files and 24 MiB of selected text per repo, with limits of 1 MiB per source file and 2 MiB per dependency manifest. Source observations apply to the recorded commit.

## Handoff from finding to fix

Theo deduplicates the case. Maya selects a specialist and one owner. Nora or Amir distinguishes an actionable finding from an unavailable input. Dev prepares a scoped fix on an approved branch or private advisory fork and records the baseline, regression, compatibility and rollback checks. Quinn independently checks the exact candidate revision, including normal user behavior and the applicable access boundary. Jules identifies the corrected artifact. A release or deployment owner confirms rollout. A passing scanner run cannot close those milestones.

[GitHub Actions scheduling](https://docs.github.com/en/actions/reference/workflows-and-actions/events-that-trigger-workflows#schedule) · [CISA KEV data](https://github.com/cisagov/kev-data) · [GitHub-reviewed advisories](https://github.com/advisories) · [Threat hunting and validation roles](../team/README.md)
