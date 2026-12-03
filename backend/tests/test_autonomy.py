"""Fase 7: reglas de la política, límites, respuestas estándar y decisiones (sin base de datos)."""
import unittest
from datetime import datetime, timedelta
from types import SimpleNamespace
from unittest import mock
from zoneinfo import ZoneInfo

from pydantic import ValidationError

from app.services import autonomy

TZ = ZoneInfo("America/Santiago")


def offer(**kw):
    evaluation = SimpleNamespace(decision="apta", score=92, exclusions=[], profile_type="software_developer")
    base = dict(id=1, title="Desarrollador Python Junior", company="Acme", requirements="Python y SQL", seniority="Junior",
                remote_modality="hybrid", countries=["Chile"], city="Santiago", min_salary=None, max_salary=None,
                salary_currency=None, status="active", expires_at=None, evaluation=evaluation, source="pilot")
    base.update(kw)
    return SimpleNamespace(**base)


def rules(item, **config):
    with mock.patch.object(autonomy.svc, "duplicate_reason", return_value=None), \
         mock.patch.object(autonomy.svc, "channel_for", side_effect=lambda o: "pilot_ats" if o.source == "pilot" else "assisted"):
        return autonomy.offer_rules(None, item, autonomy.PolicyConfig(**config))


def failed(reasons):
    return {r["rule"] for r in reasons if not r["ok"]}


class OfferRuleTests(unittest.TestCase):
    def test_compatible_offer_is_allowed(self):
        reasons = rules(offer())
        self.assertEqual(failed(reasons), set())
        self.assertEqual(autonomy.outcome_of(reasons), "allowed")

    def test_low_score_exclusions_and_excluded_company_block(self):
        item = offer(evaluation=SimpleNamespace(decision="apta", score=80, exclusions=["Inglés C1 excluyente"], profile_type="software_developer"))
        reasons = rules(item, exclude_companies=["acme"])
        self.assertEqual(failed(reasons), {"puntaje", "excluyentes", "empresas excluidas"})
        self.assertEqual(autonomy.outcome_of(reasons), "blocked")

    def test_salary_rules(self):
        self.assertIn("renta", failed(rules(offer(max_salary=900_000, salary_currency="CLP"), min_salary=1_200_000)))
        self.assertEqual(failed(rules(offer(max_salary=1_500_000, salary_currency="CLP"), min_salary=1_200_000)), set())
        unknown = rules(offer(), min_salary=1_200_000, unknown_salary="human")
        self.assertEqual(autonomy.outcome_of(unknown), "needs_human")

    def test_location_and_modality(self):
        self.assertIn("ubicación", failed(rules(offer(countries=["Argentina"]))))
        self.assertEqual(failed(rules(offer(remote_modality="fully_remote", countries=[]))), set())
        self.assertIn("ciudad", failed(rules(offer(city="Concepción"), cities=["Santiago"])))
        self.assertIn("modalidad", failed(rules(offer(remote_modality="no_remote"), modalities=["fully_remote", "hybrid"])))

    def test_real_platforms_need_a_person(self):
        reasons = rules(offer(source="getonbrd"))
        self.assertEqual(failed(reasons), {"canal"})
        self.assertEqual(autonomy.outcome_of(reasons), "needs_human")

    def test_missing_data_asks_for_a_person_instead_of_guessing(self):
        reasons = rules(offer(seniority=None, remote_modality=None))
        self.assertEqual(autonomy.outcome_of(reasons), "needs_human")


class LimitTests(unittest.TestCase):
    def db(self, last=None, hour=0):
        db = mock.MagicMock()
        db.query.return_value.filter.return_value.scalar.return_value = hour
        db.query.return_value.scalar.return_value = last
        return db

    def check(self, now, usage=0, **kw):
        with mock.patch.object(autonomy.svc, "daily_usage", return_value=usage):
            return failed(autonomy.limit_rules(self.db(**kw), autonomy.PolicyConfig(), now))

    def test_window_weekdays_and_limits(self):
        monday_10 = datetime(2026, 11, 30, 10, tzinfo=TZ)
        self.assertEqual(self.check(monday_10), set())
        self.assertIn("horario", self.check(monday_10.replace(hour=21)))
        self.assertIn("día", self.check(datetime(2026, 11, 29, 10, tzinfo=TZ)))  # domingo
        self.assertIn("límite diario", self.check(monday_10, usage=5))
        self.assertIn("límite por hora", self.check(monday_10, hour=2))
        self.assertIn("pausa entre envíos", self.check(monday_10, last=monday_10 - timedelta(minutes=5)))

    def test_limits_defer_not_block(self):
        self.assertEqual(autonomy.outcome_of([{"rule": "horario", "ok": False, "detail": "", "kind": "defer"}]), "deferred")


class ConfigTests(unittest.TestCase):
    def test_defaults_are_safe(self):
        config = autonomy.PolicyConfig()
        self.assertEqual(config.mode, "manual")
        self.assertEqual(config.decisions, ["apta"])
        self.assertEqual(config.standing_consents, [])

    def test_invalid_values_are_rejected(self):
        for bad in ({"decisions": ["no_cumple"]}, {"min_score": 10}, {"window": {"start": "25:00"}},
                    {"window": {"weekdays": [7]}}, {"channels": ["getonbrd"]}, {"mode": "turbo"}):
            with self.assertRaises(ValidationError):
                autonomy.PolicyConfig(**bad)


class StandardAnswerTests(unittest.TestCase):
    def test_only_exact_questions_are_filled_and_package_needs_reapproval(self):
        package = SimpleNamespace(status="approved", approved_digest="x", answers=[
            {"question": "¿Cuál es tu pretensión de renta líquida mensual (CLP)?", "answer": "", "status": "pending"},
            {"question": "¿Por qué te interesa este cargo?", "answer": "", "status": "pending"}])
        config = autonomy.PolicyConfig(standard_answers=[{"question": "¿cuál es tu pretensión de renta líquida mensual (clp)?", "answer": "A convenir"}])
        self.assertEqual(autonomy.apply_standard_answers(package, config, 4), 1)
        self.assertEqual(package.answers[0]["status"], "answered")
        self.assertIn("política v4", package.answers[0]["source"])
        self.assertEqual(package.answers[1]["status"], "pending")
        self.assertEqual((package.status, package.approved_digest), ("draft", None))

    def test_company_placeholder_serves_every_company(self):
        package = SimpleNamespace(status="draft", approved_digest=None, offer=SimpleNamespace(company="Acme SpA"), answers=[
            {"question": "¿Por qué te interesa trabajar en Acme SpA?", "answer": "", "status": "pending"}])
        config = autonomy.PolicyConfig(standard_answers=[{"question": "¿Por qué te interesa trabajar en {empresa}?",
                                                          "answer": "Valoro el trabajo de {empresa} en tecnología."}])
        self.assertEqual(autonomy.apply_standard_answers(package, config, 2), 1)
        self.assertEqual(package.answers[0]["answer"], "Valoro el trabajo de Acme SpA en tecnología.")


if __name__ == "__main__":
    unittest.main()
