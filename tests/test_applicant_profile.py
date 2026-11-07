"""Contract tests for the centralized Opportunity Hunter applicant profile."""

from dataclasses import replace
import unittest

from my_actor.applicant_profile import (
    APPLICANT_PROFILE,
    EvidenceStatus,
    Language,
)
from my_actor.profile_rules import STUDENT_PROFILE


class ApplicantProfileTests(unittest.TestCase):
    def test_profile_contains_verified_personal_education_and_project_data(self):
        profile = APPLICANT_PROFILE
        self.assertEqual(profile.citizenship, "Beninese")
        self.assertEqual(profile.current_location.country, "India")
        self.assertEqual(profile.current_location.city, "Pune")
        self.assertEqual(profile.education.degree, "B.Tech Computer Science and Engineering")
        self.assertEqual(profile.education.institution, "Symbiosis Institute of Technology, Pune")
        self.assertEqual(profile.education.period, "2023–2027")
        self.assertEqual(profile.education.expected_completion_year, 2027)
        self.assertEqual(
            {item.name for item in profile.projects},
            {
                "CareerPath AI", "Master Scholarship Hunter", "CyberShield AI",
                "Suryoday Vrudhashram multilingual website", "StudyLens", "DoKpon",
            },
        )
        self.assertIn("Python", profile.technical_skills)
        self.assertIn("Apify", profile.technical_skills)
        self.assertEqual(profile.language_level(Language.ENGLISH), "fluent")
        self.assertEqual(profile.language_level(Language.FRENCH), "fluent")
        self.assertEqual(profile.language_level(Language.FON), "fluent")

    def test_unknown_work_authorization_remains_unknown(self):
        authorization = APPLICANT_PROFILE.career_preferences.work_authorization_in_india
        self.assertIsNone(authorization.value)
        self.assertEqual(authorization.status, EvidenceStatus.UNKNOWN)

    def test_technology_preferences_are_paid_remote_and_no_relocation(self):
        preferences = APPLICANT_PROFILE.career_preferences
        self.assertTrue(preferences.paid_jobs_only)
        self.assertTrue(preferences.paid_internships_only)
        self.assertTrue(preferences.remote_only)
        self.assertTrue(preferences.no_relocation)

    def test_music_support_is_accepted_but_qualification_is_unverified(self):
        music = APPLICANT_PROFILE.music_preferences
        self.assertEqual(music.instrument, "Saxophone")
        self.assertTrue(music.accepts_paid_opportunities)
        self.assertTrue(music.accepts_meaningful_non_salary_support)
        self.assertFalse(music.classical_music_only)
        self.assertTrue(music.holds_music_diploma.value)
        self.assertEqual(music.reads_sheet_notation.value, False)
        self.assertEqual(music.formal_qualification.status, EvidenceStatus.UNKNOWN)
        self.assertIsNone(music.formal_qualification.value)

    def test_scholarship_profile_preserves_legacy_strict_preferences(self):
        scholarship = APPLICANT_PROFILE.scholarship_preferences
        self.assertTrue(scholarship.masters_only)
        self.assertTrue(scholarship.fully_funded_only)
        self.assertTrue(scholarship.require_full_tuition_and_living_support)
        self.assertIn("Germany", scholarship.preferred_destinations)

    def test_legacy_scholarship_contract_is_sourced_from_shared_profile(self):
        self.assertEqual(STUDENT_PROFILE, APPLICANT_PROFILE.legacy_scholarship_profile())

    def test_every_legacy_field_is_derived_from_the_profile_not_hardcoded(self):
        """Editing shared profile data must change the derived scholarship contract."""
        profile = APPLICANT_PROFILE
        modified = replace(
            profile,
            citizenship="Nigerian",
            education=replace(
                profile.education, expected_completion_year=2031, expected_completion_month=3
            ),
            scholarship_preferences=replace(
                profile.scholarship_preferences,
                citizenship="Nigerian",
                citizenship_country="Nigeria",
                target_degree_level="Doctorate",
                target_field="Data Science",
                legacy_cgpa=8.5,
                preferred_destinations=("Canada",),
            ),
        )
        legacy = modified.legacy_scholarship_profile()

        self.assertEqual(legacy["nationality"], "Nigeria")
        self.assertEqual(legacy["degree"], "Doctorate")
        self.assertEqual(legacy["field"], "Data Science")
        self.assertEqual(legacy["cgpa"], 8.5)
        self.assertEqual(legacy["expected_btech_completion"], "2031-03")
        self.assertEqual(legacy["preferred_destinations"], ["Canada"])

    def test_profile_citizenship_country_matches_the_demonym(self):
        preferences = APPLICANT_PROFILE.scholarship_preferences
        self.assertTrue(preferences.citizenship.startswith("Benin"))
        self.assertEqual(preferences.citizenship_country, "Benin")

    def test_scholarship_profile_targets_full_tuition_plus_living(self):
        scholarship = APPLICANT_PROFILE.scholarship_preferences
        self.assertEqual(scholarship.target_degree_level, "Master")
        self.assertIn("Computer Science", scholarship.target_field)
        self.assertTrue(scholarship.require_full_tuition_and_living_support)


if __name__ == "__main__":
    unittest.main()
