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

    def test_batch_is_bounded_and_permanent_missing_not_retried(self):
        from fsi_recovery import select_batch
        from datetime import datetime,timezone
        records={str(i):{"key":str(i),"event":{"symbol":str(i%30),"source_time":"2026-01-01"}} for i in range(150)}
        now=datetime(2026,12,13,tzinfo=timezone.utc)
        state={"0":{"status":"BLOCKED_ORIGINAL_ENDPOINT"},"1":{"status":"BLOCKED_COMPLETE_PATH","checked_ts":int(now.timestamp())}}
        batch=select_batch(records,state,now,limit=96,max_symbols=24)
        self.assertLessEqual(len(batch),96)
        self.assertLessEqual(len({x["event"]["symbol"] for x in batch}),24)
        self.assertNotIn("0",{x["key"] for x in batch});self.assertNotIn("1",{x["key"] for x in batch})

    def test_capability_change_requeues_without_rewriting_original(self):
        import json,tempfile
        from pathlib import Path
        from unittest.mock import patch
        from fsi_recovery import inventory,select_batch
        from datetime import datetime,timezone
        with tempfile.TemporaryDirectory() as d:
            p=Path(d)/"old.json"; original={"archival_events":[{"id":"a","symbol":"X","source_time":"2026-01-01","status":"ARCHIVAL_ASSOCIATION_ONLY"}]}
            p.write_text(json.dumps(original)); before=p.read_bytes()
            with patch("fsi_recovery.capability",return_value="a"):
                first=inventory(d)
            with patch("fsi_recovery.capability",return_value="b"):
                second=inventory(d)
            k=next(iter(first)); k2=next(iter(second));self.assertNotEqual(k,k2)
            self.assertEqual(first[k]["original_sha"],second[k2]["original_sha"])
            state={k:{"status":"MEASURED_ARCHIVAL_ASSOCIATION"}}
            self.assertEqual([x["key"] for x in select_batch(second,state,datetime.now(timezone.utc))],[k2])
            self.assertEqual(p.read_bytes(),before)
