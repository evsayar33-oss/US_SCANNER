import unittest
from fsi_focus import observe, plan, record, report

class FocusTests(unittest.TestCase):
    def test_fair_focus_and_exploration(self):
        names = [str(i) for i in range(40)]
        state = {"coverage": {s: {"low_liquidity_session": "2026-12-10"} for s in names[:20]},
                 "pending": {"p": {"symbol": "25", "low_liquidity": True}}}
        seen = set()
        explored = set()
        for _ in range(20):
            p = plan(state, names, "2026-12-11", 12)
            self.assertEqual(len(set(p["symbols"])), 12)
            self.assertEqual(len(p["target"])+len(p["pending"]), 9)
            self.assertEqual(len(p["exploration"]), 3)
            self.assertIn("25", p["pending"])
            seen.update(p["target"])
            explored.update(p["exploration"])
            record(state, p)
        self.assertEqual(seen, set(names[:20]))
        self.assertTrue(set(names[20:])-{"25"} <= explored)

    def test_dynamic_membership_and_unknown(self):
        state = {"coverage": {"A": {"low_liquidity_session": "2026-12-01"}}}
        observe(state["coverage"], {"A":{"turnover":200},"B":{"turnover":10}},100,"2026-12-11")
        p = plan(state, ["A","B","C","D"], "2026-12-11", 4)
        self.assertEqual(p["target"], ["B"])
        observe(state["coverage"], {"B":{"turnover":200}},None,"2026-12-12")
        self.assertEqual(report(state, ["A","B","C","D"], "2026-12-12", p)["pool_after"],1)
        self.assertEqual(plan(state, ["A","B","C","D"], "2026-12-22", 4)["pool_size"],0)

    def test_bootstrap_and_empty(self):
        state = {}
        self.assertEqual(plan(state, [], None, 12)["symbols"], [])
        p = plan(state, list("ABCDEF"), None, 3)
        self.assertEqual(p["exploration"],list("ABC"))
        record(state,p)
        self.assertEqual(plan(state,list("ABCDEF"),None,3)["symbols"],list("DEF"))
