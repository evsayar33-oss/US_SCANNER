import unittest
from datetime import datetime,timezone,timedelta,date
from universe import parse,refresh
from sec_source import SEC,parse_filings,magnitude,parse_index
from fsi_engine import key,cohort,ISSUER_GROUPS,add,summary,INDEX
from fsi_validation import pbo_dsr,ml_evaluation
from fsi_notify import notification
from intraday import extract
from pathlib import Path

class US(unittest.TestCase):
    def test_filter_etf_warrant_and_test(self):
        data="Symbol|Security Name|Test Issue|ETF|NextShares\nABC|ABC Common Stock|N|N|N\nABCW|ABC Warrants|N|N|N\nSPY|ETF|N|Y|N\nTEST|Test|Y|N|N\n"
        self.assertEqual(list(parse(data,"nasdaq")),["ABC"])
        other="ACT Symbol|Security Name|Exchange|ETF|Test Issue\nBRK.B|Berkshire Class B Common Stock|N|N|N\nXYZ|Other Common Stock|P|N|N\n"
        self.assertEqual(list(parse(other,"other")),["BRK-B"])
    def test_missing_directory_is_explicit(self):
        def bad(url):raise OSError("offline")
        result,status=refresh({},datetime.now(timezone.utc),bad)
        self.assertGreater(len(result),100);self.assertEqual(status,"SEED_ONLY_DIRECTORY_UNAVAILABLE")
    def test_sec_filing_publication_and_retrieval_distinct(self):
        now=datetime(2026,12,10,20,tzinfo=timezone.utc)
        sample={"form":["8-K","8-K","10-Q"],"accessionNumber":["0000000001-26-000001","0000000001-26-000002","0000000001-26-000003"],
                "acceptanceDateTime":["2026-12-09T16:00:00Z","2026-12-11T16:00:00Z","2026-10-01T13:00:00Z"],"filingDate":["2026-12-09","2026-12-11","2026-10-01"],"items":["1.01,3.02","",""]}
        result=parse_filings("ABC","0000000001",sample,{},now)
        self.assertEqual({r["family"] for r in result},{"contract","ownership","financial"})
        self.assertTrue(all(r["first_seen"]==now.isoformat() for r in result))
        self.assertTrue(all(r["archival_observed_at"]==r["published_at"] for r in result))
        self.assertFalse(SEC(email="").ready)
    def test_sec_index_is_priority_not_new_event(self):
        text="CIK|Company Name|Form Type|Date Filed|Filename\n123|A|8-K|2026-12-09|a\n45|B|NPORT-P|2026-12-09|b"
        self.assertEqual(parse_index(text),{"0000000123"})
    def test_sec_materiality_excludes_future_revision(self):
        facts={"Revenues":{"units":{"USD":[{"val":100,"end":"2025-09-30","start":"2025-07-01","filed":"2025-11-01","accn":"old"},
                  {"val":200,"end":"2026-09-30","start":"2026-07-01","filed":"2026-11-01","accn":"new"},
                  {"val":999,"end":"2025-09-30","start":"2025-07-01","filed":"2026-11-02","accn":"late"}]}}}
        self.assertEqual(magnitude(facts,"new","2026-11-01"),1)
    def test_issuer_classes_cannot_leak_between_groups(self):
        ISSUER_GROUPS.update({"A":"issuer","B":"issuer"})
        try:
            self.assertEqual(cohort("A"),cohort("B"))
            stats={};add(stats,"r","development","A","d",{"gross":100,"index":0});add(stats,"r","development","B","d",{"gross":100,"index":0})
            self.assertEqual(len(stats["r"]["development"]["issuers"]),1)
        finally:ISSUER_GROUPS.clear()
    def test_asymmetric_and_forward_floor(self):
        item={"days":{},"issuers":{},"missing":0}
        for i in range(12):
            for j in range(6):add({"r":{"forward_0001":item}},"r","forward_0001",str(j),str(i),{"gross":2000 if i<4 else -100,"index":0})
        self.assertEqual(summary(item,"forward_0001")["status"],"BROAD_SAMPLE_POSITIVE_SCREEN_ONLY")
    def test_missing_pbo_ml(self):
        self.assertEqual(pbo_dsr({},[{"horizon":1,"id":"a"}])["1"]["status"],"INSUFFICIENT_ALIGNED_RULES")
        self.assertEqual(ml_evaluation({})["status"],"INSUFFICIENT_MATURED_EVENTS")
    def test_notification_no_key_or_repeated_alert(self):
        state={};r={"status":"PARTIAL_OR_STALE"}
        self.assertIsNone(notification(r,state));v=notification(r,state);self.assertIsNotNone(v)
        state["notice"]["sent"]=v[0]
        self.assertIsNone(notification(r,state))
    def test_partial_price_diagnostics_do_not_reopen_existing_incident(self):
        state={}
        r={"status":"PARTIAL_OR_STALE","benchmark_ready":False,
           "price_coverage":{"core_requested":116,"core_verified":0}}
        self.assertIsNone(notification(r,state))
        digest,message=notification(r,state)
        self.assertIn("Referans endeks kapanışı doğrulanamadı",message)
        self.assertIn("0/116",message)
        self.assertIn("negatif araştırma sonucu değildir",message)
        state["notice"]["sent"]=digest
        r["price_coverage"]["core_verified"]=64
        self.assertIsNone(notification(r,state))

    def test_daily_flat_frame_attribution_and_exact_history(self):
        import pandas as pd
        from unittest.mock import patch
        from fsi_sources import _download_rows, benchmark_history
        frame=pd.DataFrame({"Open":[100.,101.],"High":[102.,103.],
            "Low":[99.,100.],"Close":[101.,102.],"Volume":[200.,300.]},
            index=pd.to_datetime(["2026-12-15","2026-12-16"]))
        self.assertEqual(_download_rows(frame,[INDEX])[INDEX]["2026-12-15"],(100.,102.,99.,101.,200.))
        self.assertEqual(_download_rows(frame,[INDEX,"SPY"]),{})
        multi=pd.concat({INDEX:frame},axis=1)
        self.assertEqual(_download_rows(multi,[INDEX]),_download_rows(frame,[INDEX]))
        with patch("yfinance.Ticker") as ticker:
            ticker.return_value.history.return_value=frame
            rows=benchmark_history("2026-12-15")
            self.assertEqual(set(rows),{"2026-12-15"})
            ticker.assert_called_once_with(INDEX)
            self.assertEqual(ticker.return_value.history.call_args.kwargs["end"],"2026-12-16")
            self.assertTrue(ticker.return_value.history.call_args.kwargs["auto_adjust"])

    def test_daily_exact_session_window_filters_future_bars(self):
        import pandas as pd
        from unittest.mock import patch
        from fsi_sources import daily
        frame=pd.DataFrame({"Open":[100.,101.],"High":[102.,103.],
            "Low":[99.,100.],"Close":[101.,102.],"Volume":[200.,300.]},
            index=pd.to_datetime(["2026-12-15","2026-12-16"]))
        with patch("yfinance.download",return_value=frame) as download:
            result=daily([INDEX],days=150,diagnostic_session="2026-12-15")
        self.assertEqual(download.call_args.kwargs["end"],"2026-12-16")
        self.assertEqual(download.call_args.kwargs["start"],(date(2026,12,15)-timedelta(days=150)).isoformat())
        self.assertEqual(set(result[INDEX]),{"2026-12-15"})

    def test_exact_chart_benchmark_rejects_wrong_identity_and_invalid_target(self):
        from fsi_sources import chart_benchmark_rows
        from zoneinfo import ZoneInfo
        from copy import deepcopy
        day="2026-12-15"
        stamp=int(datetime(2026,12,15,9,30,tzinfo=ZoneInfo("America/New_York")).timestamp())
        data={"meta":{"symbol":INDEX,"exchangeTimezoneName":"America/New_York",
                      "dataGranularity":"1d","currency":"USD","instrumentType":"ETF"},
              "timestamp":[stamp],"indicators":{"quote":[{"open":[100],"high":[105],
                "low":[99],"close":[104],"volume":[200]}],"adjclose":[{"adjclose":[104]}]}}
        payload={"chart":{"result":[data],"error":None}}
        self.assertEqual(chart_benchmark_rows(payload,day,day),{day:(100.,105.,99.,104.,200.)})
        invalid=deepcopy(payload);invalid["chart"]["result"][0]["indicators"]["quote"][0]["high"]=[None]
        evidence={}
        self.assertEqual(chart_benchmark_rows(invalid,day,day,evidence=evidence),{})
        self.assertTrue(evidence["target_present"])
        for k,v in (("symbol","SPY"),("currency","EUR"),("instrumentType","INDEX"),("exchangeTimezoneName","UTC")):
            wrong=deepcopy(payload);wrong["chart"]["result"][0]["meta"][k]=v
            self.assertEqual(chart_benchmark_rows(wrong,day,day),{})
        self.assertEqual(chart_benchmark_rows(payload,"2026-12-14","2026-12-14"),{})

    def test_price_receipts_distinguish_empty_missing_invalid_and_verified(self):
        import pandas as pd
        from fsi import price_receipt
        from fsi_sources import _download_rows
        target="2026-12-15"
        previous=(100.,102.,99.,101.,200.)
        self.assertEqual(price_receipt({},target)["status"],"EMPTY")
        self.assertEqual(price_receipt({"2026-12-14":previous},target),
                         {"status":"TARGET_MISSING","latest_valid_session":"2026-12-14"})
        self.assertEqual(price_receipt({target:previous},target)["status"],"VERIFIED")
        frame=pd.DataFrame({"Open":[100.,101.],"High":[102.,float("nan")],
            "Low":[99.,100.],"Close":[101.,102.],"Volume":[200.,300.]},
            index=pd.to_datetime(["2026-12-14",target]))
        evidence={}
        rows=_download_rows(frame,[INDEX],target,evidence)
        self.assertNotIn(target,rows[INDEX])
        self.assertEqual(price_receipt(rows[INDEX],target,evidence[INDEX]),
                         {"status":"TARGET_INVALID","latest_valid_session":"2026-12-14"})

    def test_intraday_stale_is_not_signal(self):
        now=datetime(2026,12,10,20,tzinfo=timezone.utc)
        self.assertIsNone(extract({}, {}, now,(now-timedelta(hours=5),now)))
        self.assertEqual(INDEX,"IWM")

if __name__=="__main__":unittest.main()
