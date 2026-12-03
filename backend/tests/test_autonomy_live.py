"""Fase 7 contra la API en ejecución: parada de emergencia y confirmación del modo autónomo (restaura el estado)."""
import json
import unittest

from tests.test_api_live import TOKEN_FILE, api_reachable, call


@unittest.skipUnless(api_reachable(), "API not running in this environment")
class AutonomyLiveTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.auth = {"Authorization": "Bearer " + open(TOKEN_FILE).read().strip()}

    def request(self, method, path, body=None):
        status, _, raw = call(method, path, body, self.auth)
        return status, json.loads(raw or b"null")

    def test_emergency_stop_blocks_every_submission(self):
        _, overview = self.request("GET", "/api/autonomy")
        was_paused = overview["state"]["paused"]
        self.request("POST", "/api/autonomy/pause", {"reason": "Prueba automática"})
        try:
            _, packages = self.request("GET", "/api/packages")
            if not packages:
                self.skipTest("Sin paquetes")
            status, body = self.request("POST", "/api/submissions", {"package_id": packages[0]["id"], "confirm": True})
            self.assertIn(status, (409, 423), body)
            status, preview = self.request("POST", f"/api/submissions/preview/{packages[0]['id']}")
            if status == 200:
                self.assertTrue(preview["paused"])
                self.assertIn("detenidos", preview["blocking"][0])
            status, result = self.request("POST", "/api/autonomy/run")
            self.assertIn(result["status"], ("paused", "manual"))
        finally:
            if not was_paused:
                self.request("POST", "/api/autonomy/resume")

    def test_autonomous_mode_requires_explicit_confirmation(self):
        _, overview = self.request("GET", "/api/autonomy")
        config = overview["policy"]["config"]
        if config["mode"] == "autonomous":
            self.skipTest("Ya está en modo autónomo")
        status, body = self.request("PUT", "/api/autonomy/policy", {"config": {**config, "mode": "autonomous"}})
        self.assertEqual(status, 409, body)
        _, after = self.request("GET", "/api/autonomy")
        self.assertEqual(after["policy"]["version"], overview["policy"]["version"], "no debe crear una versión")

    def test_daily_limit_cannot_exceed_global_cap(self):
        _, overview = self.request("GET", "/api/autonomy")
        config = {**overview["policy"]["config"], "daily_limit": overview["global_daily_cap"] + 1}
        status, _ = self.request("PUT", "/api/autonomy/policy", {"config": config})
        self.assertEqual(status, 422)


if __name__ == "__main__":
    unittest.main()
