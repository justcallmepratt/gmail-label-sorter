# Gmail Label Sorter

Apps Script rules that label and archive Gmail so the inbox stays empty. Dry run, undo, hourly trigger. Never deletes.

No live demo: it runs inside your own Google account. CI runs the unit tests for the skill's helper script; `Code.gs` itself has no automated tests yet.

[![Licence: MIT](https://img.shields.io/badge/licence-MIT-blue.svg)](LICENSE)

## Contents

- [Data and privacy](#data-and-privacy)
- [What and why](#what-and-why)
- [Quick start](#quick-start)
- [Claude skill](#claude-skill)
- [Architecture](#architecture)
- [Key decisions](#key-decisions)
- [Tech stack](#tech-stack)
- [Run it locally / deploy](#run-it-locally--deploy)
- [Testing and quality](#testing-and-quality)
- [Performance](#performance)
- [Services and terms](#services-and-terms)
- [Where to look](#where-to-look)
- [Limitations, what I learned, what's next](#limitations-what-i-learned-whats-next)
- [Licence](#licence)

## Data and privacy

- **What it reads:** threads in your inbox that match a rule's Gmail search. In `dryRun()` it also
  reads the subject of the first matching thread per rule and writes it to the Apps Script
  execution log. It does not read message bodies; for starred rules it loads the thread's
  messages only to star the newest one.
- **What it changes:** it adds a label (creating it if missing), optionally adds `@Action`,
  optionally stars the newest message, then archives the thread. Undo moves threads back to the
  inbox. There is no code that deletes, trashes, marks spam, sends, replies or forwards.
- **What it stores:** the IDs of the threads archived by the last live run, in Script Properties
  (keys `lastRun_0`, `lastRun_1`, ...), so `undoLastRun()` can reverse it. Your own rules, which
  name your senders, live in `Rules.local.gs` in your script project. That file is git-ignored.
- **External APIs:** none. The script calls only Gmail, Script Properties and triggers inside
  Google. No email content is sent to Claude or any other service. Claude is used only at setup
  time, through [`PROMPT.md`](PROMPT.md) in Claude Code, and that prompt allows inbox *metadata*
  only, with your agreement, and never changes mail.
- **OAuth scopes:** the repo has no `appsscript.json`, so Apps Script infers the scopes from the
  code when you first run it. Expect full Gmail access (`https://mail.google.com/`, needed to
  label, star and archive) and `https://www.googleapis.com/auth/script.scriptapp` (for the hourly
  trigger). Check the list on Google's consent screen before you approve it.

## What and why

Inbox zero without throwing anything away. An archived email is still in All Mail and under its
label, so sorting can be undone. Deleting can't, so the tool has no way to do it.

[`Code.gs`](Code.gs) holds a list of rules. Each rule is a label and a normal Gmail search:

```js
{ label: 'Security', query: 'subject:("verification code" OR "password reset")', star: true },
{ label: 'Shopping', query: 'category:promotions' }
```

Rules run top to bottom and a thread goes to the first rule that matches it. Mail that no rule
matches stays in the inbox. That is the signal to add a rule.

**Status: working MVP, not yet run against a live mailbox.** The approach was used on a real inbox
of about 52,000 threads in October 2026, with Gmail filters for the bulk and AI agents for the
judgment calls ([agent prompt](docs/agent-prompt.md)). `Code.gs` is that approach rewritten as a
small script anyone can run. It was checked against a mocked Gmail in Node, but that mock is not in
this repo. Start with `dryRun()`.

Alternatives checked in November 2026, and how this differs:

| Project | What it does | Difference |
|---|---|---|
| [gmailctl](https://github.com/mbrt/gmailctl) | Gmail filters as code, with tests | Filters new mail only; can also delete or forward |
| [Inbox Zero](https://github.com/elie222/inbox-zero) | AI rules, bulk archive, unsubscribe | Needs a server and an LLM; can delete, reply and send |
| [gmail-automata](https://github.com/ranmocy/gmail-automata) | Apps Script rules kept in a Sheet | Closest design; inactive since 2024 |
| [imapfilter](https://github.com/lefcha/imapfilter) | Lua rules over IMAP | IMAP fits Gmail labels awkwardly |

This script has no delete code at all, needs no server, and sorts mail already in the inbox as well
as new mail.

## Quick start

Copy-paste, no tools needed:

1. Open [script.google.com](https://script.google.com) and create a new project.
2. Replace the contents of `Code.gs` with [`Code.gs`](Code.gs) from this repo and save.
3. Optional: add a script file named `Rules.local` (Apps Script adds `.gs`) with
   `var LOCAL_RULES = [ ... ]` in the same shape as `RULES`, listing your own senders. Without it
   the example `RULES` are used.
4. Select `dryRun` in the function menu and click **Run**. Google asks for Gmail permission the
   first time.
5. Open the execution log. It says which rule set it used and, per rule, how many threads would
   move and one sample subject. Nothing has changed yet.
6. When the counts look right, run `sortInbox`. Check Gmail: the inbox has fewer threads and the
   rule labels (for example `Shopping`) appear in the sidebar holding the archived threads.
7. Changed your mind? Run `undoLastRun` to put exactly those threads back in the inbox.

Prefer help writing rules? Open this folder in Claude Code and say **"Follow PROMPT.md."**

## Claude skill

[`skill/gmail-sorter/`](skill/gmail-sorter) is a Claude skill for the part the script can't do: the
judgement calls. The script sorts what a Gmail search can describe; the skill works through what is
left, through Claude's Gmail connector, under the same rules (label, then archive; never delete,
send or mark spam).

| Piece | What it does |
|---|---|
| [`SKILL.md`](skill/gmail-sorter/SKILL.md) | The workflow: rules pass, judgement pass, what must stay visible, report, undo |
| [`scripts/gmail_rules.py`](skill/gmail-sorter/scripts/gmail_rules.py) | Validates the rules, journals every change, prints an undo plan for any run, suggests sender rules from repeated decisions, exports `Rules.local.gs` |
| [`references/agent-brief.md`](skill/gmail-sorter/references/agent-brief.md) | Brief for one background agent per label on a large backlog |
| [`references/design-notes.md`](skill/gmail-sorter/references/design-notes.md) | What was borrowed from other tools (surveyed December 2026) and the Gmail limits that matter |

The two halves share one rule shape. `python3 skill/gmail-sorter/scripts/gmail_rules.py export
gmail_rules.json` writes a `Rules.local.gs` that `Code.gs` reads, with narrow rules first, then
sender rules, then the broad category sweeps.

Unlike the script, the skill does send email metadata (sender, subject, snippet, and a body when
metadata can't settle it) to Claude, because Claude is doing the reading. Its rules file and
journal name your senders, so both are git-ignored.

**Status:** the helper script has unit tests that run in CI. The skill has not been run against a
live mailbox yet.

To use it, package the folder as a `.skill` file (zip it with `SKILL.md` inside `gmail-sorter/`) and
add it to Claude, or open this repo in Claude Code and ask it to follow `skill/gmail-sorter/SKILL.md`.

## Architecture

```mermaid
flowchart LR
  T["Hourly time trigger<br/>or manual run"] --> S["sortInbox() / dryRun()<br/>Code.gs"]
  R["Rules.local.gs<br/>or example RULES"] --> S
  S -- "search in:inbox per rule" --> G["Gmail"]
  S -- "1. add label, star, @Action<br/>2. archive" --> G
  S -- "archived thread IDs" --> P["Script Properties"]
  U["undoLastRun()"] --> P
  U -- "move back to inbox" --> G
```

No Claude or other external API sits in this path.

## Key decisions

- **Label, then archive, never delete.** If a run stops halfway, a thread is labeled and still in
  the inbox, never archived unlabeled.
- **Rules are Gmail searches, first match wins.** Anyone who can use Gmail search can write one;
  narrow rules go first so a broad `category:promotions` can't swallow bank mail.
- **Personal rules in a git-ignored file.** `Rules.local.gs` keeps your senders out of a public
  fork while `Code.gs` stays shareable.

There is no `docs/decisions/` folder.

## Tech stack

| Part | Why |
|---|---|
| Google Apps Script | Runs in your own Google account: no server, no stored credentials, free |
| `GmailApp` | Built-in Gmail service with search, labels, stars and archive |
| `PropertiesService` (Script Properties) | Small key-value store for the undo record |
| `ScriptApp` time-based trigger | Hourly sorting without a server |
| Claude Code + [`PROMPT.md`](PROMPT.md) (optional) | Turns a conversation about your senders into `Rules.local.gs` |

Runtime: the repo has no `appsscript.json`, so the project uses the default for new Apps Script
projects, the V8 runtime. The code is ES5-style and also runs on the legacy Rhino runtime.

## Run it locally / deploy

Apps Script code runs on Google's servers, not on your machine. To edit locally and push with
[clasp](https://github.com/google/clasp):

Prerequisites: Node.js, a Google account, and the Apps Script API turned on at
[script.google.com/home/usersettings](https://script.google.com/home/usersettings).

```sh
npm install -g @google/clasp
clasp login
clasp create --type standalone --title "Gmail Label Sorter"   # writes .clasp.json and appsscript.json
clasp push                                                     # uploads Code.gs (and Rules.local.gs if present)
```

`clasp create` writes a `.clasp.json` with your own script ID; it isn't secret, but it is yours, so
leave it out of commits to a public fork.

Then run the functions from the editor at [script.google.com](https://script.google.com):

| Function | What it does |
|---|---|
| `dryRun()` | Logs what would move. Changes nothing |
| `sortInbox()` | Labels, then archives |
| `installTrigger()` | Runs `sortInbox` every hour (replaces any existing one) |
| `removeTrigger()` | Stops the hourly run |
| `undoLastRun()` | Moves the last live run's threads back to the inbox and removes the trigger |
| `moveLabelBackToInbox('Shopping', 2)` | Moves up to 100 archived threads under a label, newer than 2 days, back to the inbox |

**API keys:** none. The script needs no key. If you ever add one, keep it in Script Properties
(**Project Settings > Script Properties**), never in code.

## Testing and quality

`Code.gs` has no automated tests. Its logic was checked by hand against a mocked Gmail in Node
(label-before-archive order, first-rule-wins, undo), but that mock isn't committed. The built-in
safety net is `dryRun()` before any live run, and `undoLastRun()` after one.

The skill's helper script has unit tests
([`test_gmail_rules.py`](skill/gmail-sorter/scripts/test_gmail_rules.py)): rule validation, refusal
of unsafe actions in the journal, undo order, sender suggestions and the `Rules.local.gs` export.
CI ([`tests.yml`](.github/workflows/tests.yml)) runs them on every push and pull request:

```sh
python -m unittest discover -s skill/gmail-sorter/scripts -p "test_*.py"
```

## Performance

No measured numbers for the script yet. The only real figure is from the original manual approach:
about 52,000 threads sorted in October 2026, mostly by Gmail filters. Each rule handles at most 100
inbox threads per run (`MAX_THREADS_PER_RULE`), so a large backlog takes several runs.

## Services and terms

- **Gmail and Apps Script:** free with a Google account, subject to
  [Apps Script quotas](https://developers.google.com/apps-script/guides/services/quotas), such as a
  6-minute limit per execution and a daily cap on total trigger runtime. Check that page for the
  current figures for your account type.
- **External APIs:** none, so no API cost.
- **Claude Code:** optional, only for setup; usage counts against your own Claude plan.

## Where to look

| Feature | File |
|---|---|
| Example rules and rule format | [`Code.gs`](Code.gs) (`RULES`) |
| Picking local vs example rules | [`Code.gs`](Code.gs) (`rules_`) |
| Sorting, dry run, label-before-archive | [`Code.gs`](Code.gs) (`run_`, `dryRun`, `sortInbox`) |
| Undo and its record | [`Code.gs`](Code.gs) (`undoLastRun`, `saveLastRun_`, `loadLastRun_`) |
| Broader undo per label | [`Code.gs`](Code.gs) (`moveLabelBackToInbox`) |
| Hourly trigger | [`Code.gs`](Code.gs) (`installTrigger`, `removeTrigger`) |
| Keeping your senders private | [`.gitignore`](.gitignore) |
| Guided setup with Claude | [`PROMPT.md`](PROMPT.md) |
| Prompt used for the original backlog | [`docs/agent-prompt.md`](docs/agent-prompt.md) |
| Claude skill for the judgement calls | [`skill/gmail-sorter/`](skill/gmail-sorter) |
| Rules check, journal, undo plan, export | [`skill/gmail-sorter/scripts/gmail_rules.py`](skill/gmail-sorter/scripts/gmail_rules.py) |

## Limitations, what I learned, what's next

**Limitations**

- Neither the script nor the skill has been run against a live mailbox yet; `Code.gs` has no automated tests.
- At most 100 threads per rule per run, and Apps Script quotas cap how much one account can do a day.
- Undo only covers the last live run that matched something. `moveLabelBackToInbox` is broader and
  can also bring back mail you archived yourself.
- Undo leaves the labels and stars it added.
- No `appsscript.json`, so scopes and runtime are inferred rather than pinned.
- With an empty inbox, urgent mail needs another way to be seen: star it, use `@Action`, or use
  Gmail's Multiple Inboxes to show unread mail from a few labels.

**What I learned** (from sorting the real backlog)

- Agents are slow for bulk work: one thread per call. Filters did the volume; agents did the
  sorting that needed reading.
- Archived threads vanish from `in:inbox`, so a saved page token goes stale after each batch.
  Every batch restarts from the first page.
- Rules need corrections from the owner. The taxonomy took a few rounds.
- Order matters: a broad rule will swallow narrow mail unless it runs last.
- Sorting surfaces phishing. Reading sender domains closely turned up lookalike emails, which were
  kept so they could be reported.

**What's next**

- A weekly review queue of unmatched senders with a suggested label.
- The skill now covers two earlier items for mail it handles: a journal of every action with undo
  for any run, and sender rules learned from repeated decisions. The script still only undoes its
  last run.
- Run the skill on a live mailbox and record the results here.
- Ideas to borrow: gmailctl's rule tests, Inbox Zero's learned sender patterns, gmail-automata's
  error label for threads that fail mid-run.
- Commit an `appsscript.json` to pin the runtime and scopes.

## Licence

MIT. See [LICENSE](LICENSE).
