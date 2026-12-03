"""Phase 6 acceptance: the full authorized flow against the controlled pilot ATS (sandbox data only).

prepare -> preview (form questions added) -> answer -> approve -> submit with explicit consent ->
verified receipt, plus the transient-error retry, the lost-response reconciliation and duplicate refusal.
Repeatable: offers already confirmed are checked for duplicate protection instead.
"""
import json
import unittest

from tests.test_api_live import TOKEN_FILE, api_reachable, call

SANDBOX_ANSWERS = {"q_salary": "Prueba sandbox: a convenir", "q_availability": "Inmediata",
                   "q_motivation": "Prueba del flujo de envío en el ATS piloto."}


@unittest.skipUnless(api_reachable(), "API not running in this environment")
class PilotFlowTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.auth = {"Authorization": "Bearer " + open(TOKEN_FILE).read().strip()}
        status, _, body = cls.request("GET", "/api/submissions/usage")
        if status != 200 or not json.loads(body)["pilot_enabled"]:
            raise unittest.SkipTest("Pilot ATS disabled")
        status, _, body = cls.request("GET", "/api/offers?limit=500")
        offers = json.loads(body)
        offers = offers if isinstance(offers, list) else offers.get("items", [])
        cls.offers = {o["external_id"]: o for o in offers if o["source"] == "pilot"}
        if len(cls.offers) < 4:
            raise unittest.SkipTest("Pilot offers not discovered yet (run a discovery)")

    @classmethod
    def request(cls, method, path, body=None):
        return call(method, path, body, cls.auth)

    def submissions_for(self, offer_id):
        _, _, body = self.request("GET", "/api/submissions")
        return [s for s in json.loads(body) if s["offer_id"] == offer_id]

    def approved_package(self, offer):
        status, _, body = self.request("POST", f"/api/packages/prepare/{offer['id']}?force=true")
        self.assertEqual(status, 200, body)
        package = json.loads(body)
        status, _, body = self.request("POST", f"/api/submissions/preview/{package['id']}")
        self.assertEqual(status, 200, body)
        _, _, body = self.request("GET", f"/api/packages/{package['id']}")
        package = json.loads(body)
        answers = []
        for answer in package["answers"]:
            text = answer["answer"] or SANDBOX_ANSWERS.get(answer.get("field"), "Prueba sandbox")
            answers.append({"question": answer["question"], "answer": text})
        status, _, body = self.request("PATCH", f"/api/packages/{package['id']}", {"answers": answers})
        self.assertEqual(status, 200, body)
        status, _, body = self.request("PATCH", f"/api/packages/{package['id']}", {"status": "approved"})
        self.assertEqual(status, 200, body)
        return json.loads(body)

    def submit(self, package, **extra):
        return self.request("POST", "/api/submissions", {"package_id": package["id"], "confirm": True,
                                                        "consents": ["consent_data"], "acknowledge_exclusions": True, **extra})

    def run_or_check(self, external_id, expect_states):
        offer = self.offers[external_id]
        confirmed = [s for s in self.submissions_for(offer["id"]) if s["state"] == "confirmed"]
        if confirmed:
            package_id = confirmed[0]["package_id"]
            status, _, body = self.submit({"id": package_id})
            self.assertEqual(status, 409, "a second submission for a confirmed offer must be refused")
            return confirmed[0]
        package = self.approved_package(offer)
        status, _, body = self.request("POST", "/api/submissions", {"package_id": package["id"], "confirm": True, "consents": []})
        self.assertEqual(status, 409, "consent must be explicit")
        self.assertIn("consentimiento", json.loads(body)["detail"])
        status, _, body = self.submit(package)
        self.assertEqual(status, 201, body)
        result = json.loads(body)
        self.assertIn(result["state"], expect_states, result)
        return result

    def settle(self, submission):
        """Manual retry/reconcile until terminal (the scheduler may get there first)."""
        for _ in range(4):
            if submission["state"] in ("confirmed", "failed"):
                return submission
            self.request("POST", f"/api/submissions/{submission['id']}/retry")
            _, _, body = self.request("GET", f"/api/submissions/{submission['id']}")
            submission = json.loads(body)
        return submission

    def assert_verified(self, submission):
        self.assertEqual(submission["state"], "confirmed", submission.get("last_error"))
        self.assertEqual(submission["receipt"]["verification"], "receipt+attachments")
        self.assertTrue(submission["receipt"]["receipt_id"].startswith("PIL-"))
        self.assertIsNotNone(submission["application_id"])
        self.assertEqual({d["kind"] for d in submission["documents"]}, {"cv", "letter"})

    def test_1_happy_path_with_verified_receipt(self):
        result = self.run_or_check("PILOT-PY-JR", {"confirmed"})
        _, _, body = self.request("GET", f"/api/submissions/{result['id']}")
        detail = json.loads(body)
        self.assert_verified(detail)
        self.assertEqual(detail["consents"][0]["name"], "consent_data")
        self.assertEqual([e["to"] for e in detail["events"] if e["from"] != e["to"]][:3], ["ready", "submitting", "confirmed"])
        status, _, _ = self.submit({"id": detail["package_id"]})
        self.assertEqual(status, 409)

    def test_2_transient_error_is_retried_with_same_key(self):
        result = self.run_or_check("PILOT-FLAKY", {"retry_wait", "confirmed"})
        final = self.settle(result)
        self.assert_verified(final)
        _, _, body = self.request("GET", f"/api/submissions/{final['id']}")
        states = [e["to"] for e in json.loads(body)["events"]]
        self.assertIn("retry_wait", states)

    def test_3_lost_response_is_reconciled_not_resent(self):
        result = self.run_or_check("PILOT-LOST", {"uncertain", "confirmed"})
        final = self.settle(result)
        self.assert_verified(final)
        _, _, body = self.request("GET", f"/api/submissions/{final['id']}")
        detail = json.loads(body)
        self.assertIn("uncertain", [e["to"] for e in detail["events"]])
        self.assertEqual(detail["attempts"], 1, "an uncertain attempt must be resolved by lookup, not resent")

    def test_4_edit_after_approval_blocks_submission(self):
        offer = self.offers["PILOT-DATA-JR"]
        if any(s["state"] == "confirmed" for s in self.submissions_for(offer["id"])):
            self.skipTest("already submitted in a previous run")
        package = self.approved_package(offer)
        letter = package["cover_letter"] + "\nEditada después de aprobar."
        self.request("PATCH", f"/api/packages/{package['id']}", {"cover_letter": letter})
        status, _, body = self.submit(package)
        self.assertEqual(status, 409, body)
        self.assertIn("aprobada", json.loads(body)["detail"])


if __name__ == "__main__":
    unittest.main()
