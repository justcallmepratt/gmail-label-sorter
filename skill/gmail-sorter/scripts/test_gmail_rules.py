import contextlib, io, json, os, sys, tempfile, unittest
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import gmail_rules as g


def run(*argv):
    out, err = io.StringIO(), io.StringIO()
    with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
        rc = g.main(list(argv))
    return rc, out.getvalue(), err.getvalue()


class T(unittest.TestCase):
    def setUp(self):
        self.d = tempfile.mkdtemp()
        self.rules, self.j = os.path.join(self.d, "r.json"), os.path.join(self.d, "j.jsonl")
        run("init", self.rules)

    def test_starter_passes_and_bad_rules_fail(self):
        self.assertEqual(run("check", self.rules)[0], 0)
        cfg = g.load(self.rules)
        cfg["rules"].append({"label": "Finance", "query": "from:bank.example"})        # protected after broad sweep
        cfg["rules"].append({"label": "Junk", "query": "in:spam viagra"})
        cfg["rules"].append({"label": "X", "query": "in:inbox foo", "delete": True})
        json.dump(cfg, open(self.rules, "w"))
        rc, out, _ = run("check", self.rules)
        self.assertEqual(rc, 1)
        for needle in ("move it up", "trash or spam", "leave out in:inbox", "unknown keys"):
            self.assertIn(needle, out)

    def test_journal_refuses_unsafe_actions(self):
        self.assertEqual(run("log", self.j, "--run", "r1", "--thread", "t1", "--actions", "delete", "--by", "model")[0], 2)
        self.assertEqual(run("log", self.j, "--run", "r1", "--thread", "t1", "--actions", "archive", "--by", "model")[0], 2)
        self.assertFalse(os.path.exists(self.j))

    def test_undo_learn_export(self):
        for i in range(3):
            run("log", self.j, "--run", "r1", "--thread", f"t{i}", "--label", "Newsletters", "--actions", "label,archive",
                "--by", "model", "--sender", "News@Letters.Example", "--confidence", "0.9")
        run("log", self.j, "--run", "r1", "--thread", "t9", "--label", "Finance", "--actions", "label,action,star", "--by", "rule:2")
        run("log", self.j, "--run", "r2", "--thread", "t10", "--label", "Social", "--actions", "label,archive", "--by", "model", "--sender", "a@gmail.com")
        rc, out, _ = run("undo", self.j, "--run", "r1")
        plan = json.loads(out)
        self.assertEqual([p["thread"] for p in plan], ["t9", "t2", "t1", "t0"])
        self.assertFalse(plan[0]["return_to_inbox"]); self.assertTrue(plan[0]["unstar"]); self.assertTrue(plan[1]["return_to_inbox"])
        rc, out, _ = run("learn", self.j, "--rules", self.rules)
        self.assertEqual(json.loads(out), [{"domain": "letters.example", "label": "Newsletters", "threads": 3, "agreement": 1.0}])
        cfg = g.load(self.rules); cfg["senders"] = {"letters.example": "Newsletters", "bank.example": "Finance"}
        json.dump(cfg, open(self.rules, "w"))
        gs = os.path.join(self.d, "Rules.local.gs")
        self.assertEqual(run("export", self.rules, "--out", gs)[0], 0)
        text = open(gs).read()
        self.assertIn("var LOCAL_RULES = [", text)
        self.assertLess(text.index("bank.example"), text.index("letters.example"))      # protected senders first
        self.assertLess(text.index("letters.example"), text.index("category:social"))   # senders before broad sweeps
        self.assertIn("4 threads changed", run("summary", self.j, "--run", "r1")[1])


if __name__ == "__main__":
    unittest.main()
