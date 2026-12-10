import unittest
from datetime import date,timedelta,datetime,timezone
import numpy as np
import pandas as pd
from fsi_discovery import *
from fsi_engine import register,settle

def fixture(n=360):
    dates=[(date(2025,1,1)+timedelta(days=i)).isoformat() for i in range(n)]
    rng=np.random.default_rng(7)
    prices=100*np.exp(np.cumsum(rng.normal(.0003,.02,n)))
    rows={d:(float(p*.998),float(p*1.02),float(p*.98),float(p),float(10000+i%17*1000)) for i,(d,p) in enumerate(zip(dates,prices))}
    market={d:(100.,101.,99.,100.,10000.) for d in dates}
    return dates,rows,market

class Discovery(unittest.TestCase):
    def test_canonical_enumerator_and_breadth(self):
        for lane in ("price","event"):
            rs=[generated(i,lane) for i in range(1024)]
            self.assertEqual(len({r["id"] for r in rs}),1024)
            self.assertEqual({r["horizon"] for r in rs},set(HORIZONS))
            self.assertEqual({r["direction"] for r in rs},{1,-1})
            self.assertEqual({len(r["conditions"]) for r in rs},{1,2,3,4})
            self.assertEqual({r["mode"] for r in rs},set(MODES))
            for r in rs[:20]:
                duplicate={**r,"conditions":list(reversed(r["conditions"])),"parent":"unrelated","origin":"mutation"}
                self.assertEqual(recipe_id(duplicate),r["id"])
    def test_no_future_leak_and_missing_not_signal(self):
        ds,rows,market=fixture()
        x=bank(rows,market,ds)
        later=dict(rows)
        for d in ds[280:]:
            r=later[d];later[d]=tuple(v*2 if i<4 else v for i,v in enumerate(r))
        y=bank(later,market,ds)
        self.assertEqual(set(x),set(PRICE_FEATURES))
        for k in x:np.testing.assert_allclose(x[k].iloc[:280],y[k].iloc[:280],equal_nan=True)
        del later[ds[-1]]
        r=generated(0,"price")
        good,match=price_masks([r],later,market,ds)[r["id"]]
        self.assertFalse(good[-1]);self.assertFalse(match[-1])
    def test_failed_parent_alternatives_are_distinct(self):
        r=generated(0,"price")
        children=[mutation(r,k) for k in ("reverse","horizon","method","reverse_relax")]
        self.assertEqual(len({c["id"] for c in children}),4)
        self.assertTrue(all(c["id"]!=r["id"] and c["parent"]==r["id"] for c in children))
    def test_evaluation_and_dedup_across_rotations(self):
        ds,rows,m=fixture();state={}
        cut={d:1e10 for d in ds}
        a=evaluate(state,{"AAA":rows},m,ds,["AAA"],cut,ds[0],ds[-1],ds[-120])
        self.assertEqual(len(a),6)
        d=state["discovery"];first=next(iter(d["active"]));obs=d["active"][first]["observations"]
        evaluate(state,{"AAA":rows},m,ds,["AAA"],cut,ds[0],ds[-1],ds[-120])
        self.assertEqual(d["active"][first]["observations"],obs)
        finished=evaluate(state,{"BBB":rows},m,ds,["BBB"],cut,ds[0],ds[-1],ds[-120])
        self.assertTrue(any(e["status"]=="WAITING_DATA" for e in finished))
        self.assertEqual(d["counts"]["price_generated"],12)
        self.assertGreaterEqual(d["counts"]["historical_windows_completed"],4)
    def test_event_requires_fresh_observed_fields(self):
        state={};s=init(state)
        r={"lane":"event","family":"financial","tier":"reported_snapshot","conditions":[{"feature":"fund_yoy","method":"raw","window":0,"threshold":.2,"sign":1}],"mode":"all","horizon":3,"direction":1}
        rid=recipe_id(r);r["id"]=rid;s["event_active"][rid]={"recipe":r,"observations":0}
        now="2026-12-10T12:00:00+00:00"
        e={"symbol":"ABC","family":"financial","tier":"reported_snapshot","first_seen":now,"published_at":now}
        p={"horizons":[1]};state["snapshots"]={"ABC":{"metrics":{"revenue":{"value":10,"yoy":.4}}}}
        self.assertEqual(attach_event(state,e,None,p,[e],"2026-12-10"),[])
        state["coverage"]={"ABC":{"last_fundamental":"2026-12-10"}}
        found=attach_event(state,e,None,p,[e],"2026-12-10")
        self.assertEqual(found[0]["id"],"discovery:"+rid);self.assertIn(3,p["horizons"])
    def test_operators_no_missing_imputation(self):
        self.assertTrue(combine([1.5,-.2],"any"))
        self.assertFalse(combine([1.5,-.2],"all"))
        self.assertFalse(event_matches({"family":"ALL","tier":"ALL","mode":"any","conditions":[{"feature":"materiality","threshold":.1,"sign":1},{"feature":"fund_yoy","threshold":.1,"sign":1}]},{"family":"financial","tier":"reported_snapshot"},{"materiality":1.0}))
if __name__=="__main__":unittest.main()
