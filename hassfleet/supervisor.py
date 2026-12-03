"""The Core-facing HTTP subset of the Home Assistant Supervisor contract."""

from asyncio import Lock, to_thread
from functools import partial
from hmac import compare_digest
from urllib.parse import urlsplit

from aiohttp import web

VERSION = "0.1.0"
MAX_REQUEST_BYTES = 64 * 1024
MAX_RESPONSE_BYTES = 4 * 1024 * 1024
MAX_LOG_BYTES = 256 * 1024
MAX_LOG_LINES = 1000
_APP_PATH = "/addons/{slug:[a-z0-9][a-z0-9_-]*}"
_ACTION_FLAGS = {
    "install": {"background"},
    "update": {"backup", "background"},
    "remove": {"remove_config"},
    "start": set(),
    "stop": set(),
    "restart": set(),
}


def _ok(data=None):
    response = web.json_response({"result": "ok", "data": {} if data is None else data})
    if len(response.body) > MAX_RESPONSE_BYTES:
        return _error(503, "HassFleet response exceeds the configured limit")
    return response


def _error(status, message, *, headers=None):
    return web.json_response(
        {"result": "error", "message": message[:512]}, status=status, headers=headers
    )


async def _body(request):
    if not request.can_read_body:
        return {}
    try:
        body = await request.json()
    except ValueError:
        raise web.HTTPBadRequest(text="Expected a JSON object") from None
    if not isinstance(body, dict):
        raise web.HTTPBadRequest(text="Expected a JSON object")
    return body


def _bootstrap(core_version, arch):
    # Structures follow the pinned aiohasupervisor response models. Null and
    # empty values describe facilities this controller does not manage.
    return {
        "/supervisor/ping": True,
        "/info": {
            "supervisor": VERSION,
            "homeassistant": core_version,
            "hassos": None,
            "docker": "unknown",
            "hostname": None,
            "operating_system": None,
            "features": [],
            "machine": None,
            "machine_id": None,
            "arch": arch,
            "state": "running",
            "supported_arch": [arch],
            "supported": False,
            "channel": "stable",
            "logging": "info",
            "timezone": "UTC",
        },
        "/core/info": {
            "version": core_version,
            "version_latest": None,
            "update_available": False,
            "machine": None,
            "ip_address": "0.0.0.0",
            "arch": arch,
            "image": "ghcr.io/home-assistant/home-assistant",
            "boot": False,
            "port": 80,
            "ssl": False,
            "watchdog": False,
            "audio_input": None,
            "audio_output": None,
            "backups_exclude_database": False,
            "duplicate_log_file": False,
        },
        "/supervisor/info": {
            "version": VERSION,
            "version_latest": None,
            "update_available": False,
            "channel": "stable",
            "arch": arch,
            "supported": False,
            "healthy": False,
            "ip_address": "0.0.0.0",
            "timezone": "UTC",
            "logging": "info",
            "debug": False,
            "debug_block": False,
            "diagnostics": False,
            "auto_update": False,
            "country": None,
            "detect_blocking_io": False,
            "feature_flags": {},
        },
        "/host/info": {
            "agent_version": None,
            "apparmor_version": None,
            "chassis": None,
            "virtualization": None,
            "cpe": None,
            "deployment": None,
            "disk_free": 0,
            "disk_total": 0,
            "disk_used": 0,
            "disk_life_time": None,
            "features": [],
            "hostname": None,
            "llmnr_hostname": None,
            "kernel": None,
            "operating_system": None,
            "timezone": None,
            "dt_utc": None,
            "dt_synchronized": None,
            "use_ntp": None,
            "startup_time": None,
            "boot_timestamp": None,
            "broadcast_llmnr": None,
            "broadcast_mdns": None,
        },
        "/os/info": {
            "version": None,
            "version_latest": None,
            "version_pending": None,
            "update_available": False,
            "board": None,
            "boot": None,
            "data_disk": None,
            "boot_slots": {},
        },
        "/network/info": {
            "interfaces": [],
            "docker": {
                "interface": "",
                "address": "0.0.0.0/0",
                "gateway": "0.0.0.0",
                "dns": "0.0.0.0",
            },
            "host_internet": None,
            "supervisor_internet": False,
        },
        "/ingress/panels": {"panels": {}},
        "/mounts": {"default_backup_mount": None, "mounts": []},
        "/jobs/info": {"ignore_conditions": [], "jobs": []},
        "/discovery": {"discovery": []},
        "/resolution/info": {
            "checks": [],
            "issues": [],
            "suggestions": [],
            "unhealthy": [],
            "unsupported": [],
        },
        "/host/logs/boots": {"boots": {}},
    }


