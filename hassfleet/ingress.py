"""Single-app, Core-authorized HTTP ingress for the admitted EMQX dashboard.

The allowlist covers the shell, login, overview, client/topic reads and local
MQTT password management. Broker connectors, remote authentication backends,
credential imports and protocol upgrades remain outside this profile.
"""

import asyncio
import json
import re
import secrets
import time
from collections import deque
from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from hmac import compare_digest
from ipaddress import IPv4Address, IPv4Network
from pathlib import Path
from urllib.parse import urlsplit

from aiohttp import ClientError, ClientSession, ClientTimeout, UnixConnector, web

_PROXY_ROUTE = "hassfleet_emqx_proxy"
_INGRESS_PREFIX = "/api/hassio_ingress/"
_INGRESS_PORT = 18083
_BODY_BYTES = 8192
_RESPONSE_BYTES = 8 * 1024 * 1024
_MAX_SESSIONS = 256
_MAX_SESSION_AGE = 8 * 60 * 60
_LOGIN_WINDOW = 60
_PRIVATE = tuple(
    IPv4Network(network)
    for network in ("10.0.0.0/8", "172.16.0.0/12", "192.168.0.0/16", "127.0.0.0/8")
)
_ASSET = re.compile(
    r"static/(?:[A-Za-z0-9_-]+/)*[A-Za-z0-9_.-]+\.(?:js|css|ico|svg|png|ttf|woff2?|csv|wasm)"
)
_USER = re.compile(r"[a-zA-Z0-9_-]{1,128}")
_CLIENT_ID = r"[a-zA-Z0-9_@-][a-zA-Z0-9_.@-]{0,127}"
_AUTHENTICATOR = r"[a-z0-9_-]+(?::[a-z0-9_-]+)?"
_DYNAMIC_GET = re.compile(
    rf"api/v5/(?:clients/{_CLIENT_ID}(?:/subscriptions)?|"
    rf"authentication/{_AUTHENTICATOR}(?:/status|/users(?:/{_CLIENT_ID})?)?)"
)
_BUILTIN_USERS = "api/v5/authentication/password_based:built_in_database/users"
_BUILTIN_USER = re.compile(rf"{_BUILTIN_USERS}/{_CLIENT_ID}")
_SESSION = re.compile(r"[a-zA-Z0-9_-]{43}")
_BEARER = re.compile(r"Bearer [A-Za-z0-9._~+/-]{1,4096}={0,2}")
_PUBLIC_GET = {
    "",
    "favicon.ico",
    "version",
    "api/v5/status",
    "api/v5/sso",
    "api/v5/sso/running",
}
_PROTECTED_GET = {
    "api/v5/features",
    "api/v5/alarms",
    "api/v5/authentication",
    "api/v5/authorization/settings",
    "api/v5/authorization/sources",
    "api/v5/clients",
    "api/v5/cluster",
    "api/v5/license",
    "api/v5/license/session_hwm_history",
    "api/v5/metrics",
    "api/v5/monitor",
    "api/v5/monitor_current",
    "api/v5/nodes",
    "api/v5/stats",
    "api/v5/subscriptions",
    "api/v5/topics",
}
_LOGIN_POST = {"api/v5/login", "api/v5/login/challenge", "api/v5/login/verify"}
_PROTECTED_POST = {
    "api/v5/authentication",
    _BUILTIN_USERS,
    "api/v5/logout",
    "api/v5/users/admin/change_pwd",
}
_QUERY_KEYS = {
    "_",
    "_t",
    "aggregate",
    "clientid",
    "interval",
    "latest",
    "like_clientid",
    "like_topic",
    "like_user_id",
    "like_username",
    "limit",
    "node",
    "page",
    "topic",
    "user_id",
    "username",
}


def _private_ipv4(value: str) -> IPv4Address:
    address = IPv4Address(value)
    if not any(address in network for network in _PRIVATE):
        raise ValueError("Ingress needs a private or loopback IPv4 address")
    return address


def _fixed_backend(url: str) -> str:
    try:
        parsed = urlsplit(url)
        address = _private_ipv4(parsed.hostname or "")
        port = parsed.port
    except ValueError:
        raise ValueError(
            "Ingress backend must use private IPv4 and an explicit port"
        ) from None
    canonical = f"http://{address}:{port}"
    if not port or url not in (canonical, canonical + "/"):
        raise ValueError("Ingress backend must be a plain HTTP IPv4 origin")
    return canonical


