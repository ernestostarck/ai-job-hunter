"""OPS.10: las ejecuciones de búsqueda no quedan «running» ante excepciones; recuperación con bloqueo consultivo.

Unitarias: dobles de prueba, sin base ni red. Integración: SOLO contra una base desechable llamada exactamente
«ajh_discovery_test» y con AJH_DISCOVERY_TEST_DB=1 (nunca contra la base real de AI Job Hunter); sin red.
"""
import os
import subprocess
import sys
import threading
import time
import unittest
from datetime import datetime, timedelta, timezone
from unittest import mock

from sqlalchemy import text as sql_text

from app.core.config import settings
from app.services import discovery

INTEGRATION = os.environ.get("AJH_DISCOVERY_TEST_DB") == "1" and settings.postgres_db == "ajh_discovery_test"


# ---------------------------------------------------------------- unitarias: bloqueo consultivo

class FakeConn:
    def __init__(self, acquire=True, unlock=True, fail_on=None):
        self.acquire, self.unlock, self.fail_on, self.events = acquire, unlock, fail_on, []

    def execution_options(self, **options):
        self.events.append(("options", options))
        return self

    def execute(self, statement, params=None):
        sql = str(statement)
        if self.fail_on and self.fail_on in sql:
            self.events.append(("error", sql))
            raise ConnectionError("conexión perdida (simulada)")
        self.events.append(("execute", sql, params))
        value = self.acquire if "pg_try_advisory_lock" in sql else self.unlock
        return mock.Mock(scalar=mock.Mock(return_value=value))

    def invalidate(self):
        self.events.append(("invalidate",))

    def close(self):
        self.events.append(("close",))


class AdvisoryLockTests(unittest.TestCase):
    def test_acquired_returns_dedicated_autocommit_connection(self):
        conn = FakeConn(acquire=True)
        with mock.patch.object(discovery, "engine", mock.Mock(connect=mock.Mock(return_value=conn))):
            self.assertIs(discovery._acquire_advisory_lock(), conn)
        self.assertEqual(conn.events[0], ("options", {"isolation_level": "AUTOCOMMIT"}))
        self.assertEqual(conn.events[1][2], {"key": discovery.DISCOVERY_LOCK_KEY})
        self.assertNotIn(("close",), conn.events)  # se mantiene abierta mientras dure la búsqueda

    def test_busy_returns_none_and_closes(self):
        conn = FakeConn(acquire=False)
        with mock.patch.object(discovery, "engine", mock.Mock(connect=mock.Mock(return_value=conn))):
            self.assertIsNone(discovery._acquire_advisory_lock())
        self.assertEqual(conn.events[-1], ("close",))

    def test_connection_error_is_raised_never_assumed_acquired(self):
        conn = FakeConn(fail_on="pg_try_advisory_lock")
        with mock.patch.object(discovery, "engine", mock.Mock(connect=mock.Mock(return_value=conn))):
            with self.assertRaises(ConnectionError):
                discovery._acquire_advisory_lock()
        self.assertEqual(conn.events[-1], ("close",))

    def test_release_unlocks_before_returning_connection_to_pool(self):
        conn = FakeConn(unlock=True)
        discovery._release_advisory_lock(conn)
        kinds = [e[0] for e in conn.events]
        self.assertEqual(kinds, ["execute", "close"])
        self.assertIn("pg_advisory_unlock", conn.events[0][1])

    def test_lock_not_held_at_release_is_reported_and_connection_discarded(self):
        conn = FakeConn(unlock=False)
        with self.assertLogs(discovery.logger, "ERROR"):
            discovery._release_advisory_lock(conn)
        self.assertEqual([e[0] for e in conn.events], ["execute", "invalidate", "close"])

    def test_release_error_discards_connection_instead_of_pooling_it(self):
        conn = FakeConn(fail_on="pg_advisory_unlock")
        with self.assertLogs(discovery.logger, "ERROR"):
            discovery._release_advisory_lock(conn)
        self.assertEqual([e[0] for e in conn.events], ["error", "invalidate", "close"])


# ---------------------------------------------------------------- unitarias: orden en run_discovery