_APP_DETAILS = {
    "apparmor": "default",
    "auth_api": False,
    "detached": False,
    "docker_api": False,
    "full_access": False,
    "hassio_api": False,
    "hassio_role": "default",
    "homeassistant_api": False,
    "host_network": False,
    "host_pid": False,
    "ingress": False,
    "long_description": None,
    "rating": 0,
    "signed": False,
}
_INSTALLED_DETAILS = {
    "audio": False,
    "audio_input": None,
    "audio_output": None,
    "auto_update": False,
    "boot": "manual",
    "boot_config": "manual_only",
    "changelog": False,
    "devices": [],
    "devicetree": False,
    "discovery": [],
    "dns": [],
    "gpio": False,
    "host_dbus": False,
    "host_ipc": False,
    "host_uts": False,
    "ingress_entry": None,
    "ingress_panel": None,
    "ingress_port": None,
    "ingress_url": None,
    "ip_address": "0.0.0.0",
    "kernel_modules": False,
    "machine": [],
    "network": None,
    "network_description": None,
    "privileged": [],
    "protected": True,
    "schema": [],
    "services": [],
    "startup": "application",
    "stdin": False,
    "system_managed": False,
    "system_managed_config_entry": None,
    "translations": {},
    "uart": False,
    "udev": False,
    "usb": False,
    "video": False,
    "watchdog": False,
    "webui": None,
}
_EMQX_UI_SCHEMA = [
    {
        "name": "env_vars",
        "type": "schema",
        "optional": True,
        "multiple": True,
        "schema": [
            {"name": "name", "type": "string", "required": True},
            {"name": "value", "type": "string", "required": True},
        ],
    }
]

_STATES = {"startup", "started", "stopped", "unknown", "error"}


def _public_url(url):
    if not url:
        return None
    try:
        parsed = urlsplit(url)
        if (
            parsed.scheme in {"http", "https"}
            and parsed.hostname
            and parsed.username is None
        ):
            return url
    except ValueError:
        pass
    return None


