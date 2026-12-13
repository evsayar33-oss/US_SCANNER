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

if __name__=="__main__":unittest.main()
