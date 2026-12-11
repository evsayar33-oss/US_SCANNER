import unittest
from datetime import datetime, timezone, timedelta
from fsi_ownership import values, catalog, active_rules, rule_ids, register_cycle, extra_targets, ingest, due_targets, overview
from fsi import fresh_state

NOW=datetime(2026,12,11,18,tzinfo=timezone.utc)
class OwnershipTests(unittest.TestCase):
    def test_no_inference_from_missing_or_split(self):
        self.assertEqual(values({"floatShares":10}),{})
        self.assertNotIn("nonfloat_proxy",values({"floatShares":200,"sharesOutstanding":100}))
        prev={"floatShares":20,"sharesOutstanding":100}
        v=values({"floatShares":40,"sharesOutstanding":200},prev)
        self.assertNotIn("float_contraction",v)
        self.assertNotIn("shares_expansion",v)
        self.assertAlmostEqual(values({"floatShares":10,"sharesOutstanding":100},prev)["float_contraction"],.5)

    def test_all_liquidity_and_no_duplicate(self):
        s=fresh_state("2026-12-11")
        snaps={"A":{"structure":{"floatShares":10,"sharesOutstanding":100,"heldPercentInsiders":.8}}}
        f={"A":{"turnover":1e9},"B":{"turnover":9e8}}
        rec=register_cycle(s,snaps,[],[],f,["B"],NOW,"2026-12-11")
        self.assertEqual(len(rec),1)
        p=next(iter(s["pending"].values()))
        self.assertFalse(p["low_liquidity"]);self.assertTrue(p["ownership_scope"])
        self.assertTrue(p["exit_research"]);self.assertEqual(p["controls"],["B"])
        self.assertEqual(register_cycle(s,snaps,[],[],f,["B"],NOW,"2026-12-11"),[])
        self.assertTrue(overview(s)["registered_rule_definitions"])
        self.assertEqual(due_targets(s,[],2),["A","B"])

    def test_rotation_and_source_identity(self):
        all_rules=set(catalog())
        visited={r for cycle in range(1,100) for r in active_rules(cycle)}
        self.assertEqual(all_rules,visited)
        self.assertNotEqual(rule_ids({"nonfloat_proxy":.9},1,"A"),rule_ids({"nonfloat_proxy":.9},1,"B"))
        s=fresh_state("2026-12-11")
        ingest(s,"A","YAHOO",{"nonfloat_proxy":.9},NOW)
        self.assertEqual(extra_targets(s,["A","B"],[],NOW),["A"])
        self.assertEqual(extra_targets(s,["A","B"],[],NOW+timedelta(days=46)),[])

    def test_structured_sec(self):
        from fsi_ownership_source import parse_xml
        self.assertEqual(parse_xml('<doc><percentOfClass>24</percentOfClass><percentOfClass>24</percentOfClass></doc>',"SCHEDULE 13D"),{"largest_reported_owner":.24})
        xml='<ownershipDocument><nonDerivativeTransaction><transactionCoding><transactionCode>P</transactionCode></transactionCoding><transactionAmounts><transactionShares><value>500</value></transactionShares></transactionAmounts><ownershipNature><directOrIndirectOwnership><value>D</value></directOrIndirectOwnership></ownershipNature></nonDerivativeTransaction></ownershipDocument>'
        self.assertEqual(parse_xml(xml,"4"),{"buy_shares":500})
        self.assertEqual(parse_xml(xml.replace("<transactionCode>P","<transactionCode>A"),"4"),{})
        with self.assertRaises(ValueError):parse_xml('<!DOCTYPE doc><doc/>',"4")

    def test_high_liquidity_forward_shock_settles(self):
        from fsi_engine import settle
        from test_fsi import dates,bars
        ds=dates(150)
        s=fresh_state(ds[70])
        now=datetime.fromisoformat(ds[80]+"T12:00:00+00:00")
        register_cycle(s,{"A":{"structure":{"floatShares":10,"sharesOutstanding":100}}},[],[],
            {"A":{"turnover":1e9},"B":{"turnover":1e9}},["B"],now,ds[80])
        measured=settle(s,{"A":bars(ds,83),"B":bars(ds)},bars(ds),ds,ds[90])
        self.assertTrue(measured)
        self.assertTrue(any(r["ownership_rule_ids"] for r in measured))
        self.assertTrue(any(k.startswith("fundamental:ownership_supply:") for k in s["fundamental_shock_outcomes"]))
        self.assertTrue(all(r["entry"]>ds[80] for r in measured))
