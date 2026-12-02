"""Acceptance tests for the stock Home Assistant discovery event contract."""

from unittest import TestCase

from discover import DiscoveryEvidence


class DiscoveryEvidenceTests(TestCase):
    def test_reports_both_exact_fixtures_from_live_core_events(self):
        evidence = DiscoveryEvidence("proof", "10.0.14.82", 18080)
        evidence.observe(
            {
                "id": 1,
                "type": "event",
                "event": {
                    "add": [
                        {
                            "name": "hassfleet-other._esphomelib._tcp.local.",
                            "type": "_esphomelib._tcp.local.",
                            "ip_addresses": ["10.0.14.82"],
                        },
                    ],
                },
            }
        )
        self.assertFalse(evidence.complete)
        evidence.observe(
            {
                "id": 1,
                "type": "event",
                "event": {
                    "add": [
                        {
                            "name": "hassfleet-proof._esphomelib._tcp.local.",
                            "type": "_esphomelib._tcp.local.",
                            "ip_addresses": ["10.0.14.82"],
                        },
                    ],
                },
            }
        )
        evidence.observe(
            {
                "id": 2,
                "type": "event",
                "event": {
                    "add": [
                        {
                            "name": "hassfleet-proof",
                            "ssdp_location": "http://10.0.14.82:18080/proof.xml",
                            "ssdp_st": "upnp:rootdevice",
                        },
                    ],
                },
            }
        )
        self.assertTrue(evidence.complete)
        self.assertEqual(evidence.results["mdns"]["ip_addresses"], ["10.0.14.82"])

    def test_rejects_record_on_wrong_guest_or_wrong_ssdp_target(self):
        evidence = DiscoveryEvidence("proof", "10.0.14.82", 18080)
        evidence.observe(
            {
                "id": 1,
                "type": "event",
                "event": {
                    "add": [
                        {
                            "name": "hassfleet-proof._esphomelib._tcp.local.",
                            "type": "_esphomelib._tcp.local.",
                            "ip_addresses": ["10.0.14.83"],
                        },
                    ],
                },
            }
        )
        evidence.observe(
            {
                "id": 2,
                "type": "event",
                "event": {
                    "add": [
                        {
                            "name": "hassfleet-proof",
                            "ssdp_location": "http://10.0.14.82:18080/proof.xml",
                            "ssdp_st": "ssdp:all",
                        },
                    ],
                },
            }
        )
        self.assertEqual(evidence.results, {})
