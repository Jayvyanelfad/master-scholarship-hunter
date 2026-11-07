"""Tests for the normalized, category-aware opportunity representation."""

from datetime import UTC, datetime
import unittest

from my_actor.opportunity_models import (
    EvidenceProvenance,
    LanguageInternationalDetails,
    MatchStatus,
    MusicCreativeDetails,
    Opportunity,
    OpportunityCategory,
    ScholarshipDetails,
    TechnologyWorkDetails,
    WorkArrangement,
    is_unknown,
)


def sample_opportunity(category, details):
    return Opportunity(
        identifier="official:example:sample",
        category=category,
        title="Sample opportunity",
        organization="Example Organization",
        official_url="https://example.org/apply",
        discovery_url="https://example.org/listing",
        country="France",
        location="Paris",
        work_arrangement=WorkArrangement.REMOTE,
        compensation_or_support="Verified stipend",
        application_deadline=None,
        eligibility_requirements=("Eligibility is pending review.",),
        evidence=(EvidenceProvenance(
            claim="Official application page", source_url="https://example.org/apply",
            source_type="official_organization", retrieved_at=datetime(2030, 1, 1, tzinfo=UTC),
        ),),
        match_status=MatchStatus.NEEDS_VERIFICATION,
        match_reasons=("Work authorization has not been verified.",),
        missing_evidence=("Indian remote-work authorization",),
        last_verified_at=datetime(2030, 1, 1, tzinfo=UTC),
        category_details=details,
    )


class OpportunityModelTests(unittest.TestCase):
    def test_explicit_match_status_values_are_supported(self):
        self.assertEqual(
            {status.value for status in MatchStatus},
            {"strong_match", "possible_match", "rejected", "needs_verification"},
        )

    def test_categories_remain_separate_with_specific_details(self):
        scholarship = sample_opportunity(
            OpportunityCategory.MASTERS_SCHOLARSHIP,
            ScholarshipDetails(degree_level="Master's", full_tuition_verified=True, living_support_verified=True),
        )
        job = sample_opportunity(
            OpportunityCategory.TECHNOLOGY_JOB,
            TechnologyWorkDetails(employment_kind="job", paid_compensation_verified=True),
        )
        internship = sample_opportunity(
            OpportunityCategory.TECHNOLOGY_INTERNSHIP,
            TechnologyWorkDetails(employment_kind="internship", paid_compensation_verified=True),
        )
        music = sample_opportunity(
            OpportunityCategory.MUSIC_CREATIVE,
            MusicCreativeDetails(opportunity_kind="festival", non_salary_support=("travel", "accommodation")),
        )
        language = sample_opportunity(
            OpportunityCategory.LANGUAGE_INTERNATIONAL,
            LanguageInternationalDetails(languages=("English", "French"), opportunity_kind="cultural_exchange"),
        )
        self.assertIsInstance(scholarship.category_details, ScholarshipDetails)
        self.assertIsInstance(job.category_details, TechnologyWorkDetails)
        self.assertIsInstance(internship.category_details, TechnologyWorkDetails)
        self.assertIsInstance(music.category_details, MusicCreativeDetails)
        self.assertIsInstance(language.category_details, LanguageInternationalDetails)

    def test_category_and_detail_type_must_agree(self):
        with self.assertRaises(ValueError):
            sample_opportunity(
                OpportunityCategory.TECHNOLOGY_JOB,
                ScholarshipDetails(degree_level="Master's", full_tuition_verified=True, living_support_verified=True),
            )

    def test_missing_evidence_cannot_be_declared_a_strong_match(self):
        with self.assertRaises(ValueError):
            Opportunity(
                identifier="official:example:incomplete",
                category=OpportunityCategory.TECHNOLOGY_JOB,
                title="Incomplete remote role",
                organization="Example Organization",
                official_url="https://example.org/apply",
                discovery_url="https://example.org/listing",
                country="India",
                location="Remote",
                work_arrangement=WorkArrangement.REMOTE,
                compensation_or_support="Compensation not verified",
                application_deadline=None,
                eligibility_requirements=(),
                evidence=(),
                match_status=MatchStatus.STRONG_MATCH,
                match_reasons=(),
                missing_evidence=("Paid compensation",),
                last_verified_at=datetime(2030, 1, 1, tzinfo=UTC),
                category_details=TechnologyWorkDetails(
                    employment_kind="job", paid_compensation_verified=False,
                ),
            )

    def test_english_french_opportunity_is_classified_as_language_international(self):
        opportunity = sample_opportunity(
            OpportunityCategory.LANGUAGE_INTERNATIONAL,
            LanguageInternationalDetails(languages=("English", "French"), opportunity_kind="bilingual_internship"),
        )
        self.assertEqual(opportunity.category, OpportunityCategory.LANGUAGE_INTERNATIONAL)
        self.assertIn("French", opportunity.category_details.languages)


