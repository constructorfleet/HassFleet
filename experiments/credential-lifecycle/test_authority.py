"""Lab credential authority acceptance checks without a Docker dependency."""

import json
import tempfile
import unittest
from pathlib import Path

from authority import SessionAuthority, TokenAuthority


class AppCredentialTest(unittest.TestCase):
    def test_rotation_revocation_and_invalid_state(self):
        with tempfile.TemporaryDirectory() as tmp:
            current = Path(tmp, "tokens.json")
            replacement = Path(tmp, "next.json")
            first, second, sibling = ("a" * 48, "b" * 48, "e" * 48)
            authority = TokenAuthority(current)

            def publish(file_token, echo_token):
                replacement.write_text(
                    json.dumps({"file": file_token, "echo": echo_token})
                )
                replacement.replace(current)

            publish(first, sibling)
            self.assertEqual(authority.principal("Bearer " + first), "file")
            self.assertEqual(authority.principal("Bearer " + sibling), "echo")
            self.assertIsNone(authority.principal("Bearer " + second))
            self.assertIsNone(authority.principal(""))

            publish(second, sibling)
            self.assertIsNone(authority.principal("Bearer " + first))
            self.assertEqual(authority.principal("Bearer " + second), "file")
            self.assertEqual(authority.principal("Bearer " + sibling), "echo")

            publish(None, sibling)
            self.assertIsNone(authority.principal("Bearer " + second))
            self.assertEqual(authority.principal("Bearer " + sibling), "echo")

            publish(sibling, sibling)
            self.assertIsNone(authority.principal("Bearer " + sibling))
            current.write_text('{"file":')
            self.assertIsNone(authority.principal("Bearer " + sibling))
            current.unlink()
            self.assertIsNone(authority.principal("Bearer " + sibling))


class IngressSessionTest(unittest.TestCase):
    def test_absolute_expiry_and_revocation_do_not_revive_sessions(self):
        now = 100
        sessions = SessionAuthority(10, clock=lambda: now)
        owner = sessions.issue("owner")
        reader = sessions.issue("reader")
        self.assertEqual(sessions.user(owner), "owner")
        self.assertEqual(sessions.user(reader), "reader")
        sessions.revoke(reader)
        now = 109
        self.assertIsNone(sessions.user(reader))
        self.assertEqual(sessions.user(owner), "owner")
        now = 110
        self.assertIsNone(sessions.user(owner))
        self.assertIsNone(sessions.user("unknown"))
        now = 100
        self.assertIsNone(sessions.user(owner))


if __name__ == "__main__":
    unittest.main()
