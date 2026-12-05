#!/usr/bin/env python3
"""Rule file, run journal and undo plan for the gmail-sorter skill. Standard library only.

The mailbox is only ever touched through the Gmail connector; this script keeps the bookkeeping
honest: it validates the rules, records every change before/after it happens, turns the journal
into an undo plan, promotes senders the model keeps classifying the same way into fixed rules,
and exports the rules in the shape the gmail-label-sorter Apps Script (Code.gs) expects.

  init      write a starter gmail_rules.json
  check     validate a rules file (order, protected labels, forbidden operators)
  log       append one change to the journal (JSONL)
  summary   counts for a run (or all runs)
  undo      print the undo plan for a run: which threads to put back, which labels to remove
  learn     suggest sender rules from journal entries the model decided
  export    write Rules.local.gs for the Apps Script sorter
"""
from __future__ import annotations

import argparse
import json
import re
import sys
import time
from collections import Counter, defaultdict

PROTECTED_DEFAULT = ["Security", "Finance", "Government", "Legal", "Medical"]
ALLOWED_ACTIONS = {"label", "archive", "star", "action"}
FORBIDDEN_IN_QUERY = re.compile(r"\b(in:(trash|spam)|is:(trash|spam))\b", re.I)
STARTER = {
    "version": 1,
    "action_label": "@Action",
    "protected_labels": PROTECTED_DEFAULT,
    "archive_protected": False,
    "rules": [
        {"label": "Security", "query": 'subject:("verification code" OR "security alert" OR "password reset")', "star": True},
        {"label": "Finance", "query": 'subject:("payment due" OR "statement is ready")', "action": True},
        {"label": "Receipts", "query": 'subject:(receipt OR "order confirmation" OR invoice) -category:promotions'},
        {"label": "Social", "query": "category:social"},
        {"label": "Shopping", "query": "category:promotions"},
    ],
    "senders": {},
}


def load(path):
    with open(path, encoding="utf-8") as fh:
        return json.load(fh)


def check(cfg):
    """Return a list of problems; empty means the rules are safe to run."""
    problems = []
    rules = cfg.get("rules", [])
    protected = set(cfg.get("protected_labels", PROTECTED_DEFAULT))
    first_broad = None
    for i, r in enumerate(rules):
        where = f"rule {i + 1} ({r.get('label', '?')})"
        if not r.get("label") or not r.get("query"):
            problems.append(f"{where}: needs both label and query")
            continue
        q = r["query"]
        if "in:inbox" in q.lower():
            problems.append(f"{where}: leave out in:inbox, the skill adds it")
        if FORBIDDEN_IN_QUERY.search(q):
            problems.append(f"{where}: must not search trash or spam")
        unknown = set(r) - {"label", "query", "star", "action", "archive", "note"}
        if unknown:
            problems.append(f"{where}: unknown keys {sorted(unknown)}")
        broad = bool(re.fullmatch(r"\s*category:\w+\s*", q))
        if broad and first_broad is None:
            first_broad = i
        if first_broad is not None and not broad and r["label"] in protected and i > first_broad:
            problems.append(f"{where}: protected label comes after a broad category rule (rule {first_broad + 1}); move it up")
    for dom, label in cfg.get("senders", {}).items():
        if not re.fullmatch(r"[a-z0-9.-]+\.[a-z]{2,}", dom):
            problems.append(f"sender '{dom}': use a bare lower-case domain such as example.com")
        if not label:
            problems.append(f"sender '{dom}': no label")
    return problems


def read_journal(path):
    rows = []
    try:
        with open(path, encoding="utf-8") as fh:
            for line in fh:
                line = line.strip()
                if line:
                    rows.append(json.loads(line))
    except FileNotFoundError:
        pass
    return rows


def cmd_init(a):
    with open(a.rules, "x", encoding="utf-8") as fh:
        json.dump(STARTER, fh, indent=2)
    print(f"wrote {a.rules}")
    return 0


def cmd_check(a):
    problems = check(load(a.rules))
    for p in problems:
        print("PROBLEM:", p)
    print("RESULT:", "FAIL" if problems else "PASS")
    return 1 if problems else 0


def cmd_log(a):
    acts = [x for x in a.actions.split(",") if x]
    bad = set(acts) - ALLOWED_ACTIONS
    if bad:
        print(f"refused: {sorted(bad)} are not allowed actions (only {sorted(ALLOWED_ACTIONS)})", file=sys.stderr)
        return 2
    if "archive" in acts and not a.label:
        print("refused: a thread is never archived without a label", file=sys.stderr)
        return 2
    row = {"ts": time.strftime("%Y-%m-%dT%H:%M:%S"), "run": a.run, "thread": a.thread, "label": a.label,
           "actions": acts, "by": a.by, "sender": (a.sender or "").lower(), "subject": (a.subject or "")[:120],
           "confidence": a.confidence}
    with open(a.journal, "a", encoding="utf-8") as fh:
        fh.write(json.dumps(row, ensure_ascii=False) + "\n")
    return 0