class _Supervisor:
    def __init__(self, controller, arch, ingress):
        self.controller = controller
        self.arch = arch
        self.ingress = ingress
        self._panel_lock = Lock()

    async def invoke(self, operation, *args, **kwargs):
        # Callers provide operation names from the adapter's own route table.
        method = getattr(self.controller, operation, None)
        if method is None:
            raise web.HTTPNotImplemented(
                text="This controller capability is unavailable"
            )
        try:
            return await to_thread(method, *args, **kwargs)
        except KeyError:
            raise web.HTTPNotFound(text="App or repository not found") from None
        except ValueError:
            raise web.HTTPBadRequest(text="Invalid app request") from None
        except RuntimeError:
            raise web.HTTPServiceUnavailable(
                text="HassFleet cannot verify the controller or app state"
            ) from None

    async def releases(self):
        return {release.slug: release for release in await self.invoke("catalog")}

    async def release(self, slug):
        release = (await self.releases()).get(slug)
        if release is None:
            raise web.HTTPNotFound(text="App not found in the catalog")
        return release

    async def repositories(self):
        return [
            {
                "slug": repository.id,
                "name": repository.name,
                "source": _public_url(repository.url) or "",
                "url": _public_url(repository.url) or "",
                "maintainer": "",
                "revision": repository.revision,
            }
            for repository in await self.invoke("repositories")
        ]

    def app_entry(self, release, record=None):
        installed = record is not None
        info = record or {}
        if release is None:
            reasons = ["No matching catalog release"]
            architectures = list(info["arch"])
        else:
            reasons = list(release.unsupported)
            architectures = list(release.arch)
            if self.arch not in architectures:
                reasons.append(
                    "App does not declare support for the target architecture"
                )
        return {
            "advanced": False,
            "arch": architectures,
            "available": not reasons,
            "build": False,
            "description": release.description if release else "",
            "documentation": False,
            "homeassistant": None,
            "icon": False,
            "installed": installed,
            "logo": False,
            "name": info["name"] if installed else release.name,
            "repository": info["repository"] if installed else release.repository,
            "slug": info["slug"] if installed else release.slug,
            "stage": "stable",
            "update_available": info.get("update_available", False) and not reasons,
            "unsupported": reasons,
            "url": _public_url(release.url) if release else None,
            "version_latest": release.version if release else info["version_latest"],
            "version": info.get("version"),
        }

    def installed_entry(self, release, record):
        state = "startup" if record["state"] == "starting" else record["state"]
        return {
            **self.app_entry(release, record),
            "detached": release is None,
            "state": state if state in _STATES else "unknown",
        }

    async def store(self, request):
        records = {app["slug"]: app for app in await self.invoke("installed")}
        apps = [
            self.app_entry(release, records.get(slug))
            for slug, release in (await self.releases()).items()
        ]
        result = {"addons": apps}
        if request.path == "/store":
            result["repositories"] = await self.repositories()
        return _ok(result)

    async def list_repositories(self, _request):
        return _ok(await self.repositories())

    async def repository_info(self, request):
        for repository in await self.repositories():
            if repository["slug"] == request.match_info["slug"]:
                return _ok(repository)
        raise web.HTTPNotFound(text="Repository not found")

    async def store_detail(self, request):
        slug = request.match_info["slug"]
        release = await self.release(slug)
        records = {record["slug"]: record for record in await self.invoke("installed")}
        return _ok({**_APP_DETAILS, **self.app_entry(release, records.get(slug))})

    async def require_available(self, slug):
        release = await self.release(slug)
        reasons = self.app_entry(release)["unsupported"]
        if reasons:
            raise web.HTTPBadRequest(text="App is unavailable: " + ", ".join(reasons))

    async def availability(self, request):
        await self.require_available(request.match_info["slug"])
        return _ok()

    async def installed(self, _request):
        releases = await self.releases()
        return _ok(
            {
                "addons": [
                    self.installed_entry(releases.get(record["slug"]), record)
                    for record in await self.invoke("installed")
                ]
            }
        )

    async def info(self, request):
        slug = request.match_info["slug"]
        try:
            record = await self.invoke("info", slug)
        except web.HTTPNotFound:
            release = await self.release(slug)
            return _ok(
                {
                    **_APP_DETAILS,
                    **self.app_entry(release),
                    "state": "unknown",
                    "options": {},
                }
            )
        release = (await self.releases()).get(slug)
        ingress = (
            self.ingress.public_info(slug)
            if self.ingress and record.get("emqx_lab")
            else {}
        )
        return _ok(
            {
                **_APP_DETAILS,
                **_INSTALLED_DETAILS,
                **self.installed_entry(release, record),
                "hostname": record.get("hostname") or "",
                "options": record["options"],
                "schema": _EMQX_UI_SCHEMA if record.get("emqx_lab") else [],
                **ingress,
                "ingress_panel": record.get("ingress_panel", False)
                if ingress
                else None,
            }
        )

    def invalidate_ingress(self, slug):
        if self.ingress is not None and self.ingress.public_info(slug):
            self.ingress.invalidate()

    async def action(self, request, *, operation):
        slug = request.match_info["slug"]
        flags = await _body(request)
        if set(flags) - _ACTION_FLAGS[operation] or any(
            type(value) is not bool for value in flags.values()
        ):
            raise web.HTTPBadRequest(text="Unexpected app action arguments")
        if any(flags.values()):
            requested = ", ".join(name for name, value in flags.items() if value)
            raise web.HTTPNotImplemented(
                text=f"App action does not support {requested}"
            )
        if operation in {"install", "update"}:
            await self.require_available(slug)
        if operation != "install":
            self.invalidate_ingress(slug)
        if operation == "remove" and self.ingress and self.ingress.public_info(slug):
            async with self._panel_lock:
                await self.invoke(operation, slug)
                await self.ingress.notify_panel(False)
        else:
            await self.invoke(operation, slug)
        return _ok()

    async def configure(self, request):
        body = await _body(request)
        slug = request.match_info["slug"]
        if set(body) == {"ingress_panel"}:
            enabled = body["ingress_panel"]
            if (
                type(enabled) is not bool
                or not self.ingress
                or not self.ingress.public_info(slug)
            ):
                raise web.HTTPBadRequest(
                    text="Expected a sidebar preference for an ingress app"
                )
            async with self._panel_lock:
                await self.invoke("set_ingress_panel", slug, enabled)
                await self.ingress.notify_panel(enabled)
            return _ok()
        if set(body) != {"options"} or (
            body["options"] is not None and not isinstance(body["options"], dict)
        ):
            raise web.HTTPBadRequest(text="Expected the app options object")
        self.invalidate_ingress(slug)
        await self.invoke("configure", slug, body["options"] or {})
        return _ok()

    async def validate_options(self, request):
        body = await _body(request)
        valid = await self.invoke("validate_options", request.match_info["slug"], body)
        return _ok(
            {
                "message": "" if valid else "Invalid options for this app profile",
                "valid": valid,
                "pwned": None,
            }
        )

    async def logs(self, request):
        values = request.query.getall("lines", ["100"])
        if len(values) != 1 or not values[0].isascii() or not values[0].isdecimal():
            raise web.HTTPBadRequest(text="Expected a single positive log line count")
        try:
            lines = int(values[0])
        except ValueError:
            raise web.HTTPBadRequest(text="Invalid log line count") from None
        if not 1 <= lines <= MAX_LOG_LINES:
            raise web.HTTPBadRequest(text=f"Request 1 to {MAX_LOG_LINES} log lines")
        text = await self.invoke("logs", request.match_info["slug"], lines=lines)
        tail = "".join(text[-MAX_LOG_BYTES:].splitlines(keepends=True)[-lines:]).encode(
            "utf-8", errors="replace"
        )
        return web.Response(
            text=tail[-MAX_LOG_BYTES:].decode("utf-8", errors="ignore"),
            content_type="text/plain",
            headers={"X-HassFleet-Log-Mode": "snapshot"},
        )

    async def capabilities(self, _request):
        capabilities = await self.invoke("capabilities")
        if self.ingress is not None:
            capabilities = {**capabilities, "app_ingress": True}
        return _ok(capabilities)

    async def updates(self, _request):
        releases = await self.releases()
        updates = []
        for record in await self.invoke("installed"):
            app = self.app_entry(releases.get(record["slug"]), record)
            if app["update_available"]:
                updates.append(
                    {
                        "update_type": "addon",
                        "panel_path": f"/config/app/{app['slug']}/info",
                        "version_latest": app["version_latest"],
                        "name": app["name"],
                    }
                )
        return _ok({"available_updates": updates})


