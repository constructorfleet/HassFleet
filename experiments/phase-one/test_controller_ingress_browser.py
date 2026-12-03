from unittest import TestCase

from controller_ingress_browser import checked_values, render


class BrowserCoordinatesTest(TestCase):
    def setUp(self):
        self.route = "/api/hassio_ingress/" + "a" * 43 + "/"
        self.credentials = {
            "path": self.route,
            "core_password": "b" * 32,
            "password": "Hf1!" + "c" * 32,
        }

    def test_accepts_only_a_loopback_origin_and_expected_generated_credentials(self):
        origin = "http://127.0.0.1:49321"
        values = checked_values(origin, self.credentials)
        self.assertEqual(values["__INGRESS_PATH__"], self.route)
        self.assertEqual(values["__CORE_PASSWORD__"], self.credentials["core_password"])
        self.assertNotIn("__INGRESS_SESSION__", values)
        self.assertEqual(
            render("'__ORIGIN__' + '__INGRESS_PATH__'", values),
            f"'{origin}' + '{self.route}'",
        )
        for host in (
            "https://127.0.0.1:49321",
            "http://127.0.0.2:49321",
            "http://127.0.0.1:65536",
        ):
            with self.subTest(host=host), self.assertRaises(ValueError):
                checked_values(host, self.credentials)
        for key, value in {
            "path": "//outside.invalid/",
            "core_password": "bogus",
            "password": "x';",
        }.items():
            with self.subTest(key=key), self.assertRaises(ValueError):
                checked_values(origin, {**self.credentials, key: value})
