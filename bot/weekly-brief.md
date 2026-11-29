# NimeshBuilds SOC Week in Review

**Deliverable.** Maya produces one private, playable edition of **NimeshBuilds SOC Week in Review** as an MP4 for Nimesh and the authorized SOC audience. Deliver the file in the requesting user's private ChatGPT task or conversation with a short period label and the decisions that need attention. A script, dashboard URL or proposed storyboard leaves delivery outstanding. Keep case records, recordings and unpublished weekly inputs out of public repositories, releases, issues and Pages.

## Reporting window

The private delivery is scheduled for Sunday evening around 19:00 Chicago time. The reporting week ends Sunday at **18:00 America/Chicago**. Use the previous Sunday at 18:00 inclusive through the selected Sunday at 18:00 exclusive. Calculate both boundaries as Chicago calendar dates with a time-zone-aware clock, then convert each to UTC for queries. Never subtract a fixed number of UTC hours; daylight-saving transition weeks can contain 167 or 169 hours. If rendering is delayed, retain the scheduled cutoff. Use the local end date as the edition key. A rerun updates that edition and labels any material correction.

Use the time the event occurred for weekly activity. Record late-arriving evidence separately from the event time. An event exactly at the cutoff belongs to the next edition. Take open and blocked counts as of the cutoff. Carry unresolved work forward with the same private case ID, last verified state, owner and next decision. A case opened earlier and released this week is a release outcome this week; it is not a newly opened case.

Look for the private shift ledger named `NimeshBuilds-SOC-activity-YYYY-MM-DD.json`, with the local cutoff date. Merge evidence by stable event ID and cross-check source receipts. Mark an inaugural or partial coverage period explicitly.

## Collect and reconcile

Use the private case queue, authorized source records, read-only CI and Dependabot receipts, the SOC watch and owner-confirmed release or recovery evidence available to the shift. Review each active repository's coverage and exclude archives. For each source retain the observation window, last successful collection, access status and revision or receipt where relevant. Redact before submitting evidence to a model or renderer. Record a source outage, inaccessible alerts or an unverifiable delivery as unknown. A quiet accessible feed can support a zero only for that feed and window.

| Contributors | Evidence Maya requests |
| --- | --- |
| **Theo, Imani, Amir and Vera** | Deduplicated case activity, advisory applicability, emerging AI signals and the status of authorized passive external coverage. |
| **Lena, Eli and Sana** | Confirmed incident milestones, tested detection changes, hunt conclusions and remaining telemetry gaps. |
| **Arun, Priya and Remy** | Product or infrastructure control decisions and the scope of benign control validation. |
| **Dev, Nora, Quinn and Jules** | Fixed revision, independent regression verdict, pipeline and dependency health, delivered artifact or owner-confirmed rollout. |
| **Rosa and Maya** | Redaction and disclosure decisions, documented risk owners, carryover and the next decision for Nimesh. |

Reconcile by case ID before counting. Keep newly opened, independently verified, released, recovered and still open as distinct measures. One case may reach several milestones; never add those milestone counts into a headline total. A verified patch still awaiting release remains visible in the carryover. If the worker registry or private queue is unavailable, use the evidence actually readable and record which worker or source could not be consulted.

## Shape the video

1. **Executive decision.** Open with the most important decision Nimesh needs to make. If none is due, lead with the most consequential verified outcome and its scope.
2. **Outcomes and application reliability.** Describe what changed and who is affected in approved language. State whether the fix was independently verified, delivered or confirmed in use. Identify skipped compatibility checks and any open rollback decision.
3. **Threats and detection.** Cover material advisory, agent-control, hunt or detection changes. Distinguish candidate signals, supported exposure and actual observed incidents. Explain one meaningful visibility gap.
4. **Pipeline health.** Cover Actions outcomes and Dependabot visibility. Distinguish a failing check, an incomplete check, an open alert, and an update awaiting review. Use an aggregate or general description where exact figures could identify a sensitive case.
5. **Next week.** End with the highest-priority carryover, accountable role, required decision and next update. In a low-activity week, report observed coverage and uncertainty. Do not invent an incident to fill time.

