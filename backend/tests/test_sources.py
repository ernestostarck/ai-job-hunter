import unittest
from unittest import mock

from pydantic import ValidationError

from app.api.sources import CompanySourceCreate, ManualOfferCreate
from app.services.discovery import classify
from app.services.job_sources import ats


class AccessibilityTests(unittest.TestCase):
    def check(self, location, workplace, accessible, modality):
        ok, mode, _ = ats.accessibility(location, workplace)
        self.assertEqual((ok, mode), (accessible, modality), f"{location!r} / {workplace!r}")

    def test_chile_and_regional_remote_are_accessible(self):
        self.check("Santiago, Chile", "hybrid", True, "hybrid")
        self.check("Gran Santiago, Región Metropolitana de Santiago", "onsite", True, "no_remote")
        self.check("Anywhere", "remote", True, "fully_remote")
        self.check("Canada, Central America, South America", "remote", True, "remote_local")
        self.check("LATAM", "Remote", True, "remote_local")

    def test_remote_or_onsite_elsewhere_is_not(self):
        self.check("United States", "remote", False, "remote_local")
        self.check("Bogotá, Colombia", "Hybrid", False, "hybrid")
        self.check("Madrid", "onsite", False, "no_remote")

    def test_seniority_from_title(self):
        cases = {"Software Engineer Intern": "Trainee", "Práctica Profesional TI": "Trainee", "Junior Data Analyst": "Junior",
                 "Senior Backend Engineer": "Senior", "Staff Engineer": "Expert", "Chief Technology Officer": "Expert",
                 "Software Engineer": None}
        for title, expected in cases.items():
            self.assertEqual(ats.infer_seniority(title), expected, title)

    def test_only_https_links(self):
        self.assertEqual(ats.safe_https("https://jobs.lever.co/x/1"), "https://jobs.lever.co/x/1")
        self.assertIsNone(ats.safe_https("javascript:alert(1)"))
        self.assertIsNone(ats.safe_https("http://jobs.lever.co/x/1"))

    def test_invalid_board_is_refused_before_any_request(self):
        with self.assertRaises(ValueError):
            ats.fetch("lever", "../../etc", "X")
        with self.assertRaises(ValueError):
            ats.fetch("workday", "acme", "X")


class ClassificationTests(unittest.TestCase):
    def test_commercial_developer_roles_are_excluded(self):
        for title in ("Business Developer CL", "Sales Development Representative", "SDR Chile"):
            self.assertEqual(classify({"title": title, "category": None})[0], [], title)

    def test_technical_titles_map_to_profiles(self):
        self.assertIn("software_developer", classify({"title": "Desarrollador Full-Stack", "category": None})[0])
        self.assertIn("data_analyst", classify({"title": "Data Analyst Jr", "category": None})[0])
        self.assertIn("ai_engineer", classify({"title": "Machine Learning Engineer", "category": None})[0])


class InputValidationTests(unittest.TestCase):
    def test_manual_offer_requires_https_and_real_text(self):
        base = {"url": "https://www.linkedin.com/jobs/view/1", "title": "Data Analyst", "requirements": "x" * 100}
        ManualOfferCreate(**base)
        with self.assertRaises(ValidationError):
            ManualOfferCreate(**{**base, "url": "http://example.com/job"})
        with self.assertRaises(ValidationError):
            ManualOfferCreate(**{**base, "url": "javascript:alert(1)"})
        with self.assertRaises(ValidationError):
            ManualOfferCreate(**{**base, "requirements": "muy corto"})

    def test_board_identifier_is_restricted(self):
        CompanySourceCreate(company="Fintual", ats="lever", board="fintual")
        for bad in ("../x", "a b", "x/y"):
            with self.assertRaises(ValidationError):
                CompanySourceCreate(company="X", ats="lever", board=bad)


if __name__ == "__main__":
    unittest.main()


class BaseVocabularyTests(unittest.TestCase):
    def test_technologies_are_detected_without_get_on_board_data(self):
        from app.services import discovery
        with mock.patch.object(discovery, "_vocabulary", {}):
            db = mock.MagicMock()
            db.query.return_value.filter.return_value.all.return_value = []
            vocabulary = discovery._tag_vocabulary(db)
        found = discovery.getonbrd.tags_from_text("APIs con FastAPI, PostgreSQL y Docker; deseable React y TypeScript.", vocabulary)
        self.assertTrue({"FastAPI", "PostgreSQL", "Docker", "React", "TypeScript"} <= set(found), found)