def cmd_summary(a):
    rows = [r for r in read_journal(a.journal) if not a.run or r["run"] == a.run]
    by_label, by_source = Counter(r["label"] for r in rows), Counter(r["by"].split(":")[0] for r in rows)
    print(f"{len(rows)} threads changed" + (f" in run {a.run}" if a.run else ""))
    print("archived:", sum("archive" in r["actions"] for r in rows), " flagged for action:", sum("action" in r["actions"] for r in rows),
          " starred:", sum("star" in r["actions"] for r in rows))
    print("by label:", dict(by_label.most_common()))
    print("decided by:", dict(by_source))
    return 0


def cmd_undo(a):
    rows = [r for r in read_journal(a.journal) if r["run"] == a.run]
    if not rows:
        print(f"no journal entries for run {a.run}")
        return 1
    plan = [{"thread": r["thread"], "return_to_inbox": "archive" in r["actions"], "remove_label": r["label"],
             "remove_action_label": "action" in r["actions"], "unstar": "star" in r["actions"]} for r in reversed(rows)]
    json.dump(plan, sys.stdout, indent=1)
    print(f"\n{len(plan)} threads; apply newest first: add INBOX back, then remove the labels this run added.", file=sys.stderr)
    return 0


def cmd_learn(a):
    cfg = load(a.rules)
    known = set(cfg.get("senders", {}))
    seen = defaultdict(Counter)
    for r in read_journal(a.journal):
        dom = r.get("sender", "").rsplit("@", 1)[-1]
        if dom and r["by"].startswith("model"):
            seen[dom][r["label"]] += 1
    out = []
    for dom, c in seen.items():
        label, n = c.most_common(1)[0]
        total = sum(c.values())
        if dom not in known and total >= a.min and n / total >= a.agree and not re.search(r"(gmail|yahoo|outlook|hotmail|icloud|proton)\.", dom + "."):
            out.append({"domain": dom, "label": label, "threads": total, "agreement": round(n / total, 2)})
    out.sort(key=lambda x: -x["threads"])
    json.dump(out, sys.stdout, indent=1)
    print(f"\n{len(out)} senders the model filed the same way at least {a.min} times; show them to the user before adding to 'senders'.", file=sys.stderr)
    return 0


def cmd_export(a):
    cfg = load(a.rules)
    problems = check(cfg)
    if problems:
        print("fix the rules first:", *problems, sep="\n  ", file=sys.stderr)
        return 1
    rules = [{k: r[k] for k in ("label", "query", "star", "action") if r.get(k)} for r in cfg["rules"]]
    by_label = defaultdict(list)
    for dom, label in sorted(cfg.get("senders", {}).items()):
        by_label[label].append(dom)
    protected = cfg.get("protected_labels", PROTECTED_DEFAULT)
    sender_rules = [{"label": label, "query": "from:(" + " OR ".join(doms) + ")"} for label, doms in by_label.items()]
    sender_rules.sort(key=lambda r: r["label"] not in protected)
    broad = [r for r in rules if re.fullmatch(r"\s*category:\w+\s*", r["query"])]
    narrow = [r for r in rules if r not in broad]
    ordered = narrow + sender_rules + broad  # sender rules run before the broad category sweeps
    body = ",\n".join("  " + json.dumps(r, ensure_ascii=False) for r in ordered)
    with open(a.out, "w", encoding="utf-8") as fh:
        fh.write("// Generated by the gmail-sorter skill. Git-ignored on purpose: it names your senders.\n"
                 "var LOCAL_RULES = [\n" + body + "\n];\n")
    print(f"wrote {a.out} with {len(ordered)} rules")
    return 0


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="cmd", required=True)
    p = sub.add_parser("init"); p.add_argument("rules"); p.set_defaults(fn=cmd_init)
    p = sub.add_parser("check"); p.add_argument("rules"); p.set_defaults(fn=cmd_check)
    p = sub.add_parser("log"); p.add_argument("journal"); p.add_argument("--run", required=True); p.add_argument("--thread", required=True)
    p.add_argument("--label", default=""); p.add_argument("--actions", required=True, help="comma list of: label,archive,star,action")
    p.add_argument("--by", required=True, help="rule:<n>, sender:<domain>, model, or user"); p.add_argument("--sender"); p.add_argument("--subject")
    p.add_argument("--confidence", type=float); p.set_defaults(fn=cmd_log)
    p = sub.add_parser("summary"); p.add_argument("journal"); p.add_argument("--run"); p.set_defaults(fn=cmd_summary)
    p = sub.add_parser("undo"); p.add_argument("journal"); p.add_argument("--run", required=True); p.set_defaults(fn=cmd_undo)
    p = sub.add_parser("learn"); p.add_argument("journal"); p.add_argument("--rules", required=True)
    p.add_argument("--min", type=int, default=3); p.add_argument("--agree", type=float, default=1.0); p.set_defaults(fn=cmd_learn)
    p = sub.add_parser("export"); p.add_argument("rules"); p.add_argument("--out", default="Rules.local.gs"); p.set_defaults(fn=cmd_export)
    a = ap.parse_args(argv)
    return a.fn(a)


if __name__ == "__main__":
    sys.exit(main())