Use the same approved facts for narration and on-screen text. Avoid raw identifiers, credentials, private repo paths, specific undisclosed defects, customer or learner information, internal hostnames, case URLs, raw logs and confidential vendor terms. Keep restricted source pointers in the private case system. Public identifiers are usable only when pairing them with organization details has been approved. Prefer aggregate counts or neutral case aliases. If small counts would identify an individual or confidential event, use a qualitative description.

## Optional GrowthManager editorial advice

Maya can consult **GrowthManager** only when that named recipient is positively resolved in an authorized integration and the approved private channel is available. The purpose is editorial feedback on clarity, pacing and visuals. The request contains sanitized themes and approved wording. Access to case evidence, credentials or the weekly video is unnecessary. Never substitute another recipient or publish the material externally.

| Request from Maya | Expected response |
| --- | --- |
| Edition key and intended private audience | Matching edition key |
| Objective, already approved themes and factual claims, proposed order and approximate duration | Up to three suggestions for ordering, pacing, plain language or layout |
| Redaction constraints and decisions already reserved for the SOC | Any clarity concern and the exact text it applies to |

Make at most one request per edition. Set a 15-minute editorial cutoff from dispatch, bounded by the remaining delivery window. Continue preparing the approved edit while waiting. If GrowthManager is unconnected, unresolved, unavailable or late, Maya proceeds with her own edit. Record actual status and any receipt privately. Maya decides which suggestions to use, rejects unsupported claims or requests for sensitive information, and gives no suggestion the status of a SOC finding.

## Review, render and deliver

Before rendering, match every number, comparison, case state and decision with the reconciled private record. Ask Rosa for review when approved wording or privacy boundaries are unclear. Omit an unresolved sensitive detail and tell Nimesh privately what decision it needs. The video may still cover the remaining verified facts.

Render the approved narration and scenes to a single MP4 in the private task workspace. Keep text legible on a phone, use captions or an equivalent on-screen account of the narration, and avoid sensitive background images or metadata. Validate the decoded file and check duration, video and audio streams, first and final frames, caption layout and narration alignment. Listen for missing or clipped audio. Record the file digest and edition key in the private delivery record.

Attach or link the actual MP4 in the authorized private ChatGPT conversation. Verify the file reference resolves to that edition before marking it delivered. An unavailable renderer or private delivery surface leaves the edition pending; retain the approved material, record the specific failure and safely retry against the same edition key. A status note may explain a delay, but it does not complete the video delivery.

## Reproducible production

Prepare the sanitized JSON outside Git. Use this minimal example for the input shape. Its data are fictional.

```json
{
  "title": "NimeshBuilds SOC Week in Review",
  "window_start": "2026-11-22",
  "window_end": "2026-11-29",
  "coverage": "Tabletop only; Sunday 18:00 to Sunday 18:00 Chicago time",
  "chapters": [{
    "title": "A patch awaits release",
    "narration": "In this exercise, independent review passed. The release owner has not yet published the corrected artifact.",
    "timeline": [
      {"label": "Verified", "detail": "Independent checks passed"},
      {"label": "Pending", "detail": "Release confirmation"}
    ],
    "sources": [{"type": "Exercise", "ref": "Tabletop case 001"}]
  }]
}
```

Each chapter has a title, narration, one visual family (metrics, timeline or bullets) and short evidence references. Use event counts for the stated window and label snapshots with their cutoff. Keep the reporting window and actual evidence coverage distinct. The renderer accepts inclusive calendar date labels for presentation; use the exact time boundaries in `coverage` and in the underlying queries. The artifact name should include the edition's local end date. An early launch preview carries a separate preview label.

```sh
python3 bot/video/render.py private-brief.json weekly-soc.mp4 --captions weekly-soc.srt --voice required
ffprobe -v error -show_streams -show_format weekly-soc.mp4
```

Use a trusted private host with Python, Pillow, FFmpeg, an installed supported typeface, and an offline voice. Verify the delivery reference after the MP4 is saved. Confirm narration, caption timing, readable frames, duration and playback before sending. [Video renderer](video/render.py) · [SOC lead](team/maya-soc-lead.md)