def _ok(data: dict) -> web.Response:
    return web.json_response({"result": "ok", "data": data})


async def _read_limited(content, limit: int, error: type[web.HTTPError]) -> bytes:
    data = bytearray()
    async for chunk in content.iter_chunked(65536):
        data.extend(chunk)
        if len(data) > limit:
            if error is web.HTTPRequestEntityTooLarge:
                raise web.HTTPRequestEntityTooLarge(
                    max_size=limit, actual_size=len(data)
                )
            raise error
    return bytes(data)


async def _json_body(request: web.Request) -> tuple[bytes, dict]:
    if (
        request.content_type != "application/json"
        or "Content-Encoding" in request.headers
    ):
        raise web.HTTPBadRequest(text="Ingress expects an unencoded JSON object")
    try:
        async with asyncio.timeout(8):
            body = await _read_limited(
                request.content, _BODY_BYTES, web.HTTPRequestEntityTooLarge
            )
    except TimeoutError:
        raise web.HTTPRequestTimeout from None
    try:
        data = json.loads(body)
    except (ValueError, RecursionError):
        raise web.HTTPBadRequest(text="Ingress expects a JSON object") from None
    if not isinstance(data, dict):
        raise web.HTTPBadRequest(text="Ingress expects a JSON object")
    return body, data


def _validate_mqtt_write(method: str, path: str, data: dict) -> None:
    if path == "api/v5/authentication":
        enable = data.get("enable", True)
        algorithm = data.get("password_hash_algorithm", {})
        if not (
            data.keys()
            <= {
                "enable",
                "mechanism",
                "backend",
                "user_id_type",
                "password_hash_algorithm",
            }
            and enable is True
            and data.get("mechanism") == "password_based"
            and data.get("backend") == "built_in_database"
            and data.get("user_id_type", "username") == "username"
            and isinstance(algorithm, dict)
            and algorithm.keys() <= {"name", "salt_position"}
            and algorithm.get("name", "sha256") == "sha256"
            and algorithm.get("salt_position", "suffix") in ("prefix", "suffix")
        ):
            raise web.HTTPBadRequest(
                text="Only the local MQTT password authenticator is admitted"
            )
    elif path == _BUILTIN_USERS or method == "PUT":
        password = data.get("password")
        user = data.get("user_id")
        if not (
            data.keys()
            <= (
                {"password", "is_superuser", "user_id"}
                if method == "POST"
                else {"password", "is_superuser"}
            )
            and data.get("is_superuser", False) is False
            and isinstance(password, str)
            and 0 < len(password) <= 256
            and "\x00" not in password
            and (
                method == "PUT"
                or isinstance(user, str)
                and re.fullmatch(_CLIENT_ID, user)
            )
        ):
            raise web.HTTPBadRequest(text="Invalid MQTT password credential")


@dataclass(slots=True)
class _Session:
    user_id: str
    created: float
    expires: float


