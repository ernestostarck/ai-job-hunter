"""G-F.1: comportamiento de APScheduler y de la sincronización de Gmail ante retrasos, solapes y cortes.

Diagnóstico que documentan estas pruebas (pasadas omitidas del 30-11 a las 20:38, 20:43 y 20:58): el equipo entró en
espera moderna; al despertar, APScheduler encontró la hora de la pasada vencida hace más de misfire_grace_time (1 s por
defecto, la sincronización no lo define) y la descartó como «missed» (con coalesce, las vencidas se juntan en una).
La siguiente pasada partió del checkpoint guardado: no se pierden correos, solo se atrasa su procesamiento.

- SchedulerConfigTests: la configuración real que registra app.main (sin arrancar el scheduler).
- SchedulerBehaviourTests: APScheduler real con trabajos de prueba (sin base ni Gmail).
- SyncResilienceTests: email_sync contra PostgreSQL desechable (Gmail simulado; nunca se envía nada).
"""
import asyncio
import logging
import threading
import time
import unittest
from datetime import datetime, timedelta, timezone
from unittest import mock

from apscheduler.schedulers.background import BackgroundScheduler

from tests.test_email_sync import SyncTestCase, raw


class SchedulerConfigTests(unittest.TestCase):
    """Lo que app.main registra de verdad (lifespan), con el scheduler sustituido para que no arranque."""

    def registered_jobs(self):
        from app import main
        scheduler = BackgroundScheduler(timezone=main.scheduler.timezone)
        with mock.patch.object(main, "scheduler", scheduler), mock.patch.object(scheduler, "start"), \
                mock.patch.object(main.settings, "scheduler_enabled", True):
            async def run():
                async with main.lifespan(main.app):
                    return {job.id: job for job in scheduler.get_jobs()}
            jobs = asyncio.run(run())
        return scheduler, jobs

    def effective(self, scheduler, job, name):
        # Antes de arrancar, APScheduler deja sin fijar lo no indicado: se aplica el valor por defecto del scheduler.
        return getattr(job, name, scheduler._job_defaults[name])

    def test_gmail_job_configuration(self):
        from app.core.config import settings
        scheduler, jobs = self.registered_jobs()
        job = jobs["gmail-sync"]
        self.assertEqual(job.trigger.interval, timedelta(minutes=settings.gmail_poll_minutes))
        self.assertTrue(self.effective(scheduler, job, "coalesce"), "las pasadas vencidas se juntan en una")
        self.assertEqual(self.effective(scheduler, job, "max_instances"), 1, "nunca dos pasadas a la vez en el proceso")
        # Documenta el origen de las pasadas omitidas: tolerancia de 1 s (valor por defecto de APScheduler).
        self.assertEqual(self.effective(scheduler, job, "misfire_grace_time"), 1)

    def test_scheduler_is_disabled_when_configured_so(self):
        from app import main
        scheduler = BackgroundScheduler()
        with mock.patch.object(main, "scheduler", scheduler), mock.patch.object(main.settings, "scheduler_enabled", False):
            async def run():
                async with main.lifespan(main.app):
                    return scheduler.get_jobs()
            self.assertEqual(asyncio.run(run()), [])


class SchedulerBehaviourTests(unittest.TestCase):
    """APScheduler real: lo que ocurre con una pasada larga y con un despertar tardío (espera del equipo)."""

    def setUp(self):
        self.scheduler = BackgroundScheduler(timezone=timezone.utc)
        self.addCleanup(lambda: self.scheduler.shutdown(wait=True) if self.scheduler.running else None)

    def test_run_longer_than_the_interval_never_overlaps(self):
        active, peak, runs = [0], [0], [0]
        lock = threading.Lock()

        def slow():
            with lock:
                active[0] += 1
                peak[0] = max(peak[0], active[0])
            time.sleep(1.6)
            with lock:
                active[0] -= 1
                runs[0] += 1

        self.scheduler.add_job(slow, "interval", seconds=0.5, coalesce=True, max_instances=1,
                               next_run_time=datetime.now(timezone.utc))
        with self.assertLogs("apscheduler", level="WARNING") as logs:
            self.scheduler.start()
            time.sleep(3.6)
        self.scheduler.shutdown(wait=True)
        self.assertEqual(peak[0], 1, "nunca hay dos ejecuciones simultáneas")
        self.assertGreaterEqual(runs[0], 2)
        self.assertTrue(any("maximum number of running instances reached" in line for line in logs.output),
                        "las ejecuciones que se solaparían se omiten y quedan registradas")

    def test_late_wakeup_beyond_the_grace_time_is_skipped_and_the_next_run_resumes(self):
        runs = []
        # Simula el despertar tras la espera del equipo: la ejecución debía ocurrir hace 2 s (tolerancia por defecto: 1 s).
        self.scheduler.add_job(lambda: runs.append(time.monotonic()), "interval", seconds=3, coalesce=True, max_instances=1,
                               next_run_time=datetime.now(timezone.utc) - timedelta(seconds=2))
        started = time.monotonic()
        with self.assertLogs("apscheduler", level="WARNING") as logs:
            self.scheduler.start()
            time.sleep(0.5)
            self.assertEqual(runs, [], "la ejecución vencida no se ejecuta")
            time.sleep(1.5)
        self.assertTrue(any("was missed by" in line for line in logs.output), "queda registrada como omitida")
        self.assertEqual(len(runs), 1, "la siguiente ejecución programada sí ocurre (reanudación)")
        self.assertGreater(runs[0] - started, 0.6)

    def test_a_larger_grace_time_would_run_the_late_job(self):
        runs = []
        self.scheduler.add_job(lambda: runs.append(1), "interval", seconds=60, coalesce=True, max_instances=1,
                               misfire_grace_time=600, next_run_time=datetime.now(timezone.utc) - timedelta(seconds=5))
        self.scheduler.start()
        time.sleep(0.8)
        self.assertEqual(runs, [1], "con más tolerancia, la pasada vencida se ejecuta al despertar (una sola vez)")


