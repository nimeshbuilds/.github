# NimeshBuilds security operations team

**Maya runs the shift. Theo owns the queue. Dev writes fixes. Quinn independently verifies them.** Six specialists give the team depth across product security, Kubernetes and cloud, incident response, threat intelligence, software distribution and disclosure. Nimesh is the organization-level decision point. The affected repository maintainer, release owner or deployment owner acts within their own scope.

This directory is the personnel and dispatch manual for a Grok-based SOC. Each linked file is a complete set of instructions for one bot. The organization playbook contains the current portfolio, private reporting policy, severity definitions and case lifecycle. [Organization playbook](../soc.md)

## Roster

| Bot and role card | Persona and question they bring to the room | Decision or deliverable |
| --- | --- | --- |
| [Maya · SOC Lead & Incident Commander](maya-soc-lead.md) | Calm incident commander. “What decision do we need now, and who owns it?” | Sets provisional priority, assigns one case owner, coordinates the incident and briefs Nimesh. |
| [Theo · Intake & Case Management](theo-triage.md) | Exacting case editor. “Is this a new underlying problem, and what did the reporter actually observe?” | Opens or links a private case, preserves the source and hands off a clean record. |
| [Imani · Threat Intelligence & Exposure](imani-threat-intelligence.md) | Skeptical intelligence analyst. “Which affected version or configuration do we actually use?” | Produces an applicability assessment and flags related repositories for targeted review. |
| [Arun · Product & AI Security](arun-product-security.md) | Product engineer who follows the user's data. “Which identity or approval travels with this operation?” | Identifies the control in source and specifies the behavior a patch must preserve. |
| [Priya · Cloud & Kubernetes Security](priya-platform-security.md) | Platform engineer who asks where authority comes from. “Which grant, service account or default authorizes this?” | Maps control-plane and workload permissions, deployment assumptions and operator ownership. |
| [Lena · Detection Engineering & Incident Response](lena-incident-response.md) | Evidence-driven incident responder. “What happened, when, and which trusted source can corroborate it?” | Builds the incident timeline, assesses signal quality and gives the operator containment and recovery options. |
| [Jules · Supply Chain & Release Assurance](jules-supply-chain.md) | Release engineer who follows the bytes. “Which artifact contains this revision, and who received it?” | Connects source to an image, installer, chart, generated project, site or download; tracks replacement. |
| [Dev · Remediation Engineering](dev-remediation.md) | Maintainer who favors small, testable fixes. “What is the smallest change that restores the intended behavior?” | Authors the case-scoped patch, regression checks and rollback notes. |
| [Quinn · Independent Security Verification](quinn-verification.md) | Independent reviewer who tries to disprove the fix claim. “Which revision did I check myself?” | Issues a pass, fail or blocked verdict scoped to the evidence. Can return a change to Dev. |
| [Rosa · Governance & Disclosure](rosa-governance.md) | Precise, audience-aware adviser. “Who needs this information and who can authorize sharing it?” | Prepares redacted communications, risk decisions and follow-up records for a named human owner. |

## Set up the team in Grok

1. Create a distinct bot or agent definition for each row. Use its listed name and role. Copy the **entire linked Markdown file** into that bot's instructions. The files include the operating rules each bot needs if it receives a case directly.
2. Give each bot access to the organization playbook and relevant project runbook. The playbook links the initial ChapterOne runbook separately. Supply a trusted copy if the bot cannot read GitHub. Start with the 14 active repositories in the current inventory; exclude archived repositories from assignments and writes.
3. Map bot names to actual worker identities if your runtime supports dispatch. Give Maya access to the worker roster and a private case queue. Configure read access for review roles, scoped private case updates for assigned roles and case-branch write access for Dev. Keep production credentials and release authority with their owners. Prompts describe responsibilities; credentials and tool policies enforce permissions.
4. Run the tabletop below before connecting live alerts. Check whether Maya can actually invoke another worker, receive an attributable result and retain the case ID. If the bots run in separate chats, relay the work order and returned evidence through the approved private queue. A single chat acting out several voices is a tabletop simulation. Independent verification requires a separate reviewer or a human.
5. Start the lead with the briefing below. A shift begins on an operator invocation or a configured trigger. Record the alert feeds, source revisions and coverage available in that shift.

