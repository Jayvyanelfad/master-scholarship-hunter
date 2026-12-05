import unittest

from my_actor.candidate_lifecycle import candidate_status


class CandidateLifecycleTests(unittest.TestCase):
    def test_missing_funding_is_retained_for_verification(self):
        self.assertEqual(candidate_status({"verification_status": "verified", "funding_status": "unknown"}), "needs_funding_verification")

    def test_expired_and_excluded_are_not_promising(self):
        self.assertEqual(candidate_status({"deadline_state": "expired"}), "expired")
        self.assertEqual(candidate_status({"degree_match": "excluded"}), "ineligible")

    def test_strict_match_is_verified_eligible(self):
        self.assertEqual(candidate_status({"match_status": "strong_match"}), "verified_eligible")


if __name__ == "__main__":
    unittest.main()
