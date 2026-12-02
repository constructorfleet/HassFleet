"""Verify IPv6-only multicast evidence against stock diagnostic event shapes."""

from unittest import TestCase

from advertise import identities, ssdp_announcement
from discover import DiscoveryEvidence

IP = "fe80::f6:abff:fec3:391a"
MDNS = "hassfleet-v6._esphomelib._tcp.local."


class IPv6FixtureTests(TestCase):
    def test_ssdp_advertises_link_scoped_group_and_unscoped_ipv6_location(self):
        _, udn, location = identities("v6", IP, 18084)
        self.assertEqual(location, f"http://[{IP}]:18084/v6.xml")
        packet = ssdp_announcement("[ff02::c]:1900", udn, location)
        self.assertIn(b"\r\nHOST: [ff02::c]:1900\r\n", packet)
        self.assertIn(f"\r\nLOCATION: {location}\r\n".encode(), packet)
        self.assertTrue(packet.endswith(b"\r\n\r\n"))


class IPv6DiscoveryTests(TestCase):
    def record(self, evidence, identifier, **fields):
        evidence.observe(
            {"id": identifier, "type": "event", "event": {"add": [fields]}}
        )

    def test_requires_link_local_mdns_and_ssdp_description(self):
        evidence = DiscoveryEvidence("v6", IP, 18084)
        self.record(
            evidence,
            1,
            name=MDNS,
            type="_esphomelib._tcp.local.",
            ip_addresses=[f"{IP}%ens18"],
        )
        self.record(
            evidence,
            2,
            name=None,
            ssdp_location=f"http://[{IP}%2]:18084/v6.xml",
            ssdp_st="upnp:rootdevice",
        )
        self.assertEqual(set(evidence.results), {"mdns", "ssdp_notice"})
        self.assertFalse(evidence.complete)

        self.record(
            evidence,
            2,
            name="hassfleet-v6",
            ssdp_location=f"http://[{IP}%2]:18084/v6.xml",
            ssdp_st="upnp:rootdevice",
        )
        self.assertTrue(evidence.complete)
        self.assertEqual(
            evidence.results["ssdp"]["location"], f"http://[{IP}%2]:18084/v6.xml"
        )
        self.assertNotIn("ssdp_notice", evidence.results)

    def test_ignores_other_hosts_ipv4_and_ambiguous_urls_in_ipv6_run(self):
        evidence = DiscoveryEvidence("v6", IP, 18084)
        self.record(
            evidence,
            1,
            name=MDNS,
            type="_esphomelib._tcp.local.",
            ip_addresses=["10.0.14.199"],
        )
        for location in (
            "http://[fe80::1234%2]:18084/v6.xml",
            f"http://[{IP}%2]:18084/wrong.xml",
            f"http://[{IP}%2]:18084/v6.xml?unexpected=1",
            f"http://evil@[{IP}%2]:18084/v6.xml",
        ):
            self.record(
                evidence,
                2,
                name="hassfleet-v6",
                ssdp_location=location,
                ssdp_st="upnp:rootdevice",
            )
        self.assertEqual(evidence.results, {})
