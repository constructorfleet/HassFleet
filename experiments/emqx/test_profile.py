"""Check the narrow options profile without starting Docker."""

import unittest

from emqx_profile import options_json


class OptionsTest(unittest.TestCase):
    def test_copy_only_bounded_allowed_names_and_values(self):
        values = [{"name": "EMQX_RETAINER__BACKEND__STORAGE_TYPE", "value": "disc"}]
        self.assertEqual(options_json({"env_vars": values}), {"env_vars": values})

    def test_rejects_unknown_options_duplicate_names_and_bad_values(self):
        valid = {"name": "EMQX_RETAINER__BACKEND__STORAGE_TYPE", "value": "disc"}
        invalid = (
            {"env_vars": [valid], "unknown": True},
            {"env_vars": [valid, valid]},
            {"env_vars": [{"name": "PATH", "value": "/bad"}]},
            {"env_vars": [{"name": "PATH", "value": None}]},
            {"env_vars": [{"name": "EMQX_NODE__DATA_DIR", "value": "/escape"}]},
            {"env_vars": [{**valid, "value": True}]},
            {"env_vars": [{**valid, "value": "d\x00isc"}]},
            {"env_vars": [{**valid, "value": "x" * 4097}]},
        )
        for sample in invalid:
            with self.subTest(sample=repr(sample)[:80]), self.assertRaises(ValueError):
                options_json(sample)


if __name__ == "__main__":
    unittest.main()