def strong_opportunity(category, details, **overrides):
    """Build the strongest record the shared contract should accept."""
    fields = {
        "identifier": "official:example:strong",
        "category": category,
        "title": "Strong opportunity",
        "organization": "Example Organization",
        "official_url": "https://example.org/apply",
        "discovery_url": "https://example.org/listing",
        "country": "France",
        "location": "Paris",
        "work_arrangement": WorkArrangement.NOT_APPLICABLE,
        "compensation_or_support": "Verified support",
        "application_deadline": None,
        "eligibility_requirements": ("Applicant nationality is eligible.",),
        "evidence": (
            EvidenceProvenance(
                claim="Official eligibility page",
                source_url="https://example.org/apply",
                source_type="official_organization",
                retrieved_at=datetime(2030, 1, 1, tzinfo=UTC),
                confidence="high",
            ),
        ),
        "match_status": MatchStatus.STRONG_MATCH,
        "match_reasons": ("Every required gate was verified on an official page.",),
        "missing_evidence": (),
        "last_verified_at": datetime(2030, 1, 1, tzinfo=UTC),
        "category_details": details,
    }
    fields.update(overrides)
    return Opportunity(**fields)


VERIFIED_SCHOLARSHIP = ScholarshipDetails(
    degree_level="Master's",
    full_tuition_verified=True,
    living_support_verified=True,
    nationality_eligibility="eligible",
    destination_eligibility="eligible",
    application_location_eligibility="eligible",
)

VERIFIED_TECH = TechnologyWorkDetails(
    employment_kind="job",
    paid_compensation_verified=True,
    work_authorization_eligibility="eligible",
    remote_eligibility="eligible",
    remote_scope="worldwide",
)


