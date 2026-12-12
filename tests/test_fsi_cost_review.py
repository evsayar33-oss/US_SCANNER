"""Paired cost review stays independent of first-seen FSI eligibility."""
from datetime import date, timedelta
import unittest

from fsi_validation import stats


class CostReviewTests(unittest.TestCase):
    def score(self, gross, *, control=False):
        days = {(date(2026, 1, 1) + timedelta(days=i)).isoformat(): [2, gross * 2, gross * 2]
                for i in range(24)}
        return stats({"days": days, "issuers": {str(i): 6 for i in range(8)}, "missing": 0},
                     control=control)

    def test_base_positive_stress_negative_does_not_veto(self):
        row = self.score(120)
        self.assertEqual(row["status"], "BROAD_SAMPLE_POSITIVE_SCREEN_ONLY")
        r = row["research_cost_review"]
        self.assertEqual((r["base_1x_cost_bps"], r["stress_2x_cost_bps"]), (70, 140))
        self.assertEqual((r["net_1x_bps"], r["net_2x_bps"]), (50, -20))
        self.assertFalse(r["positive_at_2x"])

    def test_exact_double_does_not_replace_150bps_legacy_scenario(self):
        row = self.score(145)
        self.assertTrue(row["research_cost_review"]["positive_at_2x"])
        self.assertFalse(row["stress_positive"])
        self.assertEqual(row["net_bps_by_cost"]["150"], -5)

    def test_control_is_not_a_separately_traded_leg(self):
        row = self.score(50, control=True)
        self.assertEqual(row["evaluation_cost_bps"], 0)
        self.assertEqual(row["research_cost_review"]["status"], "NOT_APPLICABLE_MATCHED_CONTROL")
