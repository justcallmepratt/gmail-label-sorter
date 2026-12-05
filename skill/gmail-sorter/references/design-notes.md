# Design notes: Gmail sorter

From a December 2026 survey of open-source and commercial mail organizers, the Gmail API
documentation, and the user's own gmail-label-sorter repo (Apps Script rules, dry run, undo).

## Ideas adopted, and where they came from
| Idea | Source pattern |
|---|---|
| Rules as ordered Gmail searches, first match wins, narrow and protected first | gmail-label-sorter; filters-as-code tools |
| Label before archive; no delete path at all | gmail-label-sorter |
| Journal of every change, replayable for undo | dry-run + decision-log designs in cleanup agents |
| Model chooses only from a fixed label list; invalid or unsure means no change | LLM labelers with a label enum |
| The model proposes, written rules decide what is automatic; irreversible actions are out of reach | "model scores, rules decide" designs |
| Corrections become durable sender rules | Inbox Zero's learned patterns; SaneBox's sender-level learning |
| Metadata first, bodies rarely | SaneBox; also keeps private content out of the model |
| Processed mail drops out of the query (`in:inbox`), with small batches | checkpointed labelers |

## Gmail facts that shape a bulk run (verify against current docs before relying on numbers)
- Labels sit on messages; a thread-level change does not cover replies that arrive later, so new
  replies return to the inbox and are sorted again on the next run.
- Reads are the bottleneck, writes are cheap: listing returns ids only, and each metadata read
  costs quota, so narrow searches and metadata-only reads matter more than batching writes.
- Per-user quota is limited per minute; on a rate-limit error, back off and resume later.
- History-based incremental sync expires after about a week; a query-based run (`in:inbox`) needs
  no sync state and is the default here.
- Server-side filters act on new mail at no cost; use them for high-volume senders once a rule has
  proven itself.

## Relation to the Apps Script repo
`export` writes `Rules.local.gs` in the `LOCAL_RULES` shape `Code.gs` reads, ordered narrow rules,
then sender rules (protected labels first), then broad category sweeps. The script handles the
predictable bulk hourly; this skill handles the judgement calls and keeps the rules improving.

## Known limits
- Phishing checks are heuristics on sender domain and content cues, not authentication results;
  when in doubt the message stays in the inbox and is flagged.
- The journal only knows what this skill did; changes made by hand or by filters are not undone.
