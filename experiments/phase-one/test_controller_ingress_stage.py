"""Exercise address and configuration guardrails before launching the controller."""

from unittest import TestCase

from controller_ingress_stage import ingress_config


class ControllerIngressConfigTest(TestCase):
    def test_exact_core_peer_and_private_backend(self):
        baseline = {"listen": {"host": "127.0.0.1", "port": 19181}, "emqx_lab": True}
        actual = ingress_config(
            baseline,
            controller_ip="172.25.0.2",
            core_ip="172.25.0.3",
            manager_ip="172.26.0.2",
        )
        self.assertEqual(actual["listen"], {"host": "172.25.0.2", "port": 19181})
        self.assertEqual(
            actual["emqx_ingress"],
            {
                "backend_url": "http://172.26.0.2:19083",
                "core_socket": "/run/core/supervisor.sock",
                "core_peer": "172.25.0.3",
            },
        )
        self.assertNotIn("emqx_ingress", baseline)

    def test_rejects_public_unspecified_or_duplicate_addresses(self):
        baseline = {"listen": {"host": "127.0.0.1", "port": 19181}, "emqx_lab": True}
        for manager in ("0.0.0.0", "localhost", "8.8.8.8", "172.25.0.3"):
            with self.subTest(manager=manager), self.assertRaises(ValueError):
                ingress_config(
                    baseline,
                    controller_ip="172.25.0.2",
                    core_ip="172.25.0.3",
                    manager_ip=manager,
                )
