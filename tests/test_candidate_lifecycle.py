import unittest

from my_actor.candidate_lifecycle import attach_candidate_lifecycle, candidate_status


class CandidateLifecycleTests(unittest.TestCase):
    def test_missing_funding_is_retained_for_verification(self):
        self.assertEqual(candidate_status({"verification_status": "verified", "funding_status": "unknown"}), "needs_funding_verification")

    def test_expired_and_excluded_are_not_promising(self):
        self.assertEqual(candidate_status({"deadline_state": "expired"}), "expired")
        self.assertEqual(candidate_status({"degree_match": "excluded"}), "ineligible")

    def test_strict_match_is_verified_eligible(self):
        self.assertEqual(candidate_status({"match_status": "strong_match"}), "verified_eligible")

    def test_funding_and_closed_categories_are_explicit(self):
        record = attach_candidate_lifecycle({"funding_status": "verified_full", "deadline_state": "expired"})
        self.assertEqual(record["funding_classification"], "fully_funded")
        self.assertEqual(record["freshness_status"], "closed")

    def test_ielts_waiver_and_score_are_explicit(self):
        record = attach_candidate_lifecycle({
            "admission_requirements": "IELTS may be waived for English-medium study.",
            "nationality_match": "eligible", "funding_status": "verified_full",
            "degree_match": "eligible", "field_match": "eligible", "deadline_state": "upcoming",
            "verification_status": "verified",
        })
        self.assertEqual(record["ielts_status"], "ielts_waiver_available")
        self.assertEqual(record["profile_fit_score"], 100)


if __name__ == "__main__":
    unittest.main()
