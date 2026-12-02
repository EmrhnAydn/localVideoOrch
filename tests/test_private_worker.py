import unittest
from unittest.mock import Mock

from services.product_client import ProductClient
from tools.check_private_worker import check


class PrivateWorkerCheck(unittest.TestCase):
    def test_failed_plan_retains_diagnostics(self):
        client = Mock(spec=ProductClient)
        client.submit.return_value = "b" * 32
        client.identifier.side_effect = ProductClient.identifier
        client.status.return_value = {"status": "failed"}
        result = check(client, 1)
        self.assertFalse(result["passed"])
        self.assertEqual((result["job_id"], result["cleanup"]), ("b" * 32, "retained"))
        client.call.assert_not_called()

    def test_claimed_probe_is_reported_as_stalled_and_left_for_worker(self):
        client = Mock(spec=ProductClient)
        job_id = "a" * 32
        client.submit.return_value = job_id
        client.identifier.side_effect = ProductClient.identifier
        client.status.return_value = {"status": "running"}

        self.assertEqual(check(client, 0), {
            "passed": False, "reason": "completion_timeout", "job_id": job_id,
            "status": "running", "cleanup": "deferred",
        })
        client.call.assert_not_called()
