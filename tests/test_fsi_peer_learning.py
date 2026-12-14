import base64,hashlib,json,unittest
from datetime import datetime,timezone,timedelta
from unittest.mock import patch
import fsi_discovery as d
import fsi_peer_learning as p

NOW=datetime(2026,12,14,tzinfo=timezone.utc)

def fixture(recipe,verdict="NO_PASS",stamp=NOW):
    report={"schema":"FSI_BIST_1","research_only":True,"trade_authorized":False,"asof":stamp.isoformat(),
            "discovery":{"version":d.VERSION,"research_scope":"FUNDAMENTAL_ONLY","trade_authorized":False,
            "recent":[{"recipe":recipe,"development_results":{"status":verdict,"paired_windows":40,
            "shock_rate_uplift":-.1 if verdict=="NO_PASS" else .1}}]}}
    raw=json.dumps(report).encode()
    return {"size":len(raw),"path":"latest.json","encoding":"base64",
            "sha":hashlib.sha1(f"blob {len(raw)}\0".encode()+raw).hexdigest(),
            "content":base64.b64encode(raw).decode()}

class PeerTests(unittest.TestCase):
    def test_hash_scope_clock_and_failure_reversal(self):
        r=d.generated(123)
        doc=fixture(r)
        candidates,status=p.collect("bist_scanner",NOW,lambda _:doc)
        self.assertEqual(status["status"],"SOURCE_VERIFIED")
        self.assertEqual(len(candidates),1)
        self.assertEqual(candidates[0]["recipe"]["direction"],-r["direction"])
        self.assertNotIn("development_results",candidates[0])
        self.assertEqual(candidates[0]["proof"]["blob_sha"],doc["sha"])
        for bad in ({**doc,"sha":"0"*40},fixture(r,stamp=NOW+timedelta(days=1)),
                    fixture(r,stamp=NOW-timedelta(days=8))):
            self.assertEqual(p.collect("bist_scanner",NOW,lambda _:bad)[0],[])
    def test_nonfundamental_or_invalid_recipe_is_rejected(self):
        r=d.generated(1);r["conditions"]=[{"feature":"rsi","method":"above","threshold":.1}]
        r["id"]=d.recipe_id(r)
        self.assertEqual(p.collect("bist_scanner",NOW,lambda _:fixture(r))[0],[])
    def test_native_admission_dedup_without_source_outcome(self):
        r=d.generated(123)
        candidates,_=p.collect("bist_scanner",NOW,lambda _:fixture(r,"POSITIVE_EXPLORATORY"))
        state={}
        receipts=d.evaluate(state,peer_candidates=candidates)
        s=state["discovery"]
        self.assertEqual(len(receipts),d.BUDGET)
        self.assertEqual(s["peer_learning"]["admitted"],1)
        self.assertEqual(s["event_active"][r["id"]]["observations"],0)
        self.assertFalse(s["event_active"][r["id"]]["transfer"]["trade_authorized"])
        self.assertNotIn("fundamental_shock_outcomes",state)
        d.evaluate(state,peer_candidates=candidates)
        self.assertEqual(s["peer_learning"]["admitted"],0)


    def test_observed_frontier_is_design_only_and_local(self):
        r=d.generated(123)
        doc=fixture(r)
        report=json.loads(base64.b64decode(doc["content"]))
        report["discovery"]["recent"]=[]
        report["discovery"]["observed_peer_designs"]=[{"recipe":r,"observed_matches":2,
            "status":"OBSERVED_DESIGN_OUTCOME_NOT_EVALUATED","research_only":True,"trade_authorized":False}]
        raw=json.dumps(report).encode()
        doc.update(size=len(raw),sha=hashlib.sha1(f"blob {len(raw)}\0".encode()+raw).hexdigest(),
                   content=base64.b64encode(raw).decode())
        candidates,status=p.collect("bist_scanner",NOW,lambda _:doc)
        self.assertEqual(status["eligible_recent"],0)
        self.assertGreaterEqual(status["observed_design_challengers"],1)
        self.assertTrue(all(x["proof"]["source_outcome_evaluated"] is False for x in candidates))
        self.assertTrue(all(x["recipe"]["id"]!=r["id"] for x in candidates))
        state={}
        d.evaluate(state,peer_candidates=candidates)
        s=state["discovery"]
        self.assertEqual(s["peer_learning"]["admitted"],1)
        transfers=[v for v in s["event_active"].values() if "transfer" in v]
        self.assertEqual(transfers[0]["observations"],0)
        transfers[0]["observations"]=1
        self.assertFalse(d.observed_peer_designs(s))
        self.assertNotIn("fundamental_shock_outcomes",state)

    def test_frontier_does_not_export_unobserved_or_transferred_rules(self):
        state={};s=d.init(state);r=d.generated(123)
        s["event_active"][r["id"]]={"recipe":r,"observations":0}
        self.assertFalse(d.observed_peer_designs(s))
        s["event_active"][r["id"]]["observations"]=3
        self.assertEqual(d.observed_peer_designs(s)[0]["observed_matches"],3)
        s["event_active"][r["id"]]["transfer"]={}
        self.assertFalse(d.observed_peer_designs(s))


    def test_peer_lineage_preserves_identity_and_blocks_return_after_mutation(self):
        r=d.generated(123)
        candidates,_=p.collect("bist_scanner",NOW,lambda _:fixture(r,"POSITIVE_EXPLORATORY"))
        state={};d.evaluate(state,peer_candidates=candidates);s=state["discovery"]
        imported=s["event_active"][r["id"]]["recipe"]
        self.assertIn("peer_lineage",imported)
        self.assertEqual(d.recipe_id(imported),r["id"])
        child=d.mutation(imported,"reverse","development_failure")
        self.assertEqual(child["peer_lineage"],imported["peer_lineage"])
        self.assertEqual(d.recipe_id(child),child["id"])
        self.assertIsNone(p.safe_recipe(child))
        # A local settlement-derived child and a reopened parent may no longer
        # have a direct transfer object; the recipe lineage still prevents echo.
        s["event_active"]={child["id"]:{"recipe":child,"observations":2},
                           imported["id"]:{"recipe":imported,"observations":3}}
        self.assertFalse(d.observed_peer_designs(s))

    def test_frontier_rotation_covers_all_offsets(self):
        s=d.init({})
        for i in range(24):
            r=d.generated(i)
            s["event_active"][r["id"]]={"recipe":r,"observations":1}
        seen=set()
        for cycle in range(24):
            s["cycle"]=cycle
            first=d.observed_peer_designs(s,limit=12)[0]["recipe"]["id"]
            seen.add(first)
        self.assertEqual(len(seen),24)

if __name__=="__main__":unittest.main()
