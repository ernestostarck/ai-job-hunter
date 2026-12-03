import unittest
from datetime import date
from types import SimpleNamespace

from app.services import application_prep as prep
from app.services import evaluator as ev


def offer(**overrides):
    base = dict(title="Desarrollador Full-Stack Junior", requirements="", description="", language="es",
                seniority="Junior", remote_modality="hybrid", countries=["Chile"], employment_type="Full time",
                tags=["Python", "React", "SQL"], profile_types=["software_developer"], company="Acme")
    base.update(overrides)
    return SimpleNamespace(**base)


def candidate(years=2.5, english=3):
    return {"years": years, "experience_lines": [], "english": english, "has_degree": True, "country": "Chile",
            "skills_by_profile": {"software_developer": {"python", "react", "sql", "javascript"}},
            "corpus": {"desarr", "python", "datos"}}


class RequirementTests(unittest.TestCase):
    def test_years_ranges_and_plus(self):
        self.assertEqual(ev.extract_requirements(offer(requirements="Mínimo 3 a 5 años de experiencia en backend"))["years_required"], 3)
        self.assertEqual(ev.extract_requirements(offer(requirements="5+ years of software engineering experience"))["years_required"], 5)
        self.assertIsNone(ev.extract_requirements(offer(requirements="Deseable 4 años de experiencia"))["years_required"])

    def test_english_levels(self):
        self.assertEqual(ev.extract_requirements(offer(requirements="Inglés nivel B2"))["english_required"], 4)
        self.assertEqual(ev.extract_requirements(offer(requirements="Fluent English"))["english_required"], 5)
        mandatory = ev.extract_requirements(offer(requirements="Inglés intermedio/avanzado (intermedio excluyente)"))
        self.assertEqual(mandatory["english_required"], 3)

    def test_visa_detection_is_word_based(self):
        self.assertIsNone(ev.extract_requirements(offer(requirements="Capacidad para revisar código"))["authorization"])
        self.assertIsNotNone(ev.extract_requirements(offer(requirements="Must have a valid work visa"))["authorization"])


class DecisionTests(unittest.TestCase):
    def test_good_junior_offer_is_apta(self):
        result = ev.evaluate(offer(requirements="Python y React. 1 año de experiencia"), candidate(), "software_developer")
        self.assertEqual(result["decision"], "apta", result)
        self.assertEqual(result["exclusions"], [])

    def test_hard_requirements_block_regardless_of_score(self):
        for text in ("Al menos 5 años de experiencia", "Inglés avanzado excluyente", "Magíster obligatorio en Ciencia de Datos"):
            result = ev.evaluate(offer(requirements=text), candidate(), "software_developer")
            self.assertEqual(result["decision"], "no_cumple", text)

    def test_onsite_outside_chile_is_excluded(self):
        result = ev.evaluate(offer(countries=["Ecuador"], remote_modality="no_remote"), candidate(), "software_developer")
        self.assertEqual(result["decision"], "no_cumple")

    def test_weights_sum_to_one(self):
        self.assertAlmostEqual(sum(ev.WEIGHTS.values()), 1.0)


class FactualValidationTests(unittest.TestCase):
    def setUp(self):
        self.skills = [SimpleNamespace(name="Python"), SimpleNamespace(name="APIs REST")]
        self.experiences = [SimpleNamespace(company="Universidad X", start_date=date(2024, 1, 1), end_date=date(2025, 12, 31))]
        self.profile = SimpleNamespace(certifications=[{"text": "Foundations of Data Science — Google (2026)"}],
                                       education=[{"text": "Ingeniería Civil en Informática · UNIVERSIDAD X"}])
        self.vocabulary = {"python", "kubernetes", "aws", "rest api"}

    def issues(self, text):
        return prep.validate(text, self.skills, self.experiences, self.profile, offer(), self.vocabulary)

    def test_own_professional_title_is_not_a_technology_claim(self):
        self.vocabulary.add("full-stack")
        self.profile.professional_title = "Full-Stack Developer"
        self.assertEqual(self.issues("Me desempeño como Full-stack developer."), [])
        self.assertTrue(self.issues("Trabajo con full-stack y Kubernetes."))
        del self.profile.professional_title

    def test_true_letter_has_no_errors(self):
        text = "Soy titulado de Ingeniería Civil en Informática. Domino Python y REST API. Trabajé en Universidad X."
        self.assertEqual([i for i in self.issues(text) if i["level"] == "error"], [])

    def test_invented_claims_are_errors(self):
        errors = [i["message"] for i in self.issues("Tengo 7 años con Kubernetes y certificación AWS Solutions Architect.")
                  if i["level"] == "error"]
        self.assertTrue(any("kubernetes" in e for e in errors))
        self.assertTrue(any("7 años" in e for e in errors))
        self.assertTrue(any("certificación" in e for e in errors))

    def test_unknown_organization_is_flagged(self):
        self.assertTrue(any("Google" in i["message"] for i in self.issues("Trabajé en Google durante el verano.")))


if __name__ == "__main__":
    unittest.main()
