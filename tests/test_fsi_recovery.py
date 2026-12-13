import unittest
from fsi_recovery import replay,INDEX
from fsi_engine import window
from datetime import date,timedelta

class Recovery(unittest.TestCase):
    def test_receipt_endpoint_match_and_revised_block(self):
        ds=[(date(2026,1,1)+timedelta(days=i)).isoformat() for i in range(25)]
        rows={d:(100.,110.,90.,105.,1000.) for d in ds}
        market={d:(100.,101.,99.,100.,1000.) for d in ds}
        e={"id":"a","symbol":"X","family":"financial","source_time":"2026-01-02T18:00:00+00:00","marks":[{"horizon":20,"outcome":window(rows,market,ds,2,20)}]}
        t={"key":"k","event":e,"receipt":"a.json"}
        r=replay(t,{"X":rows,INDEX:market},ds)
        self.assertEqual(r["status"],"MEASURED_ARCHIVAL_ASSOCIATION")
        self.assertNotIn("fundamental_reversal",r["sides"]["1"]["policies"])
        self.assertAlmostEqual(r["sides"]["1"]["policies"]["time_20"]["delta_vs_original_bps"],0,places=2)
        rows[ds[21]]=(100.,110.,90.,104.,1000.)
        self.assertEqual(replay(t,{"X":rows,INDEX:market},ds)["status"],"BLOCKED_REVISED_ENDPOINT")
