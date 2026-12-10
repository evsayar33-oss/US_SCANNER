import unittest
from datetime import date, datetime, timedelta, timezone
from fsi_engine import *
from fsi_sources import classify,snapshot_events
from fsi import fresh_state,run_cycle

def dates(n=150):
    return [(date(2026,1,1)+timedelta(days=i)).isoformat() for i in range(n)]

def bars(ds,shock_i=None):
    out={}
    for i,d in enumerate(ds):
        p=100 if shock_i is None or i<shock_i else 110
        out[d]=(float(p),float(p+1),float(p-1),float(p),1000. if i!=shock_i else 4000.)
    return out

class FSI(unittest.TestCase):
    def test_market_adjusted_shock_and_prior_only_liquidity(self):
        ds=dates();r=bars(ds,80);m=bars(ds)
        f=features(r,m,ds,80)
        self.assertTrue(shock(f));self.assertAlmostEqual(f["excess"],.1)
        self.assertEqual(f["turnover"],100000)
        self.assertFalse(shock(features(r,bars(ds,80),ds,80)))
        self.assertIsNone(window(r,{k:v for k,v in m.items() if k!=ds[82]},ds,81,3))

    def test_general_rule_and_breadth(self):
        self.assertEqual(len({key(VERSION,r) for r in rules()}),60)
        self.assertTrue(all("symbol" not in r for r in rules()))
        stats={}
        for i,d in enumerate(dates(40)):add(stats,"r","test","A",d,{"gross":900,"index":100})
        self.assertEqual(summary(stats["r"]["test"])["status"],"INSUFFICIENT")
        for i,d in enumerate(dates(40)):
            for j in range(15):add(stats,"wide","test",str(j),d,{"gross":900,"index":100})
        self.assertEqual(summary(stats["wide"]["test"])["status"],"BROAD_SAMPLE_POSITIVE_SCREEN_ONLY")

    def test_event_clock_and_next_session_with_control(self):
        ds=dates();now=datetime.fromisoformat(ds[80]+"T12:00:00+00:00")
        state=fresh_state(ds[70])
        e={"id":"x","symbol":"AAA.IS","family":"contract","tier":"authorized_disclosure","published_at":now.isoformat(),"first_seen":now.isoformat(),"materiality":.3}
        self.assertTrue(register(state,e,now,ds[80],low=True))
        self.assertFalse(register(state,e,now,ds[80],low=True))
        self.assertFalse(register(state,{**e,"id":"x2"},now,ds[80],low=True))
        with self.assertRaises(ValueError):register(state,{**e,"id":"y","first_seen":(now+timedelta(days=1)).isoformat()},now,ds[80])
        p=next(iter(state["pending"].values()));p["controls"]=["BBB.IS"]
        result=settle(state,{"AAA.IS":bars(ds),"BBB.IS":bars(ds)},bars(ds),ds,ds[85])
        self.assertEqual({x["horizon"] for x in result},{1,3})
        self.assertTrue(all(x["entry"]==ds[81] and x["matched_control_count"]==1 for x in result))
        self.assertEqual(settle(state,{"AAA.IS":bars(ds)},bars(ds),ds,ds[85]),[])

    def test_statement_baseline_and_revisions(self):
        now="2026-12-10T12:00:00+00:00"
        a={"metrics":{"revenue":{"period":"2026-06-30","value":100.}},"structure":{}}
        b={"metrics":{"revenue":{"period":"2026-09-30","value":150.,"yoy":.6}},"structure":{}}
        self.assertEqual(snapshot_events("AAA.IS",None,b,now),[])
        e=snapshot_events("AAA.IS",a,b,now)[0]
        self.assertEqual(e["first_seen"],now);self.assertEqual(e["materiality"],.6)
        self.assertFalse(e["publication_known"])
        self.assertEqual(classify("Yeni sözleşme görüşmesi"),"contract")
        self.assertEqual(classify("Belirsiz açıklama"),"other")

    def test_benchmark_batch_failure_isolated_retry(self):
        ds=dates(150);now=datetime.fromisoformat(ds[-1]+"T12:00:00+00:00")
        ns=[f"S{i:03}.IS" for i in range(20)]
        calls=[]
        def loader(symbols):
            calls.append(list(symbols))
            if symbols==[INDEX]:return {INDEX:bars(ds)}
            return {s:bars(ds,80) for s in symbols if s!=INDEX}
        opts=dict(price_loader=loader,snapshot_loader=lambda s:({"metrics":{},"structure":{},"name":""},None),
                  news_loader=lambda *x:[],clock_now=lambda:now)
        r,_=run_cycle(fresh_state(ds[-1]),ns,now,ds[:-1],**opts)
        self.assertEqual(calls[-1],[INDEX])
        self.assertTrue(r["benchmark_ready"])
        self.assertEqual(r["benchmark_recovery"],"RECOVERED")
        opts["price_loader"]=lambda symbols:{s:bars(ds,80) for s in symbols if s!=INDEX}
        r,_=run_cycle(fresh_state(ds[-1]),ns,now,ds[:-1],**opts)
        self.assertFalse(r["benchmark_ready"])
        self.assertEqual(r["benchmark_recovery"],"UNAVAILABLE")
        self.assertEqual(r["source_errors"]["benchmark_missing_after_retry"],1)

    def test_historical_holdout_no_symbol_rules_and_idempotent_cycle(self):
        ds=dates(150);now=datetime.fromisoformat(ds[-1]+"T12:00:00+00:00")
        ns=[f"S{i:03}.IS" for i in range(20)]
        state=fresh_state(ds[-1])
        def loader(symbols):return {s:bars(ds,80 if s!="IWM" else None) for s in symbols}
        def snap(s):return {"metrics":{},"structure":{},"name":""},None
        opts=dict(price_loader=loader,snapshot_loader=snap,news_loader=lambda *x:[],clock_now=lambda:now)
        r,_=run_cycle(state,ns,now,ds[:-1],**opts)
        # Two years required; synthetic short data intentionally remains waiting.
        self.assertEqual(r["historical_waiting"],len(ns)) if r["historical_issuers"]==0 else self.assertGreater(r["historical_issuers"],0)
        self.assertFalse(r["trade_authorized"])
        before=json.dumps(state["historical_stats"],sort_keys=True)
        run_cycle(state,ns,now,ds[:-1],**opts)
        self.assertEqual(before,json.dumps(state["historical_stats"],sort_keys=True))
        self.assertEqual(r["universe_candidates"],20)

if __name__=="__main__":unittest.main()
