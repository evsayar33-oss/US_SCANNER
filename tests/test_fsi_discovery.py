import unittest
from fsi_discovery import *
from fsi_engine import register,retire_legacy_pending
class Discovery(unittest.TestCase):
    def test_canonical_fundamental_only(self):
        rs=[generated(i) for i in range(1100)]
        self.assertEqual(len({r["id"] for r in rs}),len(rs))
        self.assertEqual({len(r["conditions"]) for r in rs},{0,1,2,3,4})
        self.assertEqual({r["horizon"] for r in rs},set(HORIZONS))
        self.assertEqual({c["method"] for r in rs for c in r["conditions"]},set(METHODS))
        for r in rs:
            self.assertTrue(all(c["feature"] in EVENT_FEATURES for c in r["conditions"]))
            self.assertEqual(recipe_id({**r,"conditions":list(reversed(r["conditions"]))}),r["id"])
        with self.assertRaises(ValueError):generated(0,"price")
    def test_migration_and_no_price_generation(self):
        old={"version":"FSI_DISCOVERY_1","active":{"a":{}}}
        state={"discovery":old,"pending":{"a":{"family":"technical"}}}
        retire_legacy_pending(state);self.assertFalse(state["pending"]);self.assertIn("a",state["retired_pending"])
        receipts=evaluate(state);self.assertEqual(len(receipts),6)
        self.assertEqual(state["retired_discovery"]["FSI_DISCOVERY_1"],old)
        self.assertEqual(overview(state)["active_price"],0)
        self.assertTrue(all(r["recipe"]["lane"]=="event" for r in receipts))
    def test_price_invariance_and_missing(self):
        e={"id":"x","symbol":"ABC","family":"financial","tier":"reported_snapshot"}
        snap={"metrics":{"revenue":{"value":100,"qoq":.2,"yoy":.4}}}
        a=event_values(e,{"turnover":1,"z":1},snap,[e]);b=event_values(e,{"turnover":1e9,"z":-99},snap,[e])
        self.assertEqual(a,b);self.assertNotIn("price_z",a)
        self.assertAlmostEqual(a["revenue_growth_acceleration"],.2-(1.4**.25-1))
        r={"family":"financial","tier":"reported_snapshot","mode":"all","conditions":[{"feature":"revenue_yoy","method":"above","threshold":.2}]}
        self.assertTrue(event_matches(r,e,a));self.assertFalse(event_matches(r,e,{}))
        self.assertFalse(event_matches(r,{**e,"family":"technical"},a))
        self.assertFalse(event_matches(r,{**e,"tier":"market_proxy"},a))
    def test_fresh_inputs_and_scope(self):
        state={};s=init(state)
        r={"lane":"event","family":"financial","tier":"reported_snapshot","mode":"all","conditions":[{"feature":"revenue_yoy","method":"above","threshold":.2}],"horizon":3,"direction":1}
        r["id"]=recipe_id(r);s["event_active"][r["id"]]={"recipe":r,"observations":0}
        e={"id":"x","symbol":"ABC","family":"financial","tier":"reported_snapshot"}
        p={"horizons":[1],"low_liquidity":True}
        self.assertFalse(attach_event(state,e,None,p,[e],"2026-12-10"))
        snap={"metrics":{"revenue":{"yoy":.4}}}
        self.assertTrue(attach_event(state,e,None,p,[e],"2026-12-10",snap))
        self.assertIn("fundamental_rules",p);self.assertNotIn("price_rules",p)
        self.assertFalse(attach_event(state,e,None,{"low_liquidity":False},[e],"2026-12-10",snap))
    def test_alternatives(self):
        r=generated(2)
        children=[mutation(r,k) for k in ("reverse","horizon","method","relax","drop","family")]
        self.assertTrue(all(c and c["parent"]==r["id"] and c["id"]!=r["id"] for c in children))
        self.assertEqual(len({c["id"] for c in children}),len(children))
    def test_failure_mutation_uses_development_shock_not_returns(self):
        state={};s=init(state);r=generated(2);rid=r["id"]
        s["event_active"][rid]={"recipe":r,"created_cycle":0,"observations":40}
        s["seen"][rid]=1;s["cycle"]=44
        state["fundamental_shock_outcomes"]={"fundamental:discovery:"+rid:{str(r["horizon"]):{
            "development":{"paired":40,"days":{str(i):1 for i in range(20)},"issuers":{str(i):1 for i in range(8)},
                "paired_up":0,"paired_down":0,"peer_up":20,"peer_down":20},
            "issuer_holdout":{"paired":40,"paired_up":40,"paired_down":40}}}}
        receipt=evaluate(state)
        self.assertEqual(receipt[0]["status"],"DEVELOPMENT_NO_PASS")
        self.assertTrue(any(v["recipe"].get("parent")==rid for v in s["event_active"].values()))
    def test_positive_development_evolves_without_using_holdout(self):
        state={};s=init(state);r=generated(2);rid=r["id"]
        s["event_active"][rid]={"recipe":r,"created_cycle":0,"observations":40}
        s["seen"][rid]=1;s["cycle"]=44
        state["fundamental_shock_outcomes"]={"fundamental:discovery:"+rid:{str(r["horizon"]):{
            "development":{"paired":40,"days":{str(i):1 for i in range(20)},"issuers":{str(i):1 for i in range(8)},
                "paired_up":30,"paired_down":30,"peer_up":10,"peer_down":10},
            "issuer_holdout":{"paired":40,"paired_up":0,"paired_down":0}}}}
        receipt=evaluate(state)
        self.assertEqual(receipt[0]["development_results"]["status"],"POSITIVE_EXPLORATORY")
        self.assertIn(rid,set(s["event_waiting"])|set(s["event_active"]))
        children=[v["recipe"] for v in s["event_active"].values() if v["recipe"].get("parent")==rid]
        self.assertEqual(len(children),3)
        self.assertTrue(all(c["origin"]=="development_positive" and c["lane"]=="event" for c in children))
        self.assertEqual(s["cursor"],3)
        self.assertEqual(len({c["id"] for c in children}),3)
    def test_sparse_evidence_does_not_evolve(self):
        state={};s=init(state);r=generated(2);rid=r["id"]
        s["event_active"][rid]={"recipe":r,"created_cycle":0,"observations":1}
        s["seen"][rid]=1;s["cycle"]=44
        evaluate(state)
        self.assertFalse(s["mutations"])
        self.assertFalse(any(v["recipe"].get("parent")==rid for v in s["event_active"].values()))
    def test_saturated_mutation_queue_preserves_exact_children(self):
        from unittest.mock import patch
        state={};s=init(state);r=generated(2);rid=r["id"]
        s["event_active"][rid]={"recipe":r,"created_cycle":0,"observations":40}
        s["seen"][rid]=1;s["cycle"]=44
        state["fundamental_shock_outcomes"]={"fundamental:discovery:"+rid:{str(r["horizon"]):{
            "development":{"paired":40,"days":{str(i):1 for i in range(20)},"issuers":{str(i):1 for i in range(8)},
                "paired_up":30,"paired_down":30,"peer_up":10,"peer_down":10}}}}
        expected={c["id"] for k in ("horizon","relax","tighten","method","drop","mode","add")
                  if (c:=mutation(r,k,"development_positive"))}
        with patch("fsi_discovery.MAX_MUTATIONS",1):
            evaluate(state)
            self.assertTrue(s["deferred_mutations"])
            self.assertLessEqual(len(s["mutations"]),1)
            for _ in range(len(expected)+2):evaluate(state)
        self.assertTrue(expected.issubset(s["seen"]))
        self.assertFalse(s["deferred_mutations"])
        self.assertGreater(s["cursor"],0)

    def test_adaptive_queue_allocation_keeps_exploration_and_failure_lane(self):
        s=init({})
        s["mutations"]=[{"origin":"development_failure"}]*20+[{"origin":"development_positive"}]*2
        plan=admission_plan(s)
        self.assertEqual(plan.count("development_failure"),3)
        self.assertEqual(plan.count("development_positive"),1)
        self.assertEqual(plan.count(None),2)
        s["mutations"]=[{"origin":"development_positive"}]*10
        self.assertEqual(admission_plan(s).count(None),3)

    def test_waiting_reopen_does_not_repeat_measured_development(self):
        state={};s=init(state);r=generated(2);rid=r["id"]
        group={"paired":40,"days":{str(i):1 for i in range(20)},
               "issuers":{str(i):1 for i in range(8)},
               "paired_up":30,"paired_down":30,"peer_up":10,"peer_down":10}
        state["fundamental_shock_outcomes"]={"fundamental:discovery:"+rid:{str(r["horizon"]):{"development":group}}}
        def revisit():
            s["event_waiting"].pop(rid,None)
            s["event_active"][rid]={"recipe":r,"created_cycle":0,"observations":40}
            s["seen"][rid]=1;s["cycle"]=max(s["cycle"],44)
            return evaluate(state)[0]
        self.assertEqual(revisit()["development_memory"],"NEW_MEASURED_EVIDENCE")
        count_before=s["counts"]["development_positive"]
        self.assertEqual(revisit()["development_memory"],"UNCHANGED_MEASURED_EVIDENCE")
        self.assertEqual(s["counts"]["development_positive"],count_before)
        group["peer_up"]=11
        self.assertEqual(revisit()["development_memory"],"REVISED_OR_NONINCREASING_EVIDENCE")
        self.assertEqual(s["counts"]["development_positive"],count_before)
        group["paired"]=41
        self.assertEqual(revisit()["development_memory"],"NEW_MEASURED_EVIDENCE")
        self.assertEqual(s["counts"]["development_positive"],count_before+1)
        self.assertEqual(overview(state)["measured_development_recipes"],1)

    def test_not_fundamental_event_rejected(self):
        now="2026-12-10T12:00:00+00:00"
        e={"id":"x","symbol":"ABC","family":"technical","tier":"news_lead","published_at":now,"first_seen":now}
        self.assertFalse(register({},e,now,"2026-12-10",low=True))
        self.assertFalse(register({},dict(e,family="valuation",tier="market_proxy"),now,"2026-12-10",low=True))
if __name__=="__main__":unittest.main()
