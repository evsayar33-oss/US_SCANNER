import base64,hashlib,json,unittest
from datetime import datetime,timezone,timedelta
from unittest.mock import patch
import fsi_discovery as d
import fsi_peer_learning as p

NOW=datetime(2026,12,14,tzinfo=timezone.utc)

def envelope(raw,path):
    return {"size":len(raw),"path":path,"encoding":"base64",
            "sha":hashlib.sha1(f"blob {len(raw)}\0".encode()+raw).hexdigest(),
            "content":base64.b64encode(raw).decode()}

def source_reader(doc,*,bad_checkpoint=False):
    raw=base64.b64decode(doc["content"])
    cp={"schema":"fsi.checkpoint.v1","latest":{"bytes":len(raw),"sha256":"0"*64 if bad_checkpoint else hashlib.sha256(raw).hexdigest()}}
    def reader(url):
        if "/git/ref/heads/" in url:return {"object":{"sha":"a"*40}}
        assert url.endswith("?ref="+"a"*40)
        if "/latest.json" in url:return doc
        if "/checkpoint.json" in url:return envelope(json.dumps(cp).encode(),"checkpoint.json")
        raise AssertionError(url)
    return reader

def fixture(recipe,verdict="NO_PASS",stamp=NOW):
    report={"schema":"FSI_BIST_1","research_only":True,"trade_authorized":False,"research_scope":"FUNDAMENTAL_ONLY","asof":stamp.isoformat(),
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
        candidates,status=p.collect("bist_scanner",NOW,source_reader(doc))
        self.assertEqual(status["status"],"SOURCE_VERIFIED")
        self.assertEqual(len(candidates),1)
        self.assertEqual(candidates[0]["recipe"]["direction"],-r["direction"])
        self.assertNotIn("development_results",candidates[0])
        self.assertEqual(candidates[0]["proof"]["blob_sha"],doc["sha"])
        for bad in ({**doc,"sha":"0"*40},fixture(r,stamp=NOW+timedelta(days=1)),
                    fixture(r,stamp=NOW-timedelta(days=8))):
            self.assertEqual(p.collect("bist_scanner",NOW,source_reader(bad))[0],[])
    def test_nonfundamental_or_invalid_recipe_is_rejected(self):
        r=d.generated(1);r["conditions"]=[{"feature":"rsi","method":"above","threshold":.1}]
        r["id"]=d.recipe_id(r)
        self.assertEqual(p.collect("bist_scanner",NOW,source_reader(fixture(r)))[0],[])
    def test_native_admission_dedup_without_source_outcome(self):
        r=d.generated(123)
        candidates,_=p.collect("bist_scanner",NOW,source_reader(fixture(r,"POSITIVE_EXPLORATORY")))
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
        candidates,status=p.collect("bist_scanner",NOW,source_reader(doc))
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


    def test_peer_feedback_retains_lineage_and_requires_mature_local_development(self):
        r=d.generated(123)
        candidates,_=p.collect("bist_scanner",NOW,source_reader(fixture(r,"POSITIVE_EXPLORATORY")))
        state={};d.evaluate(state,peer_candidates=candidates);s=state["discovery"]
        self.assertIn(r["id"],s["peer_lineage"])
        s["cycle"]=46
        h=str(r["horizon"])
        state["fundamental_shock_outcomes"]={"fundamental:discovery:"+r["id"]:{h:{
            "development":{"paired":40,"days":{str(i):1 for i in range(20)},"issuers":{str(i):1 for i in range(8)},
                "paired_up":30,"paired_down":30,"peer_up":10,"peer_down":10}}}}
        d.evaluate(state)
        out=d.peer_feedback_frontier(s)
        self.assertEqual(len(out),1)
        self.assertEqual(out[0]["source_rule"],r["id"])
        self.assertTrue(s["peer_lineage"][r["id"]]["direct"])
        self.assertTrue(any(v["recipe"].get("parent")==r["id"] and rid in s["peer_lineage"]
                            for rid,v in s["event_active"].items()))
        self.assertFalse(any(v["recipe"].get("parent")==r["id"] for v in d.observed_peer_designs(s)))
        d.evaluate(state)
        self.assertEqual(len(s["peer_feedback"]),1)

    def test_feedback_never_admits_unknown_original_or_copies_peer_outcomes(self):
        original=d.generated(123)
        child=d.mutation(original,"horizon","peer_development")
        doc=fixture(original);report=json.loads(base64.b64decode(doc["content"]))
        report["discovery"]["recent"]=[]
        report["discovery"]["peer_feedback_frontier"]=[{"recipe":child,"source_rule":original["id"],"source_peer":"US_SCANNER",
            "development_results":{"status":"NO_PASS","paired_windows":40,"distinct_days":20,
            "distinct_issuers":8,"shock_rate_uplift":-.1},"research_only":True,"trade_authorized":False}]
        raw=json.dumps(report).encode()
        doc.update(size=len(raw),sha=hashlib.sha1(f"blob {len(raw)}\0".encode()+raw).hexdigest(),
                   content=base64.b64encode(raw).decode())
        candidates,status=p.collect("bist_scanner",NOW,source_reader(doc))
        self.assertEqual(status["feedback_challengers"],1)
        self.assertNotIn("development_results",candidates[0])
        state={};d.evaluate(state,peer_candidates=candidates);s=state["discovery"]
        self.assertEqual(s["peer_learning"]["admitted"],0)
        s["seen"][original["id"]]=1
        d.evaluate(state,peer_candidates=candidates)
        self.assertEqual(s["peer_learning"]["admitted"],1)
        self.assertNotIn("fundamental_shock_outcomes",state)
        self.assertEqual(s["event_active"][candidates[0]["recipe"]["id"]]["observations"],0)


    def test_exact_checkpoint_mismatch_and_pinned_provenance(self):
        doc=fixture(d.generated(123))
        self.assertEqual(p.collect("bist_scanner",NOW,source_reader(doc,bad_checkpoint=True))[0],[])
        candidates,status=p.collect("bist_scanner",NOW,source_reader(doc))
        self.assertEqual(status["state_commit"],"a"*40)
        self.assertEqual(candidates[0]["proof"]["summary_sha256"],status["summary_sha256"])
        self.assertEqual(status["transport"],"PINNED_GITHUB_API")

    def test_public_git_transport_then_api_fallback(self):
        doc=fixture(d.generated(123))
        expected=p.api_snapshot("bist_scanner",source_reader(doc))
        with patch.object(p,"raw_snapshot",side_effect=OSError("public raw unavailable")),patch.object(p,"api_snapshot",return_value=expected) as fallback:
            candidates,status=p.collect("bist_scanner",NOW)
            self.assertTrue(candidates)
            fallback.assert_called_once()
            self.assertEqual(status["state_commit"],"a"*40)
        with patch.object(p,"raw_snapshot",return_value=(*expected[:-1],"PINNED_PUBLIC_GIT_RAW")),patch.object(p,"api_snapshot") as fallback:
            candidates,status=p.collect("bist_scanner",NOW)
            self.assertTrue(candidates)
            self.assertEqual(status["transport"],"PINNED_PUBLIC_GIT_RAW")
            fallback.assert_not_called()

if __name__=="__main__":unittest.main()