class Ingress:
    """Register the native Core controls and one fixed dashboard relay.

    The host API authenticates the Core bearer on control routes. Only the
    exact named relay route uses the ingress cookie instead.
    """

    def __init__(
        self,
        *,
        slug: str,
        backend_url: str,
        core_socket: str | Path,
        core_peer: str | None = None,
        app_status: Callable[[], Awaitable[bool]] | None = None,
        panel_enabled: Callable[[], Awaitable[bool]] | None = None,
        session_ttl: float = 15 * 60,
        login_limit: int = 12,
    ) -> None:
        if not re.fullmatch(r"[a-z0-9][a-z0-9_-]{0,127}", slug):
            raise ValueError("Invalid app slug for ingress")
        if not 0 < session_ttl <= _MAX_SESSION_AGE or not 1 <= login_limit <= 120:
            raise ValueError("Ingress limits are outside the allowed range")
        socket = Path(core_socket)
        if not socket.is_absolute():
            raise ValueError("Core socket path must be absolute")
        self._slug = slug
        self._backend = _fixed_backend(backend_url)
        self._core_socket = socket
        self._core_peer = _private_ipv4(core_peer or "127.0.0.1")
        self._app_status = app_status
        self._panel_enabled = panel_enabled
        self._session_ttl = session_ttl
        self._login_limit = login_limit
        self._route = secrets.token_urlsafe(32)
        self._sessions: dict[str, _Session] = {}
        self._login_attempts: deque[float] = deque()
        self._proxy_slots = asyncio.Semaphore(8)
        self._identity_slots = asyncio.Semaphore(8)

    @property
    def _prefix(self) -> str:
        return f"{_INGRESS_PREFIX}{self._route}"

    def public_info(self, slug: str) -> dict[str, object]:
        """Return the typed metadata for the admitted app only."""
        if slug != self._slug:
            return {}
        return {
            "ingress": True,
            "ingress_url": self._prefix + "/",
            "ingress_port": _INGRESS_PORT,
        }

    def invalidate(self) -> None:
        """Discard the route and sessions when the workload identity changes."""
        self._route = secrets.token_urlsafe(32)
        self._sessions.clear()

    @staticmethod
    def is_proxy_request(request: web.Request) -> bool:
        return request.match_info.route.name == _PROXY_ROUTE

    def register(self, app: web.Application) -> None:
        app.router.add_get("/ingress/panels", self._panels)
        app.router.add_post("/ingress/session", self._create_session)
        app.router.add_post("/ingress/validate_session", self._validate_session)
        app.router.add_route(
            "*", "/ingress/{token}/{path:.*}", self._proxy, name=_PROXY_ROUTE
        )

    def _require_core_peer(self, request: web.Request) -> None:
        transport = request.transport
        peer = transport.get_extra_info("peername") if transport else None
        if not isinstance(peer, tuple) or peer[0] != str(self._core_peer):
            raise web.HTTPForbidden

    async def _running(self) -> bool:
        if self._app_status is None:
            return True
        try:
            async with asyncio.timeout(5):
                started = await self._app_status()
        except (TimeoutError, OSError, RuntimeError):
            started = False
        if started is not True:
            self._sessions.clear()
        return started is True

    async def _require_running(self) -> None:
        if not await self._running():
            raise web.HTTPServiceUnavailable(text="The admitted app is unavailable")

    async def _require_admin(self, user_id: str) -> None:
        if self._identity_slots.locked():
            raise web.HTTPServiceUnavailable(text="Core identity service is busy")
        try:
            async with (
                self._identity_slots,
                asyncio.timeout(5),
                ClientSession(
                    connector=UnixConnector(path=self._core_socket),
                    timeout=ClientTimeout(total=5),
                    trust_env=False,
                ) as client,
                client.ws_connect(
                    "http://localhost/api/websocket", max_msg_size=512 * 1024
                ) as ws,
            ):
                greeting = await ws.receive_json()
                if greeting.get("type") != "auth_ok":
                    raise ValueError
                await ws.send_json({"id": 1, "type": "config/auth/list"})
                reply = await ws.receive_json()
                if reply.get("id") != 1 or reply.get("success") is not True:
                    raise ValueError
                users = reply["result"]
                if not isinstance(users, list):
                    raise TypeError
        except (
            ClientError,
            TimeoutError,
            OSError,
            TypeError,
            ValueError,
            AttributeError,
            KeyError,
        ):
            raise web.HTTPBadGateway(
                text="Core identity verification is unavailable"
            ) from None
        for user in users:
            if (
                isinstance(user, dict)
                and user.get("id") == user_id
                and user.get("is_active") is True
            ):
                groups = user.get("group_ids")
                if (
                    user.get("is_owner") is True
                    or isinstance(groups, list)
                    and "system-admin" in groups
                ):
                    return
        raise web.HTTPForbidden

    def _remove_expired(self, now: float) -> None:
        for token, session in list(self._sessions.items()):
            if session.expires <= now:
                del self._sessions[token]

    def _session(self, token: object) -> _Session:
        if not isinstance(token, str) or not _SESSION.fullmatch(token):
            raise web.HTTPUnauthorized
        self._remove_expired(time.monotonic())
        if (session := self._sessions.get(token)) is None:
            raise web.HTTPUnauthorized
        return session

    async def notify_panel(self, enabled: bool) -> None:
        """Ask Core to refresh or remove this app's sidebar panel."""
        try:
            async with (
                ClientSession(
                    connector=UnixConnector(path=self._core_socket),
                    timeout=ClientTimeout(total=5),
                    trust_env=False,
                ) as client,
                client.request(
                    "POST" if enabled else "DELETE",
                    f"http://localhost/api/hassio_push/panel/{self._slug}",
                    allow_redirects=False,
                ) as response,
            ):
                if response.status == 200:
                    return
        except (ClientError, OSError, TimeoutError):
            pass
        raise web.HTTPServiceUnavailable(
            text="Core could not refresh the sidebar panel"
        )

    async def _panels(self, request: web.Request) -> web.Response:
        self._require_core_peer(request)
        panels = {}
        try:
            async with asyncio.timeout(5):
                enabled = (
                    await self._panel_enabled()
                    if self._panel_enabled is not None
                    else await self._running()
                )
        except (OSError, RuntimeError, TimeoutError):
            raise web.HTTPServiceUnavailable(
                text="Sidebar preference unavailable"
            ) from None
        if enabled is True:
            panels[self._slug] = {
                "title": "EMQX",
                "icon": "mdi:pipe",
                "admin": True,
                "enable": True,
            }
        return _ok({"panels": panels})

    async def _create_session(self, request: web.Request) -> web.Response:
        self._require_core_peer(request)
        route = self._route
        _, body = await _json_body(request)
        user_id = body.get("user_id")
        if (
            body.keys() != {"user_id"}
            or not isinstance(user_id, str)
            or not _USER.fullmatch(user_id)
        ):
            raise web.HTTPBadRequest(text="Invalid Core ingress user")
        await self._require_running()
        await self._require_admin(user_id)
        if not compare_digest(route, self._route):
            raise web.HTTPServiceUnavailable(text="The app ingress route changed")
        now = time.monotonic()
        self._remove_expired(now)
        if len(self._sessions) >= _MAX_SESSIONS:
            raise web.HTTPTooManyRequests(text="Ingress session limit reached")
        token = secrets.token_urlsafe(32)
        self._sessions[token] = _Session(user_id, now, now + self._session_ttl)
        return _ok({"session": token})

    async def _validate_session(self, request: web.Request) -> web.Response:
        self._require_core_peer(request)
        _, body = await _json_body(request)
        if body.keys() != {"session"}:
            raise web.HTTPBadRequest(text="Expected the ingress session")
        token = body["session"]
        session = self._session(token)
        await self._require_running()
        await self._require_admin(session.user_id)
        if self._session(token) is not session:
            raise web.HTTPUnauthorized
        expiry = min(
            time.monotonic() + self._session_ttl, session.created + _MAX_SESSION_AGE
        )
        session.expires = expiry
        return _ok({})

    def _count_login(self) -> None:
        now = time.monotonic()
        while self._login_attempts and self._login_attempts[0] <= now - _LOGIN_WINDOW:
            self._login_attempts.popleft()
        if len(self._login_attempts) >= self._login_limit:
            raise web.HTTPTooManyRequests(headers={"Retry-After": str(_LOGIN_WINDOW)})
        self._login_attempts.append(now)

    async def _proxy(self, request: web.Request) -> web.Response:
        self._require_core_peer(request)
        route = request.match_info["token"]
        if not _SESSION.fullmatch(route) or not compare_digest(route, self._route):
            raise web.HTTPNotFound
        if "Upgrade" in request.headers:
            raise web.HTTPBadRequest(
                text="Dashboard ingress supports HTTP requests only"
            )
        path = request.match_info["path"]
        dashboard_auth = self._dashboard_auth(request.method, path)
        cookie = request.cookies.get("ingress_session", "")
        session = self._session(cookie)
        await self._require_running()
        await self._require_admin(session.user_id)
        if self._session(cookie) is not session or not compare_digest(
            route, self._route
        ):
            raise web.HTTPUnauthorized
        if self._proxy_slots.locked():
            raise web.HTTPServiceUnavailable(text="Dashboard ingress is busy")
        try:
            async with self._proxy_slots, asyncio.timeout(16):
                return await self._forward(request, path, dashboard_auth)
        except TimeoutError:
            raise web.HTTPGatewayTimeout(text="Dashboard request timed out") from None

    @staticmethod
    def _dashboard_auth(method: str, path: str) -> bool:
        if method in {"GET", "HEAD"}:
            if path in _PUBLIC_GET or _ASSET.fullmatch(path):
                return False
            if path in _PROTECTED_GET or _DYNAMIC_GET.fullmatch(path):
                return True
        if method == "POST":
            if path in _LOGIN_POST:
                return False
            if path in _PROTECTED_POST:
                return True
        if method == "PUT" and _BUILTIN_USER.fullmatch(path):
            return True
        raise web.HTTPNotFound

    async def _forward(
        self, request: web.Request, path: str, dashboard_auth: bool
    ) -> web.Response:
        query_keys = _QUERY_KEYS
        if path.endswith((".woff", ".woff2", ".ttf")):
            query_keys = {"t"}
            versions = request.query.getall("t", [])
            if versions and (
                len(versions) != 1 or not re.fullmatch(r"[0-9]{13}", versions[0])
            ):
                raise web.HTTPBadRequest(text="Unexpected font cache version")
        elif path == "api/v5/logout":
            query_keys = {"backend"}
            if request.query.getall("backend", []) not in ([], ["local"]):
                raise web.HTTPBadRequest(text="Unexpected dashboard logout backend")
        elif path == "api/v5/license/session_hwm_history":
            query_keys = _QUERY_KEYS | {"period"}
            if request.query.getall("period", []) not in ([], ["daily"], ["monthly"]):
                raise web.HTTPBadRequest(text="Unexpected dashboard history period")
        elif path == "api/v5/alarms":
            query_keys = _QUERY_KEYS | {"activated"}
            if request.query.getall("activated", []) not in ([], ["true"], ["false"]):
                raise web.HTTPBadRequest(text="Unexpected dashboard alarm filter")
        if len(request.query_string) > 2048 or not request.query.keys() <= query_keys:
            raise web.HTTPBadRequest(text="Unexpected dashboard query")
        headers = {"X-Ingress-Path": self._prefix, "Accept-Encoding": "identity"}
        if dashboard_auth:
            authorization = request.headers.getall("Authorization", [])
            if authorization:
                if len(authorization) != 1 or not _BEARER.fullmatch(authorization[0]):
                    raise web.HTTPBadRequest(text="Invalid dashboard bearer")
                headers["Authorization"] = authorization[0]
        body = None
        if request.method in {"POST", "PUT"}:
            if path != "api/v5/logout" or request.can_read_body:
                body, data = await _json_body(request)
                _validate_mqtt_write(request.method, path, data)
                headers["Content-Type"] = "application/json"
            if path in _LOGIN_POST or path == "api/v5/users/admin/change_pwd":
                self._count_login()
        elif request.can_read_body:
            raise web.HTTPBadRequest(text="Unexpected dashboard request body")
        if dashboard_auth and "Authorization" not in headers:
            raise web.HTTPUnauthorized(text="Dashboard bearer required")
        try:
            async with (
                ClientSession(
                    timeout=ClientTimeout(total=15),
                    auto_decompress=False,
                    trust_env=False,
                ) as client,
                client.request(
                    request.method,
                    f"{self._backend}/{path}",
                    params=request.query,
                    data=body,
                    headers=headers,
                    allow_redirects=False,
                ) as upstream,
            ):
                if upstream.status < 200:
                    raise web.HTTPBadGateway(text="Dashboard protocol switch rejected")
                if 300 <= upstream.status < 400:
                    raise web.HTTPBadGateway(text="Dashboard redirect rejected")
                if upstream.headers.get("Content-Encoding", "identity") != "identity":
                    raise web.HTTPBadGateway(
                        text="Dashboard returned an unexpected encoding"
                    )
                if (
                    upstream.content_length is not None
                    and upstream.content_length > _RESPONSE_BYTES
                ):
                    raise web.HTTPBadGateway(
                        text="Dashboard response exceeds the configured limit"
                    )
                content = await _read_limited(
                    upstream.content, _RESPONSE_BYTES, web.HTTPBadGateway
                )
                response_headers = {
                    "Cache-Control": "no-store",
                    "X-Content-Type-Options": "nosniff",
                }
                if content_type := upstream.headers.get("Content-Type"):
                    response_headers["Content-Type"] = content_type
                if request.method == "HEAD" and upstream.content_length is not None:
                    response_headers["Content-Length"] = str(upstream.content_length)
                return web.Response(
                    status=upstream.status, headers=response_headers, body=content
                )
        except (ClientError, TimeoutError):
            raise web.HTTPBadGateway(text="Dashboard backend is unavailable") from None
