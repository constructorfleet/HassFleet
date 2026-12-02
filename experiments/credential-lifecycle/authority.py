"""Disposable app bearer and absolute ingress session authorities."""

import json
import re
import secrets
import time
from hmac import compare_digest

SESSION_TTL = 12
APP_ROLES = {"file", "echo"}


class TokenAuthority:
    def __init__(self, path):
        self.path = path

    def principal(self, supplied):
        try:
            tokens = json.loads(self.path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return None
        if not isinstance(tokens, dict) or tokens.keys() != APP_ROLES:
            return None
        active = {role: token for role, token in tokens.items() if token is not None}
        if any(
            not isinstance(token, str) or re.fullmatch(r"[0-9a-f]{48}", token) is None
            for token in active.values()
        ):
            return None
        if len(set(active.values())) != len(active):
            return None
        supplied_bytes = supplied.encode()
        return next(
            (
                role
                for role, token in active.items()
                if compare_digest(supplied_bytes, f"Bearer {token}".encode())
            ),
            None,
        )


class SessionAuthority:
    def __init__(self, ttl, *, clock=time.monotonic):
        self.ttl = ttl
        self.clock = clock
        self.sessions = {}

    def issue(self, user_id):
        session = secrets.token_urlsafe(24)
        self.sessions[session] = (user_id, self.clock() + self.ttl)
        return session

    def revoke(self, session):
        self.sessions.pop(session, None)

    def user(self, session):
        user_id, expires = self.sessions.get(session, (None, 0))
        if user_id is not None and expires <= self.clock():
            self.revoke(session)
            return None
        return user_id
