"""Synthetic negative controls for measurement bookkeeping, never product results."""
from collections import Counter
import copy
import hashlib
import json
from pathlib import Path
import sys
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "tools"))
import sigma_perf_guard as g


def sha(s):
    return hashlib.sha256(s.encode()).hexdigest()


def fake(spec):
    ids = {x+"_sha256": sha(spec["case_id"]+x) for x in ("input", "context", "reference_wire")}
    wire = None if spec["operation"].endswith("from_wire") else ids["reference_wire_sha256"]
    return dict(spec, **ids, results=[
        dict(ids, client=c, artifact_sha256=sha(c), status="PASS", verdict=True, exit_code=0,
             attempts=1, warmups=2, backend_used=spec["backend"], operation=spec["operation"],
             wire_sha256=wire, lot=1, elapsed_ns=1000) for c in spec["order"]])


class Guard(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.matrix = g.read()[0]
        cls.plan = list(g.schedule(cls.matrix, "H1"))
        cls.spec = next(x for x in cls.plan if x["operation"] == "hash_reader")

    def test_schedule(self):
        self.assertEqual(len(self.plan), 3108)
        self.assertEqual(len({(p["cell_id"],p["repeat"]) for p in self.plan}), 3108)
        counts = Counter((p["cell_id"], i, c) for p in self.plan for i,c in enumerate(p["order"]))
        self.assertEqual(len(counts), 74*49)
        self.assertEqual(set(counts.values()), {6})
        self.assertNotEqual(self.plan, list(g.schedule(self.matrix, "H2")))

    def test_shared_inputs(self):
        old = {x["cell_id"]:x["case_id"] for x in self.matrix["blocks"] if not x["repetition"]}
        self.assertEqual({x["cell_id"]: x["case_id"] for x in self.plan if not x["repeat"]}, old)
        self.assertNotEqual(g.DOMAIN, self.matrix["input_domain"])

    def test_rank_and_margins(self):
        self.assertEqual(g.rank(), 9)
        rows = [dict.fromkeys(g.CLIENTS, 1000) for _ in range(g.N)]
        for row in rows[:9]:
            row["D1"] = 1100
        self.assertEqual(g.score(rows)["A/D1"]["screen"], "HOLD")
        rows[8]["D1"] = 1000
        self.assertEqual(g.score(rows)["D0/D1"]["screen"], "CLEAR")
        self.assertIn("slower_than_original", g.score(rows)["A/D1"]["reasons"])
        rows[0]["D1"] = 100000
        self.assertEqual(g.score(rows)["A/D1"]["screen"], "HOLD")
        with self.assertRaises(ValueError):
            g.score(rows[:-1])

    def test_primary_bootstrap(self):
        rows = [dict(A=200 if i%2 else 100, D1=100) for i in range(g.N)]
        lo,hi = g.primary_interval("H1", "seed-test", rows)
        self.assertTrue(1 < lo < 2**0.5 < hi < 2)
        self.assertEqual(g.primary_interval("H1", "equal", [rows[0]]*g.N), [1,1])

    def test_reject_bad_evidence(self):
        for key,bad in (("verdict",False), ("lot",2), ("elapsed_ns",0), ("elapsed_ns",True),
                        ("warmups",0), ("wire_sha256",None), ("attempts",2), ("status","FAIL"),
                        ("input_sha256",sha("other")), ("backend_used","other"), ("exit_code",3),
                        ("artifact_sha256","invalid"), ("client","unexpected")):
            with self.subTest(key=key):
                row = fake(self.spec)
                row["results"][0][key] = bad
                with self.assertRaises(ValueError):
                    g.check_block(self.spec,row,{},{},{})

    def test_no_drift(self):
        row = fake(self.spec)
        identities, lots, cases = {}, {}, {}
        g.check_block(self.spec,row,identities,lots,cases)
        for key in ("case_id","order","domain","repeat"):
            with self.assertRaises(ValueError):
                g.check_block(self.spec,dict(row, **{key:None}),identities,lots,cases)
        other = copy.deepcopy(row)
        other["results"][0]["artifact_sha256"] = sha("changed")
        with self.assertRaises(ValueError):
            g.check_block(self.spec,other,identities,lots,cases)

    def test_full_screen_only(self):
        def generate():
            for s in self.plan:
                yield json.dumps(fake(s))
        report = g.evaluate(self.matrix, "H1", generate())
        self.assertEqual(report["screen"], "CLEAR")
        self.assertFalse(report["authorizes_default"])
        self.assertEqual(sum(map(len, report["scores"].values())), 444)
        with self.assertRaises(ValueError):
            g.evaluate(self.matrix, "H1", iter([]))

    def test_one_losing_route_blocks(self):
        def generate():
            for s in self.plan:
                row = fake(s)
                if s["cell_id"] == self.spec["cell_id"]:
                    next(r for r in row["results"] if r["client"]=="C1")["elapsed_ns"] *= 2
                yield json.dumps(row)
        report = g.evaluate(self.matrix, "H1", generate())
        self.assertEqual(report["screen"], "HOLD")
        self.assertEqual(len(report["blocked_pairs"]), 2)


if __name__ == "__main__":
    unittest.main()
