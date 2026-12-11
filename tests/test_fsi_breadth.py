import unittest
from datetime import datetime, timezone

from fsi import fresh_state, run_cycle
from fsi_breadth import collect

DAY = "2026-12-10"
ROW = (10, 11, 9, 10, 100000)

def ready(names):
    return {s: {DAY: ROW} for s in names}

class BreadthTests(unittest.TestCase):
    def test_budget_fairness_and_low_liquidity_reserve(self):
        names = [f"S{i:03d}" for i in range(600)]
        core = names[:100]
        cov={names[100]:{"last_price":DAY}, names[101]:{"price_attempt_session":DAY},
             **{s:{"low_liquidity_session":"2026-12-09"} for s in names[-40:]}}
        calls=[]
        def loader(batch):
            calls.append(batch)
            return ready(batch)
        rows,asked,status=collect(names,core,cov,DAY,loader)
        self.assertEqual(status,"MEASURED")
        self.assertEqual([len(x) for x in calls],[24]*10)
        self.assertEqual((len(asked),len(set(asked)),len(rows)),(240,240,240))
        self.assertFalse(set(names[:102])&set(asked))
        self.assertEqual(set(calls[0][:6]),set(names[-40:-34]))
        self.assertEqual(calls[0][6:],names[102:120])

    def test_stops_on_stale_batch_or_time_limit(self):
        names=[f"S{i:03d}" for i in range(500)]
        stale={s:{"2026-12-09":ROW} for s in names}
        _,asked,status=collect(names,[],{},DAY,lambda batch:stale)
        self.assertEqual((len(asked),status),(24,"BATCH_COVERAGE_LOW"))
        clock=iter([0,0,181])
        _,asked,status=collect(names,[],{},DAY,ready,clock=lambda:next(clock))
        self.assertEqual((len(asked),status),(24,"TIME_BUDGET"))

    def test_real_cycle_leaves_fundamental_quota_and_handles_legacy_rows(self):
        names=[f"S{i:03d}" for i in range(600)]
        today=datetime(2026,12,11,14,tzinfo=timezone.utc)
        state=fresh_state("2026-12-10")
        state["coverage"][names[-1]]={"last_price":DAY}
        seen=[]
        def snap(s):
            seen.append(s)
            return {"metrics":{},"structure":{},"name":""}, None
        def wide(symbols):
            self.assertEqual(len(seen)%12,0)
            self.assertNotIn(names[-2],symbols)
            return ready(symbols)
        kwargs=dict(price_loader=ready,snapshot_loader=snap,news_loader=lambda *a:[],clock_now=lambda:today,
                    breadth_loader=wide,breadth_universe=names[:-2])
        r,_=run_cycle(state,names,today,[DAY],**kwargs)
        self.assertEqual(r["price_coverage"]["wider_verified"],240)
        self.assertEqual(r["price_coverage"]["session_unique_requested"],321)
        self.assertEqual(r["price_coverage"]["session_unique_verified"],321)
        r2,_=run_cycle(state,names,today,[DAY],**kwargs)
        self.assertEqual(r2["price_coverage"]["session_unique_verified"],561)
        self.assertEqual(len(seen),24)
        self.assertEqual(state["cursor"],160)
        self.assertEqual(r2["research_scope"],"FUNDAMENTAL_ONLY")
        self.assertFalse(r2["trade_authorized"])

if __name__=="__main__":unittest.main()
