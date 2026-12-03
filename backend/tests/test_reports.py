"""Fase 8: formato del reporte diario y cálculos de métricas (sin base de datos)."""
import unittest
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace
from unittest import mock

from app import report
from app.services import metrics

HEALTH = {"discovery": {"ok": True, "status": "ok", "last_run_at": None},
          "gmail": {"ok": False, "status": "reauthorize", "last_sync_status": "ok", "last_sync_at": None},
          "autonomy": {"ok": False, "mode": "autonomous", "paused": True, "paused_reason": "3 fallos seguidos"},
          "report": {"smtp_configured": False, "report_time": "20:00"}}
PENDING = {key: 0 for key in report.PENDING_LABELS} | {"email_alerts": 2}
KPIS = {"submitted": 4, "response_rate": 0.5, "interview_rate": 0.25, "offers_received": 0, "rejected": 1,
        "median_days_to_response": 3.0, "submitted_last_7_days": 2, "apta_active": 5}


def data(**kw):
    base = {"date": "2026-11-30", "sent": [], "changes": [], "mail_counts": {}, "mail_alerts": [], "new_offers": [], "followups": [],
            "pending": PENDING, "health": HEALTH, "kpis": KPIS}
    return {**base, **kw}


class ReportFormatTests(unittest.TestCase):
    def test_untrusted_text_is_escaped_and_unsafe_links_dropped(self):
        evil = data(new_offers=[{"title": "<script>alert(1)</script>Dev", "company": "<img src=x onerror=1>", "score": 90,
                                 "url": "javascript:alert(1)"}],
                    sent=[{"company": "Acme", "role": "Dev", "url": "https://pilot-ats.invalid/jobs/1", "sandbox": True, "at": "10:00"}])
        page = report.render_html(evil)
        self.assertNotIn("<script>", page)
        self.assertNotIn("<img", page)
        self.assertNotIn("javascript:", page)
        self.assertNotIn('href="https://pilot-ats.invalid', page)
        self.assertIn("&lt;script&gt;", page)

    def test_subject_counts_only_real_submissions_and_alerts(self):
        d = data(sent=[{"company": "A", "role": "R", "url": "", "sandbox": True, "at": "09:00"},
                       {"company": "B", "role": "S", "url": "https://x.cl/1", "sandbox": False, "at": "10:00"}])
        self.assertEqual(report.subject(d), "AI Job Hunter · 30-11-2026 · 1 enviadas · 2 alertas")

    def test_text_version_reports_problems(self):
        text = report.render_text(data())
        self.assertIn("REVISAR · Gmail: reauthorize", text)
        self.assertIn("DETENIDA: 3 fallos seguidos", text)
        self.assertIn("Alertas de correo sin atender: 2", text)

    def test_message_has_text_and_html_parts(self):
        mail = report.message(data())
        self.assertEqual([p.get_content_type() for p in mail.iter_parts()], ["text/plain", "text/html"])

    def test_recipient_is_masked(self):
        self.assertEqual(report._mask("persona@gmail.com"), "p***@gmail.com")


class DeliveryTests(unittest.TestCase):
    def test_followups_are_listed(self):
        text = report.render_text(data(followups=[{"id": 1, "company": "Acme", "role": "Dev", "url": "https://acme.cl/1", "days": 14}]))
        self.assertIn("Acme — Dev: 14 días", text)
        self.assertIn("Sin respuesta", report.render_html(data(followups=[{"id": 1, "company": "A", "role": "R", "url": "", "days": 12}])))

    def test_channel_preference_smtp_then_gmail(self):
        with mock.patch.object(report, "smtp_configured", return_value=True):
            self.assertEqual(report.channel(), "smtp")
        with mock.patch.object(report, "smtp_configured", return_value=False), mock.patch.object(report, "gmail_send_ready", return_value=True):
            self.assertEqual(report.channel(), "gmail_api")
        with mock.patch.object(report, "smtp_configured", return_value=False), mock.patch.object(report, "gmail_send_ready", return_value=False):
            self.assertIsNone(report.channel())

    def test_gmail_send_only_to_the_report_address(self):
        from app.services.gmail_client import GmailError
        mail = report.message(data())
        del mail["To"]
        mail["To"] = "otra-persona@example.com"
        with mock.patch("app.services.gmail_client.send_raw") as send_raw:
            with self.assertRaises(GmailError):
                report._deliver(mail, "gmail_api")
            send_raw.assert_not_called()

    def test_message_id_marks_own_reports(self):
        mail = report.message(data())
        self.assertTrue(mail["Message-ID"].rstrip(">").endswith("@ai-job-hunter.local"))
        self.assertEqual(mail["X-AI-Job-Hunter"], "daily-report")

    def test_gmail_delivery_is_verified_by_inbox_label(self):
        with mock.patch.object(report, "SessionLocal") as session, \
             mock.patch("app.services.email_sync.read_access_token", return_value="t"), \
             mock.patch("app.services.gmail_client._get", return_value={"labelIds": ["SENT", "INBOX"]}) as get:
            run = SimpleNamespace(status="sent", message_id="gmail:18c0ffee", verified_at=None)
            session.return_value.__enter__.return_value.get.return_value = run
            self.assertTrue(report.verify_delivery(1))
            self.assertIn("/messages/18c0ffee", get.call_args[0][0])


class MetricTests(unittest.TestCase):
    def test_rates_and_response_time(self):
        self.assertIsNone(metrics.rate(1, 0))
        self.assertEqual(metrics.rate(1, 4), 0.25)
        t0 = datetime(2026, 11, 1, tzinfo=timezone.utc)
        apps = [SimpleNamespace(id=1, submitted_at=t0), SimpleNamespace(id=2, submitted_at=t0), SimpleNamespace(id=3, submitted_at=None)]
        events = [SimpleNamespace(application_id=1, to_status="submitted", occurred_at=t0),
                  SimpleNamespace(application_id=1, to_status="interview", occurred_at=t0 + timedelta(days=3)),
                  SimpleNamespace(application_id=1, to_status="rejected", occurred_at=t0 + timedelta(days=9))]
        self.assertEqual(metrics.first_response_days(apps, events), [3.0])

    def test_sandbox_applications_are_identified(self):
        self.assertTrue(metrics.is_sandbox(SimpleNamespace(job_url="https://pilot-ats.invalid/jobs/PILOT-PY-JR")))
        self.assertFalse(metrics.is_sandbox(SimpleNamespace(job_url="https://www.getonbrd.com/jobs/x")))

    def test_source_labels(self):
        self.assertEqual(metrics.source_label("lever:fintual"), "Fintual (Lever)")
        self.assertEqual(metrics.source_label("getonbrd"), "Get on Board")


if __name__ == "__main__":
    unittest.main()