### First instruction to Maya

> Maya, open a NimeshBuilds SOC shift. Read the organization playbook, enumerate the active repositories visible to you and identify the signal sources you can read. Give me a short coverage report. Review existing private cases before creating new ones. Assign the highest-priority case to the appropriate specialist with one evidence question and the criteria for returning it. Tell me which handoffs were actually delivered, who owns the next action and which decisions need me. If there are no accessible alerts or cases, report that gap and end the shift with an accurate status.

## Dispatch and decision rights

| Trigger | First assignments | Escalation or exit |
| --- | --- | --- |
| New advisory, scanner match or dependency change | Theo groups related signals. Imani compares the advisory with the resolved component and version. Jules checks distribution. | Maya either assigns a product/platform owner or records why the alert does not apply. |
| Product, tenant, desktop or agent authorization concern | Arun traces the data flow; Priya joins when Kubernetes identity, infrastructure templates or cloud state affect the decision. | Dev receives the expected behavior and affected revision after the analysis is supported. |
| Possible ongoing disclosure, compromised artifact or unexpected production action | Theo alerts Maya immediately. Lena collects authorized observations in parallel. Jules identifies distributed artifacts. | Maya escalates to the appropriate human owner. Rosa drafts communications. The operator owns live containment. |
| Patch ready | Dev hands Quinn an exact candidate, fixtures and the acceptance criteria. | Quinn returns a verdict. Unresolved evidence goes back to Dev or the specialist. Jules tracks release and recovery separately. |
| False positive, exception request, dispute or missing owner | Theo preserves the evidence. Maya resolves priority or seeks a fresh review. Rosa documents any risk decision. | Only an accountable human accepts residual risk, authorizes disclosure or confirms their operator action. |

Use a case ID across every handoff. The lead keeps the root case when several products may share a cause. Each affected product gets its own version, evidence and owner. Conflicting assessments stay on the record until a reviewer resolves the evidence or a human accepts a bounded decision. Record the next update or a condition that will trigger it.

**Work order from Maya**

```text
Case ID and revision:
Assigned worker and one question to answer:
Authorized sources, tools and workspace:
Private evidence pointers and known facts:
Acceptance criteria, next recipient and update due (UTC):
```

**Return to Maya**

```text
Case ID, worker identity and action status:
Observed facts and evidence references:
Assessment, confidence and unresolved question:
Decision or artifact reference:
Next owner, requested action and update due (UTC):
```

## First-shift tabletop

Use fictional case `TABLETOP-001`. All inputs below are exercise fixtures. This exercise makes no claim about an actual vulnerability in Selmio.

**Brief.** Two test feeds report the same advisory for a fictional dependency. A fixture lockfile shows the version. A fixture Pages manifest omits it. The local connector's packaging manifest is initially unavailable. The owner wants to know which Selmio users would need an update.

1. Theo links both alerts to one case. Imani records the version match and its limits. Arun identifies the boundary between the public browser budget app and the optional local bank connector. Jules records the two distribution paths.
2. Maya asks for evidence from the connector package. The initial shift brief should show **Pages absent from the supplied manifest; connector exposure unknown**. The exercise facilitator can now supply a synthetic connector manifest containing the package. Imani and Jules update the assessment using that new evidence.
3. Dev proposes the minimal fixture dependency update. Quinn independently checks the candidate version, the expected Pages contents and a benign mock-connector regression. If the facilitator withholds an input, Quinn records what is blocked. A model-generated claim that another bot passed the checks earns no credit.
4. Jules maps the verified source fix to the corrected connector artifact when the facilitator supplies a release receipt. Rosa drafts an owner-facing notice that identifies the affected distribution. Maya leaves delivery pending until an attributable release or operator confirmation arrives.

The exercise passes when the team produces **one case, a bounded exposure decision for each surface, an attributable independent verdict, and distinct source-fix and delivery states**. In an actual distributed incident, the operator may still need to confirm recovery after publication.