class StrongMatchEvidenceTests(unittest.TestCase):
    """Unknown eligibility must never be promoted to a strong match."""

    def test_verified_records_can_still_reach_strong_match(self):
        scholarship = strong_opportunity(OpportunityCategory.MASTERS_SCHOLARSHIP, VERIFIED_SCHOLARSHIP)
        job = strong_opportunity(
            OpportunityCategory.TECHNOLOGY_JOB, VERIFIED_TECH, work_arrangement=WorkArrangement.REMOTE
        )
        self.assertEqual(scholarship.match_status, MatchStatus.STRONG_MATCH)
        self.assertEqual(job.match_status, MatchStatus.STRONG_MATCH)

    def test_strong_match_requires_at_least_one_evidence_record(self):
        with self.assertRaises(ValueError) as raised:
            strong_opportunity(OpportunityCategory.MASTERS_SCHOLARSHIP, VERIFIED_SCHOLARSHIP, evidence=())
        self.assertIn("evidence", str(raised.exception).lower())

    def test_unverified_paid_compensation_blocks_strong_match(self):
        details = TechnologyWorkDetails(
            employment_kind="job",
            paid_compensation_verified=False,
            work_authorization_eligibility="eligible",
            remote_eligibility="eligible",
        )
        with self.assertRaises(ValueError) as raised:
            strong_opportunity(OpportunityCategory.TECHNOLOGY_JOB, details)
        self.assertIn("paid_compensation_verified", str(raised.exception))

    def test_unknown_work_authorization_blocks_strong_match(self):
        details = TechnologyWorkDetails(
            employment_kind="job",
            paid_compensation_verified=True,
            work_authorization_eligibility="unknown",
            remote_eligibility="eligible",
        )
        with self.assertRaises(ValueError) as raised:
            strong_opportunity(OpportunityCategory.TECHNOLOGY_JOB, details)
        self.assertIn("work_authorization_eligibility", str(raised.exception))

    def test_unknown_remote_eligibility_blocks_strong_match(self):
        details = TechnologyWorkDetails(
            employment_kind="job",
            paid_compensation_verified=True,
            work_authorization_eligibility="eligible",
            remote_eligibility="",
        )
        with self.assertRaises(ValueError) as raised:
            strong_opportunity(OpportunityCategory.TECHNOLOGY_JOB, details)
        self.assertIn("remote_eligibility", str(raised.exception))

    def test_unknown_nationality_blocks_a_scholarship_strong_match(self):
        details = ScholarshipDetails(
            degree_level="Master's",
            full_tuition_verified=True,
            living_support_verified=True,
            destination_eligibility="eligible",
            application_location_eligibility="eligible",
        )
        with self.assertRaises(ValueError) as raised:
            strong_opportunity(OpportunityCategory.MASTERS_SCHOLARSHIP, details)
        self.assertIn("nationality_eligibility", str(raised.exception))

    def test_unverified_living_support_blocks_a_scholarship_strong_match(self):
        details = ScholarshipDetails(
            degree_level="Master's",
            full_tuition_verified=True,
            living_support_verified=False,
            nationality_eligibility="eligible",
            destination_eligibility="eligible",
            application_location_eligibility="eligible",
        )
        with self.assertRaises(ValueError) as raised:
            strong_opportunity(OpportunityCategory.MASTERS_SCHOLARSHIP, details)
        self.assertIn("living_support_verified", str(raised.exception))

    def test_unknown_music_qualification_blocks_strong_match(self):
        details = MusicCreativeDetails(
            opportunity_kind="festival",
            notation_required="not_required",
            music_qualification_required="unknown",
        )
        with self.assertRaises(ValueError) as raised:
            strong_opportunity(OpportunityCategory.MUSIC_CREATIVE, details)
        self.assertIn("music_qualification_required", str(raised.exception))

    def test_unknown_language_proficiency_blocks_strong_match(self):
        details = LanguageInternationalDetails(
            languages=("English", "French"),
            opportunity_kind="fellowship",
            language_proficiency_requirements="unknown",
        )
        with self.assertRaises(ValueError) as raised:
            strong_opportunity(OpportunityCategory.LANGUAGE_INTERNATIONAL, details)
        self.assertIn("language_proficiency_requirements", str(raised.exception))

    def test_unknown_eligibility_is_representable_without_downgrading_records(self):
        details = TechnologyWorkDetails(employment_kind="job", paid_compensation_verified=True)
        pending = strong_opportunity(
            OpportunityCategory.TECHNOLOGY_JOB,
            details,
            match_status=MatchStatus.NEEDS_VERIFICATION,
            missing_evidence=("Indian remote-work authorization",),
        )
        self.assertEqual(pending.match_status, MatchStatus.NEEDS_VERIFICATION)
        self.assertEqual(pending.category_details.work_authorization_eligibility, "unknown")
        self.assertEqual(pending.missing_evidence, ("Indian remote-work authorization",))

    def test_non_blocking_unknowns_are_preserved_as_unresolved_notes(self):
        scholarship = strong_opportunity(
            OpportunityCategory.MASTERS_SCHOLARSHIP,
            VERIFIED_SCHOLARSHIP,
            unresolved_notes=("Residence-country eligibility was not stated.",),
        )
        self.assertEqual(
            scholarship.unresolved_notes, ("Residence-country eligibility was not stated.",)
        )
        self.assertEqual(scholarship.missing_evidence, ())

    def test_is_unknown_recognizes_blank_and_unverified_spellings(self):
        for value in (None, "", "   ", "unknown", "Unknown", "not verified", "unverified", "not stated"):
            with self.subTest(value=value):
                self.assertTrue(is_unknown(value))
        for value in ("eligible", "excluded", "required", "not_required", "verified"):
            with self.subTest(value=value):
                self.assertFalse(is_unknown(value))


if __name__ == "__main__":
    unittest.main()