def create_app(
    controller,
    token: str,
    *,
    core_version: str = "2026.11.3",
    arch: str = "amd64",
    ingress=None,
) -> web.Application:
    """Create the authenticated Core-facing endpoint."""
    if not token or any(character.isspace() for character in token):
        raise ValueError("A nonempty bearer token is required")
    expected = f"Bearer {token}".encode()
    bootstrap = _bootstrap(core_version, arch)
    supervisor = _Supervisor(controller, arch, ingress)

    @web.middleware
    async def authenticate(request, handler):
        authorization = [
            value.encode("utf-8", errors="surrogateescape")
            for value in request.headers.getall("Authorization", [])
        ]
        if ingress is not None and ingress.is_proxy_request(request):
            if any(compare_digest(value, expected) for value in authorization):
                return _error(403, "Core bearer is scoped to the control API")
            return await handler(request)
        if not authorization:
            response = _error(
                401, "Core bearer required", headers={"WWW-Authenticate": "Bearer"}
            )
        elif len(authorization) != 1 or not compare_digest(authorization[0], expected):
            response = _error(403, "Invalid Core bearer")
        else:
            try:
                response = await handler(request)
            except web.HTTPException as error:
                response = _error(error.status, error.text)
        response.headers["Cache-Control"] = "no-store"
        return response

    async def read_bootstrap(request):
        return _ok(bootstrap[request.path])

    async def supervisor_update(_request):
        return _error(400, "HassFleet updates are managed by the operator")

    async def supervisor_options(request):
        body = await _body(request)
        if set(body) == {"diagnostics"} and body["diagnostics"] is False:
            return _ok()
        return _error(501, "HassFleet does not manage Supervisor settings")

    async def unsupported(_request):
        return _error(501, "This operation is outside the HassFleet capability set")

    app = web.Application(middlewares=[authenticate], client_max_size=MAX_REQUEST_BYTES)
    for path in bootstrap:
        if path != "/ingress/panels" or ingress is None:
            app.router.add_get(path, read_bootstrap)
    if ingress is not None:
        ingress.register(app)
    app.router.add_post("/supervisor/update", supervisor_update)
    app.router.add_post("/supervisor/options", supervisor_options)
    app.router.add_get("/store", supervisor.store)
    app.router.add_get("/store/addons", supervisor.store)
    app.router.add_get("/store/repositories", supervisor.list_repositories)
    app.router.add_get("/store/repositories/{slug}", supervisor.repository_info)
    app.router.add_get(f"/store{_APP_PATH}", supervisor.store_detail)
    app.router.add_get(f"/store{_APP_PATH}/availability", supervisor.availability)
    app.router.add_get("/addons", supervisor.installed)
    app.router.add_get(f"{_APP_PATH}/info", supervisor.info)
    app.router.add_post(f"{_APP_PATH}/options", supervisor.configure)
    app.router.add_post(f"{_APP_PATH}/options/validate", supervisor.validate_options)
    for suffix in ("", "/follow", "/latest"):
        app.router.add_get(f"{_APP_PATH}/logs{suffix}", supervisor.logs)
    for operation in _ACTION_FLAGS:
        endpoint = "uninstall" if operation == "remove" else operation
        handler = partial(supervisor.action, operation=operation)
        app.router.add_post(f"{_APP_PATH}/{endpoint}", handler)
        if operation in {"install", "update"}:
            app.router.add_post(f"/store{_APP_PATH}/{endpoint}", handler)
    app.router.add_get("/available_updates", supervisor.updates)
    app.router.add_get("/hassfleet/capabilities", supervisor.capabilities)
    app.router.add_route("*", "/{path:.*}", unsupported)
    return app
