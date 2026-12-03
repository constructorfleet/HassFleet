from unittest import TestCase

from dashboard_scram import scram_proof


class DashboardScramTest(TestCase):
    def test_rfc_7677_example(self):
        challenge = {
            "mechanism": "SCRAM-SHA-256",
            "server_nonce": "%hvYDpWUa2RaTCAfuxFIlj)hNlF$k0",
            "salt": "W22ZaJ0SNY7soEsUEjb6gQ==",
            "iterations": 4096,
        }
        combined, proof, signature = scram_proof(
            "user", "pencil", "rOprNGfwEbeRWgbNEkqO", challenge
        )
        self.assertEqual(combined, "rOprNGfwEbeRWgbNEkqO%hvYDpWUa2RaTCAfuxFIlj)hNlF$k0")
        self.assertEqual(proof, "dHzbZapWIk4jUhN+Ute9ytag9zjfMHgsqmmiz7AndVQ=")
        self.assertEqual(signature, "6rriTRBi23WpRR/wtup+mMhUZUn/dB5nLTJRsjl95G4=")