class SyncResilienceTests(SyncTestCase):
    """Solapes, cortes y reanudación de la sincronización real (email_sync.sync) con Gmail simulado."""

    def test_two_simultaneous_runs_never_overlap(self):
        from app.models import EmailSyncRun
        self.gmail.add(raw("m1", self.at(1), "Tu pedido", "Pedido"))
        inside, release = threading.Event(), threading.Event()
        original = self.gmail.get_message

        def blocking(token, message_id):
            inside.set()
            release.wait(5)
            return original(token, message_id)

        results = {}
        with mock.patch.object(self.gmail_module, "get_message", blocking):
            first = threading.Thread(target=lambda: results.__setitem__("first", self.run_sync()))
            first.start()
            self.assertTrue(inside.wait(5), "la primera pasada está en curso")
            results["second"] = self.run_sync()  # mientras la primera sigue dentro
            release.set()
            first.join(10)
        self.assertEqual(results["second"]["status"], "skipped")
        self.assertEqual(results["first"]["status"], "ok")
        self.db.expire_all()
        runs = self.db.query(EmailSyncRun).filter_by(integration_id=self.integration_row().id).all()
        self.assertEqual(len(runs), 1, "la pasada omitida no crea historial ni procesa nada")
        self.assertEqual(self.gmail.fetched, ["m1"], "cada correo se descarga una sola vez")

    def test_process_killed_mid_run_leaves_a_recoverable_state(self):
        """Corte sin oportunidad de cerrar la pasada (p. ej. contenedor recreado o equipo apagado): SIGKILL simulado."""
        from app.models import EmailSyncItem, EmailSyncRun
        for n in range(4):
            self.gmail.add(raw(f"k{n}", self.at(days=0, hours=4 - n), "Tu pedido", "Pedido"))
        original = self.gmail.get_message

        def killed_on_third(token, message_id):
            if len(self.gmail.fetched) == 2:
                raise SystemExit("proceso terminado")
            return original(token, message_id)

        with mock.patch.object(self.gmail_module, "get_message", killed_on_third), \
                mock.patch.object(self.sync_module, "_abort_run"), self.assertRaises(SystemExit):
            self.run_sync()
        self.db.expire_all()
        integration_id = self.integration_row().id
        [killed] = self.db.query(EmailSyncRun).filter_by(integration_id=integration_id).all()
        self.assertEqual(killed.status, "running", "sin cierre: queda «running» hasta que otra pasada lo detecte")
        self.assertIsNone(self.integration_row().watermark, "el checkpoint no avanzó")
        pending = self.db.query(EmailSyncItem).filter_by(integration_id=integration_id, state="pending").count()
        self.assertEqual(pending, 2, "lo no procesado sigue en la cola")
        self.assertFalse(self.sync_module._sync_lock.locked(), "el candado se libera")

        self.advance(60)  # la siguiente pasada llega después del margen de pasada abandonada
        result = self.run_sync()
        self.db.expire_all()
        self.assertEqual(self.db.get(EmailSyncRun, killed.id).status, "interrupted")
        self.assertEqual(result["status"], "ok")
        states = {i.gmail_id: i.state for i in self.db.query(EmailSyncItem).filter_by(integration_id=integration_id)}
        self.assertEqual(states, {f"k{n}": "done" for n in range(4)})
        self.assertEqual(sorted(self.gmail.fetched), sorted(f"k{n}" for n in range(4)), "ninguno se descarga dos veces")
        self.assertIsNotNone(self.integration_row().watermark, "el checkpoint avanza solo cuando la cola queda al día")

    def test_skipped_runs_lose_nothing_the_next_run_covers_the_window(self):
        """Pasadas omitidas por la espera del equipo: la siguiente parte del checkpoint (menos un día) y procesa todo."""
        self.gmail.add(raw("antes", self.at(hours=3), "Tu pedido", "Pedido"))
        self.run_sync()
        checkpoint = self.integration_row().watermark
        # Durante «la espera» llegan correos y no corre ninguna pasada; luego el reloj salta 20 minutos.
        self.gmail.add(raw("durante1", self.at(hours=1), "Tu pedido", "Pedido"))
        self.gmail.add(raw("durante2", self.at(hours=0), "Tu pedido", "Pedido"))
        self.advance(20)
        result = self.run_sync()
        self.assertEqual(result["status"], "ok")
        self.assertEqual(self.gmail.fetched, ["antes", "durante1", "durante2"])
        self.assertGreater(self.integration_row().watermark, checkpoint)


if __name__ == "__main__":
    logging.basicConfig(level=logging.WARNING)
    unittest.main()
