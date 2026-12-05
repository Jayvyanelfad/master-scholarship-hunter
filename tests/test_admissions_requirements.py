import unittest

from my_actor.admissions_requirements import extract_admission_requirements


class AdmissionsRequirementTests(unittest.TestCase):
    def test_required_exam_is_retained_not_rejected(self):
        requirements = extract_admission_requirements("Applicants must submit an IELTS score of 6.5. GRE is optional.")
        self.assertEqual(requirements[0]["requirement"], "IELTS")
        self.assertEqual(requirements[0]["status"], "required")
        self.assertEqual(requirements[1]["status"], "optional")

    def test_waiver_is_classified(self):
        result = extract_admission_requirements("TOEFL may be waived for English-medium degrees.")
        self.assertEqual(result[0]["status"], "waivable")


if __name__ == "__main__":
    unittest.main()
