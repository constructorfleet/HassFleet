"""Acceptance tests for the guest-local ownership witness."""

import json
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase

from witness import OwnershipWitness


class OwnershipWitnessTests(TestCase):
    def test_stale_writer_cannot_write_after_verified_handoff(self):
        with TemporaryDirectory() as temp:
            policy = Path(temp) / "owner.json"
            witness = OwnershipWitness(policy, "proof")
            policy.write_text(json.dumps({"peer": "10.0.14.81", "generation": 1}))
            self.assertEqual(witness.check("10.0.14.81", 1), (200, "accepted"))
            self.assertEqual(witness.check("10.0.14.82", 2), (403, "peer_denied"))

            successor = Path(temp) / "next.json"
            successor.write_text(json.dumps({"peer": "10.0.14.82", "generation": 2}))
            successor.replace(policy)

            self.assertEqual(witness.check("10.0.14.81", 2), (403, "peer_denied"))
            self.assertEqual(witness.check("10.0.14.82", 1), (403, "generation_denied"))
            self.assertEqual(witness.check("10.0.14.82", 2), (200, "accepted"))

    def test_missing_corrupt_or_non_lab_policy_fails_closed(self):
        with TemporaryDirectory() as temp:
            policy = Path(temp) / "owner.json"
            witness = OwnershipWitness(policy, "proof")
            self.assertEqual(
                witness.check("10.0.14.81", 1), (503, "policy_unavailable")
            )
            for content in ('{"peer":', "[]", '{"peer":"192.0.2.1","generation":1}'):
                policy.write_text(content)
                self.assertEqual(
                    witness.check("10.0.14.81", 1), (503, "policy_unavailable")
                )