class RunDiscoveryOrderTests(unittest.TestCase):
    def setUp(self):
        self.events, self.conn = [], object()
        patches = {
            "_acquire_advisory_lock": mock.Mock(side_effect=lambda: self.events.append("acquire") or self.conn),
            "_recover_interrupted_runs": mock.Mock(side_effect=lambda: self.events.append("recover") or 0),
            "_discover": mock.Mock(side_effect=lambda: self.events.append("discover") or {"status": "ok"}),
            "_release_advisory_lock": mock.Mock(side_effect=lambda c: self.events.append(("release", c))),
        }
        self.mocks = {}
        for name, value in patches.items():
            patcher = mock.patch.object(discovery, name, value)
            self.mocks[name] = patcher.start()
            self.addCleanup(patcher.stop)

    def assert_local_lock_free(self):
        self.assertTrue(discovery._lock.acquire(blocking=False))
        discovery._lock.release()

    def test_order_and_same_dedicated_connection(self):
        result = discovery.run_discovery()
        self.assertEqual(self.events, ["acquire", "recover", "discover", ("release", self.conn)])
        self.assertEqual(result, {"status": "ok", "recovered_runs": 0})
        self.assert_local_lock_free()

    def test_busy_lock_skips_without_recovery_or_search(self):
        self.mocks["_acquire_advisory_lock"].side_effect = lambda: None
        result = discovery.run_discovery()
        self.assertEqual(result["status"], "skipped")
        self.mocks["_recover_interrupted_runs"].assert_not_called()
        self.mocks["_discover"].assert_not_called()
        self.mocks["_release_advisory_lock"].assert_not_called()
        self.assert_local_lock_free()

    def test_lock_error_does_not_start(self):
        self.mocks["_acquire_advisory_lock"].side_effect = ConnectionError("sin base")
        result = discovery.run_discovery()
        self.assertEqual((result["status"], result["error"]), ("failed", "ConnectionError"))
        self.mocks["_recover_interrupted_runs"].assert_not_called()
        self.mocks["_discover"].assert_not_called()
        self.assert_local_lock_free()

    def test_failed_recovery_does_not_start_search_and_releases(self):
        self.mocks["_recover_interrupted_runs"].side_effect = RuntimeError("fallo")
        result = discovery.run_discovery()
        self.assertEqual(result["status"], "failed")
        self.mocks["_discover"].assert_not_called()
        self.assertEqual(self.events[-1], ("release", self.conn))
        self.assert_local_lock_free()

    def test_exception_releases_both_locks_and_propagates(self):
        self.mocks["_discover"].side_effect = RuntimeError("inesperado")
        with self.assertRaises(RuntimeError):
            discovery.run_discovery()
        self.assertEqual(self.events[-1], ("release", self.conn))
        self.assert_local_lock_free()

    def test_local_lock_busy_skips_before_advisory_lock(self):
        discovery._lock.acquire()
        try:
            self.assertEqual(discovery.run_discovery()["status"], "skipped")
        finally:
            discovery._lock.release()
        self.mocks["_acquire_advisory_lock"].assert_not_called()


class DiscoverIsolationTests(unittest.TestCase):
    def run_discover(self, companies, pilot):
        with mock.patch.object(discovery, "_run_getonbrd", return_value={"status": "failed"}), \
             mock.patch.object(discovery, "_run_companies", companies), \
             mock.patch.object(discovery, "_run_pilot", pilot), \
             mock.patch("app.services.evaluation_runner.run_evaluations", return_value={"evaluated": 1}) as evaluate, \
             mock.patch.object(settings, "discovery_sources", ["getonbrd", "companies", "pilot"]):
            return discovery._discover(), evaluate

    def test_company_listing_failure_does_not_skip_pilot_or_evaluation(self):
        pilot = mock.Mock(return_value={"status": "ok"})
        result, evaluate = self.run_discover(mock.Mock(side_effect=RuntimeError("lista")), pilot)
        pilot.assert_called_once()
        evaluate.assert_called_once()
        self.assertEqual((result["companies"], result["companies_error"]), ([], "RuntimeError"))

    def test_isolated_company_failure_still_evaluates_the_others(self):
        companies = mock.Mock(return_value=[{"status": "failed"}, {"status": "ok"}])
        _, evaluate = self.run_discover(companies, mock.Mock(return_value={"status": "disabled"}))
        evaluate.assert_called_once()


