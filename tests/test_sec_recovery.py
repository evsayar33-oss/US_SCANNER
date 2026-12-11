import unittest
from datetime import datetime,timezone,timedelta
from urllib.error import HTTPError
from sec_source import SEC,collect
NOW=datetime(2026,12,11,12,tzinfo=timezone.utc)
class SecRecovery(unittest.TestCase):
    def test_optional_index_never_blocks_core(self):
        calls=[]
        def load(url):
            calls.append(url)
            if "daily-index" in url:raise HTTPError(url,403,"denied",{},None)
            if "submissions" in url:return {"filings":{"recent":{}}}
            if "companyfacts" in url:return {"facts":{}}
            raise AssertionError(url)
        state={"sec_map_date":"2026-12-11","sec_map":{"AAA":"0000000123"}}
        sec=SEC("x@example.com",load)
        events,ok,status,errors,index=collect(sec,state,{"AAA":{}},["AAA"],NOW)
        self.assertEqual(ok,1);self.assertEqual(status,"SEC_CORE_READY_INDEX_DEFERRED")
        self.assertEqual(index,"DENIED_COOLDOWN");self.assertEqual(errors["index_HTTP_403"],1)
        self.assertIn("submissions",calls[0]);self.assertIn("daily-index",calls[-1])
        calls.clear();sec=SEC("x@example.com",load)
        _,ok,status,_,index=collect(sec,state,{"AAA":{}},["AAA"],NOW+timedelta(hours=1))
        self.assertEqual(ok,1);self.assertEqual(index,"COOLDOWN");self.assertFalse(any("daily-index" in u for u in calls))
    def test_core_denial_stops_and_cools(self):
        calls=[]
        def load(url):calls.append(url);raise HTTPError(url,429,"rate",{},None)
        state={"sec_map_date":"2026-12-11","sec_map":{"AAA":"0000000123","BBB":"0000000124"}}
        _,ok,status,errors,index=collect(SEC("x@example.com",load),state,{"AAA":{}},["AAA","BBB"],NOW)
        self.assertEqual(ok,0);self.assertEqual(len(calls),1);self.assertEqual(errors["submissions_HTTP_429"],1)
        self.assertEqual(index,"NOT_ATTEMPTED_CORE_DENIED")
        _,ok,status,_,_=collect(SEC("x@example.com",load),state,{"AAA":{}},["AAA"],NOW+timedelta(hours=1))
        self.assertEqual(status,"SEC_CORE_COOLDOWN");self.assertEqual(len(calls),1)
if __name__=="__main__":unittest.main()
