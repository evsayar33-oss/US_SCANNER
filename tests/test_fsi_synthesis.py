import unittest
from datetime import datetime, timezone, timedelta
from fsi_synthesis import catalog, register_cycle, overview
from fsi_ownership import catalog as ownership_catalog


class MotorSynthesisTests(unittest.TestCase):
    def test_catalog_is_full_event_by_ownership_cross_product(self):
        self.assertEqual(len(catalog()), 6 * 3 * len(ownership_catalog()))
        self.assertEqual(len({(f, t, c) for f, t, c in catalog()}), len(catalog()))

    def test_same_issuer_event_and_fresh_ownership_register_composite(self):
        now = datetime(2026, 12, 11, 18, tzinfo=timezone.utc)
        seen = (now - timedelta(minutes=5)).isoformat()
        state = {"ownership_research": {"snapshots": {
            "AAA.IS": {"YAHOO": {"observed_at": seen, "values": {"nonfloat_proxy": .8}}}
        }}, "pending": {}}
        event = {"id": "evt-1", "symbol": "AAA.IS", "family": "financial",
                 "tier": "authorized_disclosure", "published_at": seen,
                 "first_seen": seen, "materiality": .2}
        receipts = register_cycle(state, [event], now, "2026-12-11",
                                  ["AAA.IS", "BBB.IS"],
                                  {"AAA.IS": {"turnover": 100}, "BBB.IS": {"turnover": 105}})
        self.assertTrue(receipts)
        self.assertTrue(all(r["event_family"] == "financial" for r in receipts))
        self.assertEqual(len(state["pending"]), len(receipts))
        p = next(iter(state["pending"].values()))
        self.assertTrue(p["synthesis_scope"])
        self.assertEqual(len(p["fundamental_rules"]), 6)
        self.assertFalse(p["low_liquidity"])
        self.assertEqual(p["attribution"], "NOT_ESTABLISHED")
        self.assertGreater(overview(state)["catalog_hypotheses"], 7000)

    def test_cycle_memoization_keeps_exact_receipts_queue_and_counts(self):
        import copy,json
        from unittest.mock import patch
        import fsi_synthesis as m
        now=datetime(2026,12,11,18,tzinfo=timezone.utc)
        seen=now.isoformat()
        state={"ownership_research":{"snapshots":{"AAA":{"YAHOO":{
            "observed_at":seen,"values":{"nonfloat_proxy":.8}}}}},"pending":{}}
        events=[{"id":f"e{i}","symbol":"AAA","family":"financial","tier":"authorized_disclosure",
                 "published_at":seen,"first_seen":seen} for i in range(12)]
        baseline=copy.deepcopy(state)
        with patch.object(m,"MATCH_CACHE_SIZE",0),patch.object(m,"_matches",wraps=m._matches) as uncached:
            expected=m.register_cycle(baseline,events,now,"2026-12-11",[],{})
        with patch.object(m,"_matches",wraps=m._matches) as cached:
            actual=m.register_cycle(state,events,now,"2026-12-11",[],{})
        self.assertEqual(json.dumps(state),json.dumps(baseline))
        self.assertEqual(actual,expected)
        self.assertGreater(len(actual),0)
        self.assertEqual(uncached.call_count,12*cached.call_count)

    def test_deferred_matches_expire_without_backdated_entry(self):
        now = datetime(2026, 12, 11, 18, tzinfo=timezone.utc)
        seen = now.isoformat()
        values = {name: 1.0 for name in (
            "nonfloat_proxy", "insider_fraction", "institution_fraction",
            "largest_reported_owner", "float_contraction", "float_expansion",
            "insider_buy_fraction", "insider_sell_fraction",
            "shares_contraction", "shares_expansion")}
        state = {"ownership_research": {"snapshots": {
            "AAA.IS": {"YAHOO": {"observed_at": seen, "values": values}}
        }}, "pending": {}}
        event = {"id": "evt-queue", "symbol": "AAA.IS", "family": "financial",
                 "tier": "authorized_disclosure", "published_at": seen,
                 "first_seen": seen}
        first = register_cycle(state, [event], now, "2026-12-11", ["AAA.IS"], {})
        self.assertEqual(len(first), 8)
        self.assertTrue(state["motor_synthesis"]["queue"])
        later = now + timedelta(days=16)
        register_cycle(state, [], later, "2026-12-27", ["AAA.IS"], {})
        self.assertGreater(state["motor_synthesis"]["queue_expired"], 0)
        self.assertFalse(state["motor_synthesis"]["queue"])
        self.assertEqual(len(state["pending"]), 8)
        self.assertTrue(all(p["first_seen"] == now.isoformat() for p in state["pending"].values()))

    def test_future_or_stale_ownership_is_not_joined(self):
        now = datetime(2026, 12, 11, 18, tzinfo=timezone.utc)
        event = {"id": "evt-2", "symbol": "AAA.IS", "family": "financial",
                 "tier": "reported_snapshot", "published_at": now.isoformat(),
                 "first_seen": now.isoformat()}
        for observed in ((now + timedelta(minutes=1)).isoformat(),
                         (now - timedelta(days=30)).isoformat()):
            state = {"ownership_research": {"snapshots": {
                "AAA.IS": {"YAHOO": {"observed_at": observed, "values": {"nonfloat_proxy": .8}}}
            }}, "pending": {}}
            out = register_cycle(state, [event], now, "2026-12-11", [], {})
            self.assertEqual(out, [])
            self.assertEqual(state["pending"], {})



    def test_legacy_queue_clock_is_recovered_or_preserved_without_fabrication(self):
        from fsi_synthesis import VERSION, state_for
        from fsi_engine import key
        now = datetime(2026, 12, 11, 18, tzinfo=timezone.utc)
        seen = (now - timedelta(hours=1)).isoformat()
        event = {"id":"legacy", "symbol":"AAA", "family":"financial",
                 "tier":"reported_snapshot", "published_at":seen, "first_seen":seen}
        conditions = [["nonfloat_proxy", .5]]
        item = {"event":event, "source":"YAHOO", "values":{"nonfloat_proxy":.8},
                "conditions":conditions, "signal":seen, "signal_day":"2026-12-10",
                "symbol":"AAA", "low_liquidity":False}
        state = {"pending":{}}
        book = state_for(state)
        book.pop("queue_expired")
        cid = key(VERSION,event["id"],"AAA","YAHOO",seen,"financial","reported_snapshot",conditions)
        book["queue"] = {cid:dict(item), "unverifiable":dict(item)}
        receipts = register_cycle(state, [], now, "2026-12-11", [], {})
        self.assertEqual(len(receipts),1)
        self.assertEqual(next(iter(state["pending"].values()))["first_seen"],now.isoformat())
        self.assertEqual(book["legacy_clock_unverified"]["unverifiable"],item)
        self.assertEqual(overview(state)["legacy_clock_unverified_composites"],1)
        self.assertFalse(book["queue"])

if __name__ == "__main__":
    unittest.main()