class FailRunTests(unittest.TestCase):
    def test_rollback_then_independent_close(self):
        order = []
        db = mock.Mock(rollback=mock.Mock(side_effect=lambda: order.append("rollback")))
        with mock.patch.object(discovery, "_close_run", side_effect=lambda rid, err: order.append(("close", rid, err))):
            discovery._fail_run(db, 7, "Get on Board", KeyError("x"))
        self.assertEqual(order, ["rollback", ("close", 7, "Excepción no controlada en Get on Board: KeyError")])

    def test_rollback_failure_still_closes(self):
        db = mock.Mock(rollback=mock.Mock(side_effect=RuntimeError("sesión rota")))
        with mock.patch.object(discovery, "_close_run") as close:
            discovery._fail_run(db, 7, "x", ValueError())
        close.assert_called_once()

    def test_close_failure_is_logged_not_raised(self):
        with mock.patch.object(discovery, "SessionLocal", side_effect=ConnectionError("sin base")):
            with self.assertLogs(discovery.logger, "ERROR"):
                self.assertIsNone(discovery._close_run(7, "error"))

    def test_error_text_has_only_the_exception_type(self):
        with mock.patch.object(discovery, "_close_run") as close:
            discovery._fail_run(None, 7, "x", ValueError("dato personal: correo@ejemplo.cl"))
        self.assertNotIn("correo", close.call_args.args[1])


# ---------------------------------------------------------------- integración (base desechable)

def offer_data(source: str, external_id: str, title: str = "Python Developer") -> dict:
    return {"source": source, "external_id": external_id, "url": f"https://example.invalid/{external_id}", "title": title,
            "company": "Empresa Sintética", "company_country": "CL", "countries": ["Chile"], "city": "Santiago",
            "remote_modality": "hybrid", "remote": False, "language": "es", "category": None, "seniority": "Junior",
            "employment_type": "Full time", "tags": [], "min_salary": None, "max_salary": None, "salary_currency": None,
            "description": None, "requirements": "Python", "benefits": None, "published_at": None, "expires_at": None,
            "raw": {}}


def failing_first_session(method: str, should_fail):
    """SessionLocal cuya PRIMERA sesión falla en `method` cuando should_fail(n, args); las siguientes son normales."""
    real, created = discovery.SessionLocal, {"n": 0}

    def factory():
        session = real()
        created["n"] += 1
        if created["n"] == 1:
            original, calls = getattr(session, method), {"n": 0}

            def wrapped(*args, **kwargs):
                calls["n"] += 1
                if should_fail(calls["n"], args):
                    raise RuntimeError("fallo inyectado")
                return original(*args, **kwargs)
            setattr(session, method, wrapped)
        return session
    return mock.patch.object(discovery, "SessionLocal", side_effect=factory)


