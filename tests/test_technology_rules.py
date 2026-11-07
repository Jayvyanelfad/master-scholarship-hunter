"""Behavioral tests for the paid remote technology opportunity engine."""

from datetime import UTC, date, datetime
import unittest

from my_actor.opportunity_extraction import RawOpportunity
from my_actor.opportunity_models import (
    EvidenceProvenance,
    MatchStatus,
    OpportunityCategory,
    TechnologyWorkDetails,
)
from my_actor.technology_rules import TechnologyEngine

TODAY = date(2030, 1, 1)
FETCHED = datetime(2029, 12, 20, 12, 0, tzinfo=UTC)


def evidence(*claims: str) -> tuple[EvidenceProvenance, ...]:
    return tuple(
        EvidenceProvenance(
            claim=claim,
            source_url="https://example.org/jobs/1",
            source_type="official_employer",
            retrieved_at=FETCHED,
            confidence="high",
        )
        for claim in claims
    )


def raw(**overrides) -> RawOpportunity:
    fields = {
        "title": "Junior AI Engineer (Remote)",
        "organization": "Example Labs",
        "official_url": "https://example.org/jobs/1",
        "discovery_url": "https://example.org/careers",
        "fetched_at": FETCHED,
        "description": (
            "Remote worldwide. You will build LLM applications and AI agents in "
            "Python. Salary USD 3000 per month. Entry level, 0-1 years experience."
        ),
        "location_text": "Remote worldwide",
        "country_text": "Remote",
        "compensation_text": "USD 3000 per month",
        "employment_text": "Full-time junior engineer",
        "deadline_text": "",
        "eligibility_text": "Open to applicants in India. You must be authorized to work in India.",
        "skills_text": "Python, LLM, AI agents, REST APIs",
        "experience_text": "0-1 years experience",
        "support_text": "",
        "language_text": "English",
        "evidence": evidence(
            "Remote worldwide", "USD 3000 per month", "Python and LLM applications required",
        ),
    }
    fields.update(overrides)
    return RawOpportunity(**fields)


class TechnologyStrongMatchTests(unittest.TestCase):
    def setUp(self):
        self.engine = TechnologyEngine()

    def test_paid_remote_junior_role_is_a_strong_match(self):
        result = self.engine.evaluate(raw(), today=TODAY)
        self.assertEqual(result.status, MatchStatus.STRONG_MATCH)
        self.assertEqual(result.opportunity.category, OpportunityCategory.TECHNOLOGY_JOB)
        self.assertEqual(
            result.opportunity.match_status, MatchStatus.STRONG_MATCH
        )

    def test_internship_routes_to_the_internship_category(self):
        result = self.engine.evaluate(
            raw(
                title="AI Engineering Intern (Remote)",
                employment_text="Internship",
                experience_text="No experience required",
            ),
            today=TODAY,
        )
        self.assertEqual(result.opportunity.category, OpportunityCategory.TECHNOLOGY_INTERNSHIP)
        self.assertIsInstance(result.opportunity.category_details, TechnologyWorkDetails)
        self.assertEqual(result.opportunity.category_details.employment_kind, "internship")

    def test_strong_match_records_verified_compensation_and_remote_scope(self):
        details = self.engine.evaluate(raw(), today=TODAY).opportunity.category_details
        self.assertTrue(details.paid_compensation_verified)
        self.assertEqual(details.remote_scope, "worldwide")
        self.assertEqual(details.work_authorization_eligibility, "eligible")


class TechnologyRejectionTests(unittest.TestCase):
    def setUp(self):
        self.engine = TechnologyEngine()

    def test_unpaid_internship_is_rejected(self):
        result = self.engine.evaluate(
            raw(
                title="Marketing Intern",
                employment_text="Internship",
                compensation_text="Unpaid internship, academic credit only",
                description="Unpaid internship. Remote worldwide.",
            ),
            today=TODAY,
        )
        self.assertEqual(result.status, MatchStatus.REJECTED)
        self.assertIn("paid", " ".join(result.opportunity.match_reasons).lower()
                      or "compensation" in " ".join(
                          gate.detail.lower() for gate in result.excluded_gates()))

    def test_on_site_role_requiring_relocation_is_rejected(self):
        result = self.engine.evaluate(
            raw(
                location_text="Berlin, Germany - on-site, relocation required",
                description="On-site role in Berlin. Relocation required.",
                eligibility_text="",
            ),
            today=TODAY,
        )
        self.assertEqual(result.status, MatchStatus.REJECTED)
        self.assertTrue(
            any(gate.name in {"remote", "relocation"} for gate in result.excluded_gates())
        )

    def test_hybrid_role_is_rejected_because_relocation_is_refused(self):
        result = self.engine.evaluate(
            raw(
                location_text="Hybrid - 3 days in office, Pune",
                description="Hybrid role based in Pune.",
            ),
            today=TODAY,
        )
        self.assertEqual(result.status, MatchStatus.REJECTED)

    def test_senior_role_is_rejected_as_unsuitable(self):
        result = self.engine.evaluate(
            raw(employment_text="Senior Software Engineer", title="Senior Software Engineer"),
            today=TODAY,
        )
        self.assertEqual(result.status, MatchStatus.REJECTED)
        self.assertIsNotNone(result.gate("seniority"))

    def test_role_requiring_three_years_experience_is_rejected(self):
        result = self.engine.evaluate(
            raw(experience_text="At least 3 years of professional experience required"),
            today=TODAY,
        )
        self.assertEqual(result.status, MatchStatus.REJECTED)

    def test_completely_unrelated_skill_set_is_rejected(self):
        result = self.engine.evaluate(
            raw(
                title="Senior Flutter Developer",
                employment_text="Java Android developer",
                skills_text="Kotlin, Android, Jetpack Compose",
                description="Remote worldwide. Paid salary USD 5000 per month.",
            ),
            today=TODAY,
        )
        self.assertEqual(result.status, MatchStatus.REJECTED)

    def test_expired_deadline_is_rejected(self):
        result = self.engine.evaluate(
            raw(deadline_text="Applications close 15 March 2029"),
            today=TODAY,
        )
        self.assertEqual(result.status, MatchStatus.REJECTED)
        self.assertEqual(result.gate("deadline").status, "excluded")


