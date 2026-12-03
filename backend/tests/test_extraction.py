import unittest
from unittest import mock

from app.services import cv_extractor as cx
from app.services.job_sources import getonbrd

CV_LINES = """PERSONA PRUEBA
DATA ANALYST
+56 9 1111 2222 | persona@example.com | LinkedIn: linkedin.com/in/persona | Portafolio: persona.github.io
RESUMEN PROFESIONAL
Ingeniero con experiencia en datos.
EXPERIENCIA PROFESIONAL
Empresa Uno — Analista de datos  |  jul. 2024 – dic. 2025
• Diseñé integraciones de datos desde múltiples fuentes,
aplicando validación.
• Elaboré indicadores de gestión.
Empresa Dos — Práctica profesional  |  feb. 2023 – abr. 2023
• Analicé incidentes.
COMPETENCIAS TÉCNICAS
• Programación: Python, SQL
• Análisis y preparación: Limpieza, transformación, normalización y validación de datos
• Herramientas: Git, Docker
PROYECTOS DESTACADOS
Proyecto X — Plataforma: Sistema de análisis de imágenes con
modelos de Deep Learning.
CERTIFICACIONES E IDIOMAS
• Introducción al Análisis de Datos — Instituto Ejemplo (2025)
Español nativo | Inglés intermedio
"""


class CvExtractorTests(unittest.TestCase):
    def setUp(self):
        with mock.patch.object(cx, "_read_docx", return_value=CV_LINES):
            self.result = cx.extract_cv(b"PK\x03\x04", ".docx")

    def test_profile_fields(self):
        profile = self.result["profile_candidates"]
        self.assertEqual(profile["full_name"], "PERSONA PRUEBA")
        self.assertEqual(profile["professional_title"], "DATA ANALYST")
        self.assertEqual(profile["linkedin_url"], "https://linkedin.com/in/persona")
        self.assertEqual(profile["portfolio_url"], "https://persona.github.io")

    def test_experiences_are_separated_with_month_precision(self):
        first, second = self.result["experiences"]
        self.assertEqual((first["company"], first["position"]), ("Empresa Uno", "Analista de datos"))
        self.assertEqual((first["start_date"], first["end_date"]), ("2024-07-01", "2025-12-31"))
        self.assertEqual(first["description_candidate"].count("•"), 2, "wrapped bullet lines must be joined")
        self.assertIn("aplicando validación", first["description_candidate"])
        self.assertEqual(second["end_date"], "2023-04-30")

    def test_skills_drop_group_labels_and_keep_phrases(self):
        names = {s["name"]: s["category"] for s in self.result["skills"]}
        self.assertIn("Python", names)
        self.assertNotIn("Programación: Python", names)
        self.assertEqual(names["Git"], "tool")
        self.assertIn("Limpieza, transformación, normalización y validación de datos", names)

    def test_projects_certifications_and_languages_are_separate(self):
        self.assertEqual([p["name"] for p in self.result["projects"]], ["Proyecto X — Plataforma"])
        self.assertEqual(self.result["certification_candidates"], ["Introducción al Análisis de Datos — Instituto Ejemplo (2025)"])
        self.assertEqual(self.result["languages"], ["Español nativo", "Inglés intermedio"])


class FeedTests(unittest.TestCase):
    def test_only_https_getonbrd_urls_are_kept(self):
        self.assertEqual(getonbrd.safe_url("https://www.getonbrd.com/jobs/x"), "https://www.getonbrd.com/jobs/x")
        for bad in ("javascript:alert(1)", "http://www.getonbrd.com/jobs/x", "https://evil.example/jobs",
                    "https://getonbrd.com.evil.example/x", "data:text/html,x", None):
            self.assertIsNone(getonbrd.safe_url(bad), bad)

    def test_feed_with_dtd_is_rejected(self):
        payload = b'<?xml version="1.0"?><!DOCTYPE x [<!ENTITY a "aaaa">]><source><job/></source>'
        response = mock.MagicMock()
        response.__enter__.return_value.read.return_value = payload
        with mock.patch("urllib.request.urlopen", return_value=response):
            with self.assertRaises(ValueError):
                getonbrd.fetch_feed()

    def test_salary_and_dates_are_parsed(self):
        from xml.etree import ElementTree
        job = ElementTree.fromstring(
            "<job><id>dev-x</id><title>Dev</title><url>javascript:alert(1)</url><country>Chile, Remote</country>"
            "<salary>1900 - 2800 USD/month</salary><experience>No experience required</experience>"
            "<date>2026-11-19 13:37:24 UTC</date><expire>03/01/2027</expire></job>")
        offer = getonbrd.normalize(job)
        self.assertEqual(offer["url"], "https://www.getonbrd.com/jobs/dev-x")
        self.assertEqual((offer["min_salary"], offer["max_salary"], offer["salary_currency"]), (1900, 2800, "USD"))
        self.assertEqual(offer["seniority"], "Trainee")
        self.assertTrue(offer["remote"])
        self.assertEqual(offer["expires_at"].strftime("%Y-%m-%d"), "2027-01-03")


if __name__ == "__main__":
    unittest.main()