@unittest.skipUnless(INTEGRATION, "requiere la base desechable ajh_discovery_test (AJH_DISCOVERY_TEST_DB=1)")
class IntegrationTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        from app import models  # noqa: F401  (registra todas las tablas)
        from app.database import Base, engine
        cls.engine = engine
        Base.metadata.create_all(engine)

    def setUp(self):
        with self.engine.begin() as conn:
            conn.execute(sql_text("TRUNCATE discovery_runs, job_evaluations, job_offers, company_sources RESTART IDENTITY CASCADE"))
        empty_feed = mock.patch.multiple(discovery.getonbrd, fetch_feed=mock.DEFAULT, fetch_details=mock.DEFAULT,
                                         search_detail=mock.DEFAULT)
        mocks = empty_feed.start()
        self.addCleanup(empty_feed.stop)
        mocks["fetch_feed"].return_value = []
        mocks["fetch_details"].return_value = ({}, {}, 0, [])
        mocks["search_detail"].return_value = None
        self.feed = mocks

    def rows(self, where="true"):
        with self.engine.connect() as conn:
            return [tuple(r) for r in conn.execute(sql_text(
                "SELECT id, source, status, started_at, finished_at, requests_made, offers_seen, offers_new, offers_stale, error "
                f"FROM discovery_runs WHERE {where} ORDER BY id"))]

    def insert_run(self, status, age, finished=False, counters=(3, 2, 1, 0), error=None):
        with self.engine.begin() as conn:
            return conn.execute(sql_text(
                "INSERT INTO discovery_runs (source, status, started_at, finished_at, requests_made, offers_seen, offers_new, "
                "offers_stale, error) VALUES ('getonbrd', :s, now() - :age, CASE WHEN :f THEN now() END, :r, :seen, :new, "
                ":stale, :e) RETURNING id"),
                {"s": status, "age": age, "f": finished, "r": counters[0], "seen": counters[1], "new": counters[2],
                 "stale": counters[3], "e": error}).scalar()

    def no_search(self):
        return mock.patch.object(discovery, "_discover", return_value={"status": "ok"})

    # -- recuperación (1–5)
    def test_recovery_closes_only_old_running_rows_and_is_idempotent(self):
        old = self.insert_run("running", timedelta(hours=3))
        recent = self.insert_run("running", timedelta(minutes=10))
        terminal = [self.insert_run(s, timedelta(hours=5), finished=True, error="previo") for s in ("ok", "partial", "failed")]
        untouched_before = self.rows(f"id <> {old}")
        with self.no_search():
            self.assertEqual(discovery.run_discovery()["recovered_runs"], 1)
        (row,) = self.rows(f"id = {old}")
        self.assertEqual(row[2], "failed")
        self.assertIsNone(row[4])                       # fin real desconocido
        self.assertEqual(row[5:9], (3, 2, 1, 0))         # contadores intactos
        self.assertEqual(row[9], discovery.RECOVERED_ERROR)
        self.assertEqual(self.rows(f"id <> {old}"), untouched_before)  # la reciente y las terminales, idénticas
        self.assertEqual(self.rows(f"id = {recent}")[0][2], "running")
        snapshot = self.rows()
        with self.no_search():
            self.assertEqual(discovery.run_discovery()["recovered_runs"], 0)
        self.assertEqual(self.rows(), snapshot)
        self.assertEqual(len(terminal), 3)

    # -- bloqueos (6–8 y conexión dedicada)
    def test_other_session_holding_lock_skips_and_does_not_recover(self):
        old = self.insert_run("running", timedelta(hours=3))
        with self.engine.connect() as other:
            other.execute(sql_text("SELECT pg_advisory_lock(:k)"), {"k": discovery.DISCOVERY_LOCK_KEY})
            with self.no_search() as search:
                self.assertEqual(discovery.run_discovery()["status"], "skipped")
                search.assert_not_called()
            other.execute(sql_text("SELECT pg_advisory_unlock(:k)"), {"k": discovery.DISCOVERY_LOCK_KEY})
        self.assertEqual(self.rows(f"id = {old}")[0][2], "running")

    def test_two_processes_only_one_gets_the_lock(self):
        script = ("import time\nfrom unittest import mock\nfrom app.services import discovery\n"
                  "with mock.patch.object(discovery, '_discover', side_effect=lambda: time.sleep(4) or {'status': 'ok'}):\n"
                  "    print(discovery.run_discovery()['status'])\n")
        child = subprocess.Popen([sys.executable, "-c", script], stdout=subprocess.PIPE, text=True, env=dict(os.environ))
        try:
            deadline = time.monotonic() + 20
            while not self.lock_holders() and time.monotonic() < deadline:
                time.sleep(0.1)
            self.assertTrue(self.lock_holders(), "el otro proceso no llegó a tomar el bloqueo")
            with self.no_search():
                self.assertEqual(discovery.run_discovery()["status"], "skipped")
        finally:
            output, _ = child.communicate(timeout=30)
        self.assertEqual(output.strip(), "ok")
        with self.no_search():
            self.assertEqual(discovery.run_discovery()["status"], "ok")

    def test_lock_is_released_when_its_connection_ends(self):
        holder = self.engine.connect()
        holder.execute(sql_text("SELECT pg_advisory_lock(:k)"), {"k": discovery.DISCOVERY_LOCK_KEY})
        with self.engine.connect() as other:
            self.assertFalse(other.execute(sql_text("SELECT pg_try_advisory_lock(:k)"), {"k": discovery.DISCOVERY_LOCK_KEY}).scalar())
            holder.invalidate()  # la sesión termina sin desbloquear (como un proceso que muere)
            holder.close()
            self.assertTrue(other.execute(sql_text("SELECT pg_try_advisory_lock(:k)"), {"k": discovery.DISCOVERY_LOCK_KEY}).scalar())
            other.execute(sql_text("SELECT pg_advisory_unlock(:k)"), {"k": discovery.DISCOVERY_LOCK_KEY})

    def test_dedicated_connection_holds_the_lock_during_the_whole_search(self):
        seen = {}

        def search():
            with discovery.SessionLocal() as work:
                seen["work_pid"] = work.execute(sql_text("SELECT pg_backend_pid()")).scalar()
            seen["holders"] = self.lock_holders()
            return {"status": "ok"}
        with mock.patch.object(discovery, "_discover", side_effect=search):
            discovery.run_discovery()
        self.assertEqual(len(seen["holders"]), 1)
        self.assertNotEqual(seen["holders"][0], seen["work_pid"])  # conexión independiente de las sesiones de trabajo
        self.assertEqual(self.lock_holders(), [])                  # liberado al terminar

    def lock_holders(self):
        with self.engine.connect() as conn:
            return [r[0] for r in conn.execute(sql_text(
                "SELECT pid FROM pg_locks WHERE locktype = 'advisory' AND granted AND objid = :k"),
                {"k": discovery.DISCOVERY_LOCK_KEY})]

    # -- búsqueda normal (9)
    def test_normal_runs_finish_with_expected_counters(self):
        self.assertEqual(discovery._run_getonbrd()["status"], "ok")
        jobs = [{"id": "p1", "title": "Python Developer", "url": "https://example.invalid/p1", "workplace": "hybrid",
                 "company": "Sandbox", "description": "Python"},
                {"id": "p2", "title": "Data Analyst", "url": "https://example.invalid/p2", "workplace": "remote_local",
                 "company": "Sandbox", "description": "SQL"}]
        with mock.patch.object(settings, "pilot_ats_url", "http://pilot.invalid"), \
             mock.patch("app.services.submission_adapters.PilotAdapter.jobs", return_value=jobs):
            self.assertEqual(discovery._run_pilot()["status"], "ok")
        statuses = {r[1]: (r[2], r[6], r[7], r[4] is not None) for r in self.rows()}
        self.assertEqual(statuses["getonbrd"], ("ok", 0, 0, True))
        self.assertEqual(statuses["pilot"], ("ok", 2, 2, True))

    # -- excepciones inyectadas (10)
    def assert_closed_failed(self, stage_type):
        (row,) = self.rows()
        self.assertEqual(row[2], "failed")
        self.assertIsNotNone(row[4])                                  # hora real del fallo
        self.assertIn(stage_type, row[9])
        self.assertEqual(self.rows("status = 'running'"), [])

    def one_item_feed(self):
        self.feed["fetch_feed"].return_value = [offer_data("getonbrd", "g1")]

    def test_exception_in_each_getonbrd_stage_closes_the_run(self):
        cases = {
            "fetch_details": lambda: mock.patch.object(discovery.getonbrd, "fetch_details", side_effect=KeyError("x")),
            "classify": lambda: mock.patch.object(discovery, "classify", side_effect=TypeError("x")),
            "_enrich": lambda: mock.patch.object(discovery, "_enrich", side_effect=KeyError("x")),
            "_upsert": lambda: mock.patch.object(discovery, "_upsert", side_effect=ValueError("x")),
            "_mark_stale": lambda: mock.patch.object(discovery, "_mark_stale", side_effect=ValueError("x")),
        }
        expected = {"fetch_details": "KeyError", "classify": "TypeError", "_enrich": "KeyError", "_upsert": "ValueError",
                    "_mark_stale": "ValueError"}
        for stage, patcher in cases.items():
            with self.subTest(stage=stage):
                self.setUp()
                self.one_item_feed()
                with patcher():
                    result = discovery._run_getonbrd()
                self.assertEqual(result["status"], "failed")
                self.assert_closed_failed(expected[stage])
                with self.engine.connect() as conn:  # lo hecho antes del fallo se revierte
                    self.assertEqual(conn.execute(sql_text("SELECT count(*) FROM job_offers")).scalar(), 0)

    def test_exception_in_flush_previous_query_and_final_commit_closes_the_run(self):
        from app.models import DiscoveryRun
        cases = {
            "flush": ("flush", lambda n, a: n == 2),                         # 1.º: commit de creación; 2.º: el flush del trabajo
            "consulta anterior": ("query", lambda n, a: bool(a) and a[0] is DiscoveryRun),
            "commit final": ("commit", lambda n, a: n == 2),
        }
        for name, (method, rule) in cases.items():
            with self.subTest(stage=name):
                self.setUp()
                with failing_first_session(method, rule):
                    self.assertEqual(discovery._run_getonbrd()["status"], "failed")
                self.assert_closed_failed("RuntimeError")

    def test_ambiguous_commit_that_did_persist_is_not_overwritten(self):
        real = discovery.SessionLocal

        def factory():
            session = real()
            if not hasattr(factory, "done"):
                factory.done = True
                original, calls = session.commit, {"n": 0}

                def commit():
                    calls["n"] += 1
                    original()
                    if calls["n"] == 2:
                        raise RuntimeError("respuesta perdida tras guardar")
                session.commit = commit
            return session
        with mock.patch.object(discovery, "SessionLocal", side_effect=factory):
            self.assertEqual(discovery._run_getonbrd()["status"], "failed")
        (row,) = self.rows()
        self.assertEqual(row[2], "ok")  # el cierre condicional no pisó el estado terminal ya guardado

    def test_close_helper_respects_terminal_states(self):
        ids = [self.insert_run(s, timedelta(hours=1), finished=True, error="previo") for s in ("ok", "partial", "failed")]
        before = self.rows()
        for run_id in ids:
            self.assertFalse(discovery._close_run(run_id, "no debe escribirse"))
        self.assertEqual(self.rows(), before)

    def test_close_helper_failure_does_not_raise(self):
        real = discovery.SessionLocal
        sessions = {"n": 0}

        def factory():
            sessions["n"] += 1
            if sessions["n"] == 2:  # la sesión independiente del cierre
                raise ConnectionError("sin base")
            return real()
        with mock.patch.object(discovery, "_mark_stale", side_effect=ValueError("x")), \
             mock.patch.object(discovery, "SessionLocal", side_effect=factory), \
             self.assertLogs(discovery.logger, "ERROR"):
            self.assertEqual(discovery._run_getonbrd()["status"], "failed")
        self.assertEqual(self.rows()[0][2], "running")  # queda para la recuperación posterior

    # -- aislamiento por empresa
    def test_failing_company_does_not_stop_the_next_one(self):
        from app.models import CompanySource
        with discovery.SessionLocal() as db:
            db.add_all([CompanySource(company="Falla", ats="lever", board="falla"),
                        CompanySource(company="Sana", ats="lever", board="sana")])
            db.commit()
        key_fail, key_ok = discovery.ats.source_key("lever", "falla"), discovery.ats.source_key("lever", "sana")
        real_upsert = discovery._upsert

        def upsert(db, data, now):
            if data["source"] == key_fail:
                raise ValueError("dato inesperado")
            return real_upsert(db, data, now)
        offers = {"falla": [offer_data(key_fail, "f1")], "sana": [offer_data(key_ok, "s1")]}
        with mock.patch.object(discovery.ats, "fetch", side_effect=lambda kind, board, company: offers[board]), \
             mock.patch.object(discovery, "_upsert", side_effect=upsert):
            results = discovery._run_companies()
        self.assertEqual([r["status"] for r in results], ["failed", "ok"])
        runs = {r[1]: r for r in self.rows()}
        self.assertEqual((runs[key_fail][2], runs[key_ok][2], runs[key_ok][6]), ("failed", "ok", 1))
        self.assertEqual(self.rows("status = 'running'"), [])
        with discovery.SessionLocal() as db:
            states = {s.board: s.last_status for s in db.query(CompanySource)}
        self.assertEqual(states, {"falla": "failed", "sana": "ok"})


if __name__ == "__main__":
    unittest.main()