class TechnologyUnknownEvidenceTests(unittest.TestCase):
    def setUp(self):
        self.engine = TechnologyEngine()

    def test_unknown_work_authorization_prevents_strong_match(self):
        result = self.engine.evaluate(
            raw(
                eligibility_text="Open to remote candidates.",
                description="Remote worldwide. Salary USD 3000 per month.",
            ),
            today=TODAY,
        )
        self.assertNotEqual(result.status, MatchStatus.STRONG_MATCH)
        self.assertEqual(result.opportunity.category_details.work_authorization_eligibility, "unknown")
        self.assertIn(
            "work authorization",
            " ".join(result.opportunity.missing_evidence).lower(),
        )

    def test_unknown_compensation_prevents_strong_match(self):
        result = self.engine.evaluate(
            raw(
                compensation_text="Competitive",
                description="Remote worldwide. Build Python LLM applications.",
            ),
            today=TODAY,
        )
        self.assertNotEqual(result.status, MatchStatus.STRONG_MATCH)
        self.assertFalse(result.opportunity.category_details.paid_compensation_verified)

    def test_remote_specified_to_another_country_is_not_a_strong_match(self):
        result = self.engine.evaluate(
            raw(
                location_text="Remote - United States only",
                description="Remote position. US only. Salary USD 4000 per month.",
                eligibility_text="Must be authorized to work in the United States.",
            ),
            today=TODAY,
        )
        self.assertNotEqual(result.status, MatchStatus.STRONG_MATCH)
        self.assertIn(
            result.opportunity.category_details.remote_scope,
            {"specified_country", "not_remote"},
        )

    def test_remote_without_scope_statement_is_not_assumed_open_to_india(self):
        result = self.engine.evaluate(
            raw(
                location_text="Remote",
                description="Fully remote. Salary USD 2500 per month. Python required.",
                eligibility_text="",
            ),
            today=TODAY,
        )
        self.assertNotEqual(result.status, MatchStatus.STRONG_MATCH)
        self.assertEqual(result.opportunity.category_details.remote_scope, "unknown")

    def test_unknown_deadline_does_not_block_a_strong_match(self):
        result = self.engine.evaluate(raw(deadline_text=""), today=TODAY)
        self.assertEqual(result.status, MatchStatus.STRONG_MATCH)
        self.assertIsNone(result.opportunity.application_deadline)

    def test_no_evidence_cannot_reach_strong_match(self):
        result = self.engine.evaluate(raw(evidence=()), today=TODAY)
        self.assertNotEqual(result.status, MatchStatus.STRONG_MATCH)

    def test_unknown_seniority_prevents_strong_match(self):
        result = self.engine.evaluate(
            raw(employment_text="Software Engineer", title="Software Engineer"),
            today=TODAY,
        )
        self.assertNotEqual(result.status, MatchStatus.STRONG_MATCH)


class TechnologyExplanationTests(unittest.TestCase):
    def test_strong_match_explains_why(self):
        result = TechnologyEngine().evaluate(raw(), today=TODAY)
        self.assertTrue(result.opportunity.match_reasons)
        self.assertTrue(result.opportunity.evidence)

    def test_rejected_match_states_reasons(self):
        result = TechnologyEngine().evaluate(
            raw(compensation_text="Unpaid", description="Unpaid remote role worldwide."),
            today=TODAY,
        )
        self.assertTrue(result.opportunity.match_reasons)

    def test_every_gate_is_auditable(self):
        result = TechnologyEngine().evaluate(raw(), today=TODAY)
        names = {gate.name for gate in result.gates}
        for required in (
            "paid", "remote", "relocation", "remote_india_eligibility",
            "work_authorization", "skills", "seniority",
        ):
            self.assertIn(required, names)


if __name__ == "__main__":
    unittest.main()
