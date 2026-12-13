import unittest
from datetime import date,timedelta
from fsi_exit import simulate, observe, POLICIES, overview, VERSION
from fsi_engine import register,settle

def path():
    days=[(date(2026,1,1)+timedelta(days=i)).isoformat() for i in range(100)]
    market={d:(100.,101.,99.,100.,1000.) for d in days}
    rows=dict(market)
    # Close up 8%; next opening gaps down; bracket never assumes prior close fill.
    rows[days[61]]=(100.,109.,99.,108.,1000.)
    rows[days[62]]=(104.,105.,103.,104.,1000.)
    return days,rows,market

class ExitResearch(unittest.TestCase):
    def test_gap_and_direction(self):
        ds,r,m=path();days=ds[61:81]
        p={"kind":"bracket","target":600,"stop":200}
        a=simulate(p,r,m,days,1)
        self.assertEqual(a["exit"],days[1]);self.assertEqual(a["reason"],"TARGET");self.assertAlmostEqual(a["gross_bps"],400)
        b=simulate(p,r,m,days,-1)
        self.assertEqual(b["reason"],"STOP");self.assertAlmostEqual(b["gross_bps"],-400)
    def test_observed_reversal_only(self):
        ds,r,m=path();days=ds[61:81]
        p={"symbol":"A","registered":ds[60]+"T12:00:00+00:00","signal_day":ds[60],"exit_research":{"adverse_events":[]}}
        e={"symbol":"A","family":"financial","tier":"reported_snapshot","detail":"debt","directional_change":.2,"id":"X","first_seen":days[1]+"T12:00:00+00:00"}
        observe(p,e,e["first_seen"],days[1]);observe(p,e,e["first_seen"],days[1])
        self.assertEqual(len(p["exit_research"]["adverse_events"]),1)
        a=simulate({"kind":"fundamental"},r,m,days,1,p["exit_research"]["adverse_events"])
        self.assertEqual(a["exit"],days[2]);self.assertEqual(a["reason"],"FUNDAMENTAL_REVERSAL")
        self.assertEqual(simulate({"kind":"fundamental"},r,m,days,-1,p["exit_research"]["adverse_events"])["reason"],"TIME_CAP")
    def test_actual_settlement_and_no_duplicate(self):
        ds,r,m=path();now=ds[60]+"T12:00:00+00:00"
        state={"anchor":ds[0]}
        e={"symbol":"A","family":"financial","tier":"reported_snapshot","id":"x","first_seen":now,"published_at":now}
        self.assertTrue(register(state,e,now,ds[60],low=True))
        p=next(iter(state["pending"].values()));self.assertEqual(p["exit_research"]["version"],VERSION)
        receipts=settle(state,{"A":r},m,ds,ds[81])
        x=next(x["exit_research"] for x in receipts if x["horizon"]==20)
        self.assertEqual(len(x["policies"]),2*len(POLICIES))
        report=overview(state)
        self.assertEqual(report["measured_direction_windows"],2)
        for tag, parts in report["groups"].items():
            for value in parts.values():
                self.assertAlmostEqual(value["mean_sessions_saved_vs_time20"],20-value["mean_sessions"],places=2)
                self.assertAlmostEqual(value["net_bps_per_event_session_by_cost"]["70"],
                                       value["net_bps_by_cost"]["70"]/value["mean_sessions"],places=1)
        self.assertFalse(settle(state,{"A":r},m,ds,ds[81]))
        self.assertEqual(overview(state)["measured_direction_windows"],2)
    def test_new_recovery_exit_uses_next_open_and_frozen_catalog(self):
        from fsi_exit import CHALLENGER_IDS, LEGACY_POLICY_IDS, register as lock
        ds,r,m=path();days=ds[61:81]
        r[days[0]]=(100.,101.,96.,97.,1000.)
        r[days[1]]=(97.,103.,96.,102.,1000.)
        r[days[2]]=(99.,101.,98.,100.,1000.)
        a=simulate({"kind":"recovery","adverse":200},r,m,days,1)
        self.assertEqual(a["exit"],days[2])
        self.assertEqual(a["reason"],"RECOVERY")
        self.assertAlmostEqual(a["gross_bps"],-100)
        self.assertEqual(len(LEGACY_POLICY_IDS),17)
        self.assertEqual(len(CHALLENGER_IDS),10)
        old={"fundamental_scope":True,"low_liquidity":True}
        lock(old)
        self.assertEqual(len(old["exit_research"]["policies"]),27)
        locked=old["exit_research"]
        lock(old)
        self.assertIs(old["exit_research"],locked)
        broad={"fundamental_scope":True,"low_liquidity":False}
        lock(broad)
        self.assertEqual(broad["exit_research"]["scope"],"marketwide")

    def test_joint_fundamental_bracket_and_marketwide_isolation(self):
        ds,r,m=path();days=ds[61:81]
        a=simulate({"kind":"fundamental_bracket","target":600,"stop":200},r,m,days,1)
        self.assertEqual(a["exit"],days[1])
        self.assertEqual(a["reason"],"TARGET")
        from fsi_exit import register as lock, settle as settle_exit
        p={"fundamental_scope":True,"low_liquidity":False,"tier":"reported_snapshot","family":"financial","symbol":"A"}
        lock(p)
        state={}
        settle_exit(state,p,r,m,days,"2026-03")
        self.assertNotIn("exit_research",state)
        self.assertEqual(overview(state)["marketwide_exploration"]["measured_direction_windows"],2)
        self.assertFalse(overview(state)["marketwide_exploration"]["development_selected"])

    def test_missing_does_not_assume_fill(self):
        ds,r,m=path();days=ds[61:81];del r[days[1]]
        self.assertIsNone(simulate({"kind":"time","h":1},r,m,days,1))
if __name__=="__main__":unittest.main()
